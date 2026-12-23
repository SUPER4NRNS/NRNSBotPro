#!/usr/bin/env python3
"""NRNSBot realtime data backup with SQLite-consistent snapshots.

The bot never calls this module in its request path. A host systemd service runs it
independently, so an unavailable CIFS destination cannot block QQ message handling.
"""

from __future__ import annotations

import ctypes
import errno
import json
import logging
import os
import select
import signal
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import subprocess

SOURCE = Path(os.environ.get(
    "BACKUP_SOURCE", "/vol2/nrns-revival/NRNSBot/source/NRNSBot/app/data"
))
DESTINATION = Path(os.environ.get(
    "BACKUP_DESTINATION", "/vol02/1000-0-9761f0c9/ONEBOT/data"
))
MOUNT_POINT = Path(os.environ.get(
    "BACKUP_MOUNT_POINT", "/vol02/1000-0-9761f0c9"
))
WORK_DIRECTORY = Path(os.environ.get(
    "BACKUP_WORK_DIRECTORY", "/vol2/nrns-revival/NRNSBot/backups/realtime-backup"
))
PERIODIC_SECONDS = int(os.environ.get("BACKUP_PERIODIC_SECONDS", "300"))
RETRY_SECONDS = int(os.environ.get("BACKUP_RETRY_SECONDS", "2"))
QUIET_SECONDS = float(os.environ.get("BACKUP_QUIET_SECONDS", "2"))
SQLITE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}
TRANSIENT_SUFFIXES = ("-wal", "-shm", "-journal")
LOGGER = logging.getLogger("nrnsbot-backup")
RUNNING = True


class TargetUnavailable(RuntimeError):
    """The remote destination is not mounted or did not accept a sync."""


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def file_signature(path: Path) -> dict:
    stat = path.stat()
    result = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    for suffix in TRANSIENT_SUFFIXES:
        sidecar = Path(str(path) + suffix)
        try:
            sidecar_stat = sidecar.stat()
            result[suffix] = [sidecar_stat.st_size, sidecar_stat.st_mtime_ns]
        except FileNotFoundError:
            result[suffix] = None
    return result


def sqlite_backup(source: Path, staged: Path) -> None:
    """Use SQLite's online backup API, then verify the staged snapshot."""
    staged.parent.mkdir(parents=True, exist_ok=True)
    temporary = staged.with_name(f".{staged.name}.{os.getpid()}.tmp")
    temporary.unlink(missing_ok=True)
    source_connection = None
    target_connection = None
    try:
        source_connection = sqlite3.connect(
            source.resolve().as_uri() + "?mode=ro", uri=True, timeout=15
        )
        target_connection = sqlite3.connect(temporary, timeout=15)
        source_connection.backup(target_connection, pages=256, sleep=0.05)
        target_connection.close()
        target_connection = None
        source_connection.close()
        source_connection = None
        check = sqlite3.connect(temporary)
        try:
            result = check.execute("PRAGMA quick_check").fetchone()
        finally:
            check.close()
        if not result or result[0] != "ok":
            raise RuntimeError(f"SQLite quick_check failed: {result}")
        os.replace(temporary, staged)
    finally:
        if target_connection is not None:
            target_connection.close()
        if source_connection is not None:
            source_connection.close()
        temporary.unlink(missing_ok=True)


def require_remote_mount() -> None:
    """Never write to the root filesystem if the CIFS mount has disappeared."""
    result = subprocess.run(
        ["findmnt", "-n", "-M", str(MOUNT_POINT), "-o", "FSTYPE"],
        capture_output=True, text=True, timeout=3, check=False,
    )
    filesystem = result.stdout.strip()
    if result.returncode != 0 or filesystem not in {"cifs", "nfs", "nfs4"}:
        raise TargetUnavailable("backup destination is not mounted remotely")
    DESTINATION.mkdir(parents=True, exist_ok=True)
    os.statvfs(DESTINATION)


def run_rsync(source: Path, destination: Path, sqlite_only: bool = False) -> None:
    command = [
        "rsync", "-rlt", "--safe-links", "--modify-window=1", "--timeout=20",
    ]
    if sqlite_only:
        command += ["--include=*/", "--include=*.db", "--exclude=*"]
    else:
        command += [
            "--exclude=*.db", "--exclude=*.sqlite", "--exclude=*.sqlite3",
            "--exclude=*-wal", "--exclude=*-shm", "--exclude=*-journal",
        ]
    command += [str(source) + "/", str(destination) + "/"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=90, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[-500:]
        raise TargetUnavailable(f"rsync failed ({result.returncode}): {detail}")


def load_state(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def sync_once() -> dict:
    require_remote_mount()
    staging = WORK_DIRECTORY / "sqlite"
    state_path = WORK_DIRECTORY / "state.json"
    staging.mkdir(parents=True, exist_ok=True)
    state = load_state(state_path)
    signatures = state.setdefault("signatures", {})
    databases = sorted(
        path for path in SOURCE.rglob("*")
        if path.is_file() and path.suffix.lower() in SQLITE_SUFFIXES
    )
    errors = []
    for source in databases:
        relative = source.relative_to(SOURCE)
        key = relative.as_posix()
        staged = staging / relative
        try:
            signature = file_signature(source)
            if signatures.get(key) != signature or not staged.is_file():
                sqlite_backup(source, staged)
                signatures[key] = signature
        except Exception as exc:  # Back up the other databases before retrying.
            errors.append(f"{key}: {exc}")
    atomic_json(state_path, state)

    run_rsync(SOURCE, DESTINATION)
    run_rsync(staging, DESTINATION, sqlite_only=True)
    if errors:
        raise RuntimeError("SQLite snapshots pending: " + "; ".join(errors[:5]))

    file_count = sum(1 for path in SOURCE.rglob("*") if path.is_file())
    status = {
        "last_success": datetime.now(timezone.utc).isoformat(),
        "source": str(SOURCE),
        "source_file_count": file_count,
        "sqlite_snapshot_count": len(databases),
        "pid": os.getpid(),
    }
    atomic_json(DESTINATION / ".nrns-backup-status.json", status)
    return status


class InotifyWatcher:
    """Small stdlib-only recursive inotify watcher; events only trigger full reconciliation."""

    # Do not watch IN_ATTRIB: backup reads can update atime and retrigger themselves.
    MASK = 0x00000008 | 0x00000040 | 0x00000080 | 0x00000100 | 0x00000200

    def __init__(self, root: Path):
        self.root = root
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self.libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1 failed")
        self.refresh()

    def refresh(self) -> None:
        for directory, _, _ in os.walk(self.root):
            watch = self.libc.inotify_add_watch(self.fd, os.fsencode(directory), self.MASK)
            if watch < 0 and ctypes.get_errno() not in {errno.EACCES, errno.ENOENT}:
                raise OSError(ctypes.get_errno(), f"inotify_add_watch failed: {directory}")

    def wait(self, timeout: float) -> bool:
        readable, _, _ = select.select([self.fd], [], [], timeout)
        if not readable:
            return False
        try:
            while os.read(self.fd, 65536):
                pass
        except BlockingIOError:
            pass
        return True

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


def stop(_signum, _frame) -> None:
    global RUNNING
    RUNNING = False


def run() -> None:
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    watcher = InotifyWatcher(SOURCE)
    pending = True
    last_change = 0.0
    next_attempt = 0.0
    next_periodic = time.monotonic() + PERIODIC_SECONDS
    last_error_log = 0.0
    try:
        while RUNNING:
            now = time.monotonic()
            periodic_due = now >= next_periodic
            change_due = pending and now - last_change >= QUIET_SECONDS and now >= next_attempt
            if periodic_due or change_due:
                next_periodic = now + PERIODIC_SECONDS
                try:
                    status = sync_once()
                    pending = False
                    next_attempt = 0.0
                    LOGGER.info(
                        "backup synchronized: %s files, %s SQLite snapshots",
                        status["source_file_count"], status["sqlite_snapshot_count"],
                    )
                except Exception as exc:
                    pending = True
                    next_attempt = now + RETRY_SECONDS
                    if now - last_error_log >= 60:
                        LOGGER.warning("backup waiting or retrying: %s", exc)
                        last_error_log = now
            if watcher.wait(0.5):
                pending = True
                last_change = time.monotonic()
                watcher.refresh()
    finally:
        watcher.close()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    run()
