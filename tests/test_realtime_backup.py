from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import realtime_backup as backup


class RealtimeBackupTests(unittest.TestCase):
    def test_sqlite_online_backup_captures_committed_wal_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "live.db"
            staged = root / "staging" / "live.db"
            connection = sqlite3.connect(source)
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("CREATE TABLE items (value TEXT)")
            connection.execute("INSERT INTO items VALUES ('committed')")
            connection.commit()
            self.assertTrue(Path(str(source) + "-wal").exists())

            backup.sqlite_backup(source, staged)
            with closing(sqlite3.connect(staged)) as snapshot:
                self.assertEqual(
                    snapshot.execute("SELECT value FROM items").fetchone()[0], "committed"
                )
                self.assertEqual(snapshot.execute("PRAGMA quick_check").fetchone()[0], "ok")
            connection.close()

    def test_sync_builds_snapshot_and_status_without_blocking_on_rsync(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            destination = root / "destination"
            work = root / "work"
            source.mkdir()
            (source / "group").mkdir()
            (source / "group" / "settings.json").write_text('{"enabled":true}', encoding="utf-8")
            with closing(sqlite3.connect(source / "group" / "data.db")) as connection:
                connection.execute("CREATE TABLE values_table (value INTEGER)")
                connection.execute("INSERT INTO values_table VALUES (42)")
                connection.commit()

            with patch.multiple(
                backup, SOURCE=source, DESTINATION=destination, WORK_DIRECTORY=work
            ), patch.object(backup, "require_remote_mount"), patch.object(
                backup, "run_rsync"
            ) as rsync:
                status = backup.sync_once()

            self.assertEqual(status["source_file_count"], 2)
            self.assertEqual(status["sqlite_snapshot_count"], 1)
            self.assertEqual(rsync.call_count, 2)
            self.assertTrue((work / "sqlite" / "group" / "data.db").is_file())
            saved_status = json.loads(
                (destination / ".nrns-backup-status.json").read_text(encoding="utf-8")
            )
            self.assertEqual(saved_status["source_file_count"], 2)

    def test_unmounted_remote_destination_is_rejected(self):
        result = SimpleNamespace(returncode=1, stdout="")
        with patch.object(backup.subprocess, "run", return_value=result):
            with self.assertRaises(backup.TargetUnavailable):
                backup.require_remote_mount()


if __name__ == "__main__":
    unittest.main()
