"""Atomic, lock-protected writes for run state and artifact manifests.

Every writer that replaces a JSON document the gate later reads goes through
here: a crash must leave the previous file intact, and two processes writing
the same run must not interleave (the second either waits or times out).
"""

from __future__ import annotations

import errno
import json
import os
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

try:  # POSIX only; on Windows the writers keep atomic replace without a lock.
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

LOCK_TIMEOUT_SECONDS = 10.0
_held_locks = threading.local()


class LockTimeoutError(RuntimeError):
    """Raised when another process holds the document lock for too long."""


def _held_lock_paths() -> set[str]:
    held = getattr(_held_locks, "paths", None)
    if held is None:
        held = set()
        _held_locks.paths = held
    return held


def _replace(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temporary, path.stat().st_mode & 0o777)
        except FileNotFoundError:
            pass
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def run_directory(path: Path) -> Path | None:
    """Return ``<...>/runs/<run-id>`` when ``path`` sits inside a run."""
    parts = path.parts
    for index in range(len(parts) - 1, -1, -1):
        if parts[index] != "runs":
            continue
        if index + 2 < len(parts):
            return Path(*parts[: index + 2])
        return None
    return None


def lock_path_for(path: Path) -> Path:
    """One lock per run, so a run does not grow a sidecar per JSON file."""
    directory = run_directory(path)
    if directory is not None:
        return directory / ".lock"
    return path.with_name(path.name + ".lock")


@contextmanager
def file_lock(
    path: Path, *, timeout: float = LOCK_TIMEOUT_SECONDS, lock_path: Path | None = None
) -> Iterator[None]:
    """Hold an exclusive lock for ``path`` while a writer replaces it.

    The same thread may enter again. ``write_json_atomic`` locks on the way
    out, and the caller has to keep that lock from the moment it read the
    document, so a nested acquire must not wait on itself.
    """
    lock_path = lock_path or lock_path_for(path)
    key = os.path.normcase(os.path.abspath(lock_path))
    held = _held_lock_paths()
    if key in held:
        yield
        return
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+")
    try:
        if fcntl is not None:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN):
                        raise
                    if time.monotonic() >= deadline:
                        raise LockTimeoutError(
                            f"another writer holds {lock_path} for over {timeout:g}s"
                        ) from exc
                    time.sleep(0.05)
        held.add(key)
        try:
            yield
        finally:
            held.discard(key)
    finally:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def write_bytes_atomic(path: Path, content: bytes, *, lock: bool = True) -> None:
    with file_lock(path) if lock else _null_context():
        _replace(path, content)


@contextmanager
def _null_context() -> Iterator[None]:
    yield


def write_json_atomic(path: Path, payload: Any, *, lock: bool = True) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    write_bytes_atomic(path, text.encode("utf-8"), lock=lock)
