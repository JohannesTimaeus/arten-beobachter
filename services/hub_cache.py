"""HuggingFace-Hub-Dataset als persistente Schicht hinter dem lokalen
Parquet-Cache.

Der lokale Cache in ``data/persistent_cache/`` überlebt auf HuggingFace
Docker Spaces standardmäßig keine Container-Restarts. Wir nutzen
deshalb ein **HF Hub Dataset** als „Off-Site"-Speicher: beim App-Start
ziehen wir den aktuellen Stand vom Dataset in den lokalen Cache, und
nach einem Backfill kann ein separates Skript den lokalen Stand
zurück ins Dataset pushen.

Sync-Strategie (User-Entscheidung 2026-05-29):
- **Pull** automatisch beim App-Start (``app.on_startup`` in
  ``app_nicegui.py``).
- **Push** manuell via ``tools/push_cache.py`` nach Backfill oder
  größeren Updates. Wir vermeiden Auto-Push aus der App selbst, weil
  HF-Hub-Datasets nicht für viele kleine Commits gebaut sind und bei
  mehreren App-Instanzen sonst Konflikte entstehen.

Token-Discovery (in dieser Reihenfolge):
1. ``HF_TOKEN`` env var
2. ``HUGGING_FACE_HUB_TOKEN`` env var
3. ``huggingface_token.txt`` im Projekt-Root
4. ``huggingface_hub``-Default (``~/.cache/huggingface/token``)

Ohne Token: alle Operationen sind no-ops, App läuft normal mit lokalem
Cache. Kein Zwang zur HF-Bindung.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

REPO_ID = "Sueamit/arten-beobachter-cache"
REPO_TYPE = "dataset"
LOCAL_CACHE_DIR = Path(__file__).parent.parent / "data" / "persistent_cache"
# Token-File im Projekt-Root (eine Ebene über services/).
_TOKEN_FILE = Path(__file__).parent.parent / "huggingface_token.txt"

# Welche Files aus dem Dataset relevant sind. Der persistent_cache
# legt nur .parquet und .meta.json an — keine Logs, kein README.
_ALLOW_PATTERNS = ["*.parquet", "*.meta.json"]


def _read_token() -> str | None:
    for env_key in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
        val = os.environ.get(env_key)
        if val and val.strip():
            return val.strip()
    if _TOKEN_FILE.exists():
        try:
            content = _TOKEN_FILE.read_text().strip()
            if content:
                return content
        except Exception as e:
            print(f"[hub_cache] token file read failed: {e}")
    return None


def _have_hf_hub() -> bool:
    try:
        import huggingface_hub  # noqa: F401
        return True
    except ImportError:
        return False


async def pull() -> dict:
    """Lade alle Parquet+Meta-Files aus dem HF Dataset in den lokalen
    Cache. Idempotent: bestehende Files werden überschrieben, wenn die
    Hub-Version neuer/anders ist.

    Liefert ein Dict mit Status-Info ``{ok, reason, files, repo_id}``.
    Wirft NICHTS — selbst ein vollständiger Fehler ist non-fatal, damit
    der App-Start nicht von HF-Connectivity abhängt.
    """
    if not _have_hf_hub():
        return {"ok": False, "reason": "huggingface_hub not installed",
                "files": 0, "repo_id": REPO_ID}
    token = _read_token()
    if not token:
        return {"ok": False, "reason": "no HF token configured",
                "files": 0, "repo_id": REPO_ID}

    LOCAL_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def _do_pull():
        from huggingface_hub import snapshot_download
        # ``local_dir`` schreibt direkt dort hin (statt symlink-Farm im
        # ~/.cache/huggingface). Genau das wollen wir: persistent_cache
        # liest aus diesem Pfad.
        snapshot_download(
            repo_id=REPO_ID,
            repo_type=REPO_TYPE,
            token=token,
            local_dir=str(LOCAL_CACHE_DIR),
            allow_patterns=_ALLOW_PATTERNS,
        )
        # Zähle Files die jetzt da sind
        return len(list(LOCAL_CACHE_DIR.glob("*.parquet")))

    try:
        n_files = await asyncio.to_thread(_do_pull)
    except Exception as e:
        # 404 → Repo existiert nicht / ist leer. Wir behandeln das als
        # „nichts zu ziehen", nicht als Fehler.
        msg = str(e)
        if "404" in msg or "not found" in msg.lower():
            return {"ok": True, "reason": "remote empty or not found",
                    "files": 0, "repo_id": REPO_ID}
        return {"ok": False, "reason": f"{type(e).__name__}: {e}",
                "files": 0, "repo_id": REPO_ID}

    return {"ok": True, "reason": "pulled", "files": n_files,
            "repo_id": REPO_ID}


async def push(commit_message: str | None = None) -> dict:
    """Pushe den aktuellen lokalen Cache als neuen Commit ins HF Dataset.

    Wird vom Standalone-Skript ``tools/push_cache.py`` aufgerufen. Nicht
    automatisch aus der App heraus — siehe Modul-Docstring.
    """
    if not _have_hf_hub():
        return {"ok": False, "reason": "huggingface_hub not installed",
                "repo_id": REPO_ID}
    token = _read_token()
    if not token:
        return {"ok": False, "reason": "no HF token configured",
                "repo_id": REPO_ID}

    if not LOCAL_CACHE_DIR.exists():
        return {"ok": False, "reason": "no local cache to push",
                "repo_id": REPO_ID}

    # Was ist da? Wir wollen sicher gehen, dass nicht versehentlich
    # ein leeres Verzeichnis gepusht wird (würde alle Records löschen).
    parquets = list(LOCAL_CACHE_DIR.glob("*.parquet"))
    if not parquets:
        return {"ok": False, "reason": "no parquet files in local cache",
                "repo_id": REPO_ID, "files": 0}

    def _do_push():
        from huggingface_hub import HfApi, create_repo
        api = HfApi(token=token)
        # Repo idempotent erstellen (existiert schon → kein Fehler)
        create_repo(REPO_ID, repo_type=REPO_TYPE, token=token,
                    exist_ok=True, private=True)
        api.upload_folder(
            repo_id=REPO_ID,
            repo_type=REPO_TYPE,
            folder_path=str(LOCAL_CACHE_DIR),
            allow_patterns=_ALLOW_PATTERNS,
            commit_message=commit_message or "Update persistent cache",
        )
        return len(parquets)

    try:
        n_files = await asyncio.to_thread(_do_push)
    except Exception as e:
        return {"ok": False, "reason": f"{type(e).__name__}: {e}",
                "repo_id": REPO_ID}

    return {"ok": True, "reason": "pushed", "files": n_files,
            "repo_id": REPO_ID}
