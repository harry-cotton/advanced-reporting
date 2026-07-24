"""Reset the local data store to a clean slate for a fresh test session.

    python scripts/reset_test_data.py

Moves (never deletes) everything a test run leaves behind into one timestamped folder
under ``data/archive/<stamp>/``, then recreates the empty working folders (with the
repo's ``.gitkeep`` placeholders) so the next ingest starts from nothing:

- ``data/raw/``        — every pull, including any nested ``_archive``
- ``data/processed/``  — ``history.parquet``, the manifest, and derived modeling tables
- ``outputs/``         — charts, commentary, data-quality report, client report
- ``config/engagement.yaml`` — the confirmed intake framing (Setup page), if present,
  so a fresh dataset gets a fresh proposal instead of silently reusing a prior
  engagement's confirmed answers

Nothing is destroyed: the whole point is "fresh data every test" without fighting the
durable-store design real engagements rely on (see CLAUDE.md's "Git / two-machine
setup" note and ``ingestion/store.archive_source``, which this mirrors at repo scope).
"""
from __future__ import annotations
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

# (path relative to ROOT, is a directory whose CONTENTS get archived+recreated empty)
_DIRS = ("data/raw", "data/processed", "outputs")
# (path relative to ROOT, a single file archived if present, never recreated)
_FILES = ("config/engagement.yaml",)


def reset(*, stamp: str | None = None) -> dict:
    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    archive_root = ROOT / "data" / "archive" / stamp
    moved: dict[str, list[str]] = {}

    for rel in _DIRS:
        src = ROOT / rel
        entries = sorted(src.iterdir()) if src.exists() else []
        if entries:
            dest = archive_root / rel
            dest.mkdir(parents=True, exist_ok=True)
            for entry in entries:
                shutil.move(str(entry), str(dest / entry.name))
            moved[rel] = [e.name for e in entries]
        src.mkdir(parents=True, exist_ok=True)
        (src / ".gitkeep").touch(exist_ok=True)   # restore the repo's placeholder convention

    for rel in _FILES:
        src = ROOT / rel
        if src.exists():
            dest = archive_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
            moved[rel] = [src.name]

    return {"archive_dir": str(archive_root) if moved else None, "moved": moved}


def main() -> None:
    result = reset()
    if not result["moved"]:
        print("Nothing to reset — data/raw, data/processed, outputs, and "
              "config/engagement.yaml were already empty/absent.")
        return
    print(f"Archived (moved, not deleted) -> {result['archive_dir']}")
    for rel, names in result["moved"].items():
        print(f"  {rel}: {len(names)} item(s)")
    print("data/raw, data/processed, and outputs are now empty and ready for a fresh "
          "ingest. Restore a prior session by moving its folder back from data/archive/.")


if __name__ == "__main__":
    main()
