"""Pushe den lokalen persistent_cache ins HF Hub Dataset.

Manuell aufrufen nach einem ``tools/backfill.py``-Lauf oder größeren
lokalen Updates. Die App pulled beim Start, pusht aber nicht — siehe
``services/hub_cache.py``-Docstring.

Beispiele
---------

  # Standard-Commit-Message:
  python tools/push_cache.py

  # Eigene Commit-Message:
  python tools/push_cache.py -m "Backfill Wolf+Kanadagans 2020-2026"
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import hub_cache


async def run(commit_message: str | None) -> int:
    print(f"target: {hub_cache.REPO_ID}")
    print(f"source: {hub_cache.LOCAL_CACHE_DIR}")
    parquets = list(hub_cache.LOCAL_CACHE_DIR.glob("*.parquet"))
    metas = list(hub_cache.LOCAL_CACHE_DIR.glob("*.meta.json"))
    print(f"local:  {len(parquets)} parquet + {len(metas)} meta files")

    if not parquets:
        print("no parquet files to push, aborting")
        return 2

    res = await hub_cache.push(commit_message=commit_message)
    print(f"push:   {res}")
    return 0 if res.get("ok") else 1


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("-m", "--message", default=None,
                   help="Commit-Message für das HF-Dataset-Commit")
    args = p.parse_args()
    return asyncio.run(run(args.message))


if __name__ == "__main__":
    sys.exit(main())
