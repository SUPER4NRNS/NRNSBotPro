from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import tarfile
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "app" / "data"
LOG_DIR = ROOT / "app" / "logs"
BACKUP_DIR = Path(os.getenv("BACKUP_DIR", str(ROOT / "backups"))).resolve()
SQLITE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}


def _copy_sqlite(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    uri = source.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as reader:
        with closing(sqlite3.connect(destination)) as writer:
            reader.backup(writer)
            result = writer.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise RuntimeError(f"SQLite 备份完整性检查失败: {source}")


def create_backup() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    archive = BACKUP_DIR / f"nrnsbot-{timestamp}.tar.gz"
    with tempfile.TemporaryDirectory(prefix="snapshot-", dir=BACKUP_DIR) as temporary:
        snapshot = Path(temporary)
        for source_root, name in ((DATA_DIR, "data"), (LOG_DIR, "logs")):
            if not source_root.exists():
                continue
            for source in source_root.rglob("*"):
                if not source.is_file() or source.suffix in {".db-wal", ".db-shm"}:
                    continue
                destination = snapshot / name / source.relative_to(source_root)
                destination.parent.mkdir(parents=True, exist_ok=True)
                if source.suffix.lower() in SQLITE_SUFFIXES:
                    _copy_sqlite(source, destination)
                else:
                    shutil.copy2(source, destination)
        with tarfile.open(archive, "w:gz") as bundle:
            bundle.add(snapshot, arcname=".")

    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(archive.suffix + ".sha256").write_text(
        f"{digest}  {archive.name}\n", encoding="utf-8"
    )
    return archive


if __name__ == "__main__":
    print(create_backup())
