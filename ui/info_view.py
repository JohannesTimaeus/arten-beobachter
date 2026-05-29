"""„Info"-Tab: rendert das README.md des Projekts im Browser.

Wir nutzen denselben Markdown-Inhalt wie auf GitHub, schneiden aber die
HuggingFace-Frontmatter (Block zwischen den `---`-Zeilen ganz oben)
weg, damit sie nicht als Klartext angezeigt wird.

Inhalt wird beim Modul-Import einmal von Disk gelesen und im Modul
gecached — der README ändert sich zur Laufzeit nicht.
"""

from __future__ import annotations

import re
from pathlib import Path

from nicegui import ui

_README_PATH = Path(__file__).parent.parent / "README.md"


def _strip_frontmatter(text: str) -> str:
    """Entfernt den führenden YAML-/HF-Frontmatter-Block ``---…---``."""
    return re.sub(r"^---\n.*?\n---\n+", "", text, count=1, flags=re.DOTALL)


def _load_markdown() -> str:
    try:
        return _strip_frontmatter(_README_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        return f"# Info\n\nREADME konnte nicht geladen werden: `{type(e).__name__}: {e}`"


_MARKDOWN = _load_markdown()


def build_info_view() -> None:
    """Rendert das gecachte README in einer scroll- und lesbaren Card."""
    with ui.card().classes("w-full p-0"):
        with ui.scroll_area().classes("w-full").style("max-height: 70vh"):
            ui.markdown(_MARKDOWN).classes("p-4 prose max-w-full")
