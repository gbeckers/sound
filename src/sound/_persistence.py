"""Atomic text replacement and recoverable audio/sidecar publication.

Locks coordinate cooperating writers. The persistent lock inode must not be
unlinked: another process may already be waiting on it. Transaction records
are replaced atomically; their paths are always derived from validated names.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import stat
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any


class SaveInProgressError(OSError):
    """A save is active or has left a transaction requiring recovery."""


class SaveRecoveryError(OSError):
    """Recovery could not finish; transaction files have been retained.

    ``original_error`` and ``recovery_error`` preserve both failures when an
    automatic rollback fails. See the message for the transaction record.
    """

    def __init__(
        self,
        message: str,
        *,
        original_error: BaseException | None = None,
        recovery_error: BaseException | None = None,
    ) -> None:
        super().__init__(message)
        self.original_error = original_error
        self.recovery_error = recovery_error


def _canonical(path: str | Path) -> Path:
    path = Path(path)
    return path.parent.resolve() / path.name


def _key(path: str | Path) -> Path:
    path = _canonical(path)
    return (
        path
        if path.suffix.lower() in (".yaml", ".yml")
        else path.with_name(path.stem + ".sound.yaml")
    )


def _record_path(key: Path) -> Path:
    return key.with_name(f".{key.name}.save.json")


def _identity(path: Path) -> list[int] | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(
            f"save paths must be regular files, not links or directories: {path}"
        )
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def _sync_directory(directory: Path) -> None:
    # Windows has no equivalent portable directory-fsync API in Python.
    if os.name != "posix":
        return
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        try:
            os.fsync(descriptor)
        except OSError as error:
            if error.errno not in (errno.EINVAL, errno.ENOTSUP):
                raise
    finally:
        os.close(descriptor)


@contextlib.contextmanager
def destination_lock(path: str | Path) -> Iterator[Path]:
    """Exclusively own a destination's persistent lock, without waiting."""
    key = _key(path)
    with file_lock(key):
        yield key


@contextlib.contextmanager
def file_lock(path: Path) -> Iterator[None]:
    """Lock one file by its full name, independently of any audio/sidecar pair."""
    key = _canonical(path)
    lock = key.with_name(f".{key.name}.lock")
    if lock.is_symlink():
        raise ValueError(f"save lock must not be a symlink: {lock}")
    with lock.open("a+b") as stream:
        # msvcrt locks a byte range. Opening in append mode avoids truncating
        # the file another process has locked.
        if stream.seek(0, os.SEEK_END) == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise SaveInProgressError(f"another save or recovery owns {key}") from error
        try:
            yield
        finally:
            if sys.platform == "win32":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def check_pending_save(path: str | Path) -> None:
    """Read-only guard; never creates files beside a recording."""
    record = _record_path(_key(path))
    if record.exists() or record.is_symlink():
        raise SaveInProgressError(
            f"unfinished or active save: {record}; after the writer stops, "
            f"call recover_save({str(path)!r})"
        )


def _write_text(path: Path, text: str, *, overwrite: bool = True) -> None:
    """Atomic replacement; caller owns the destination lock."""
    old = _identity(path)
    if old is not None and not overwrite:
        raise FileExistsError(
            f"{path} already exists; pass overwrite=True to replace it"
        )
    prepared = path.with_name(f".{path.name}.{uuid.uuid4().hex}.part")
    created = False
    try:
        stream = prepared.open("x", encoding="utf-8", newline="")
        created = True
        with stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if old is not None:
            prepared.chmod(stat.S_IMODE(path.stat().st_mode))
        os.replace(prepared, path)
        _sync_directory(path.parent)
    finally:
        if created:
            with contextlib.suppress(FileNotFoundError):
                prepared.unlink()


class PairSave:
    """A two-file save. Call prepare(), write the stages, then commit()."""

    def __init__(self, audio: Path, *, overwrite: bool) -> None:
        self.audio = _canonical(audio)
        self.key = _key(audio)
        self.record = _record_path(self.key)
        self.token = uuid.uuid4().hex
        self.data: dict[str, Any] = {
            "version": 1,
            "token": self.token,
            "state": "preparing",
            "entries": [],
        }
        self.overwrite = overwrite

    def stage(self, target: Path) -> Path:
        return self.key.parent / f".{target.name}.{self.token}.part"

    def backup(self, target: Path) -> Path:
        return self.key.parent / f".{target.name}.{self.token}.backup"

    @property
    def recovery_location(self) -> str:
        return (
            f"retained {self.record}; backup paths (where present): "
            f"{self.backup(self.audio)}, {self.backup(self.key)}"
        )

    @property
    def record_temporary(self) -> Path:
        return self.key.parent / f".{self.key.name}.{self.token}.journal.part"

    def _write_record(self, state: str) -> None:
        data = {**self.data, "state": state}
        _identity(self.record_temporary)  # refuse an unexpected symlink
        with self.record_temporary.open("w", encoding="utf-8", newline="") as stream:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(self.record_temporary, self.record)
        # Replacement is the logical state transition. A later directory-sync
        # failure must not roll committed outputs back under a committed record.
        self.data["state"] = state
        _sync_directory(self.key.parent)

    def prepare(self) -> None:
        check_pending_save(self.key)
        if _identity(self.record_temporary) is not None:
            raise FileExistsError(
                f"save temporary name is already taken: {self.record_temporary}"
            )
        for target in (self.audio, self.key):
            for reserved in (self.stage(target), self.backup(target)):
                if _identity(reserved) is not None:
                    raise FileExistsError(
                        f"save temporary name is already taken: {reserved}"
                    )
        for target in (self.audio, self.key):
            old = _identity(target)
            if old is not None and not self.overwrite:
                raise FileExistsError(
                    f"{target} already exists; pass overwrite=True to replace it"
                )
            self.data["entries"].append({"name": target.name, "old": old, "new": None})
        self._write_record("preparing")

    def commit(self, *, sidecar: bool) -> None:
        for entry in self.data["entries"]:
            target = self.key.parent / entry["name"]
            if _identity(target) != entry["old"]:
                raise SaveRecoveryError(
                    f"destination changed during save: {target}; record: {self.record}"
                )
            prepared = self.stage(target)
            wanted = target == self.audio or sidecar
            if wanted:
                entry["new"] = _identity(prepared)
                if entry["new"] is None:
                    raise ValueError(f"missing prepared output: {prepared}")
                if entry["old"] is not None:
                    prepared.chmod(stat.S_IMODE(target.stat().st_mode))
            elif prepared.exists():
                raise ValueError(f"unexpected prepared sidecar: {prepared}")
        self._write_record("publishing")
        for entry in self.data["entries"]:
            target = self.key.parent / entry["name"]
            if entry["old"] is not None:
                os.replace(target, self.backup(target))
        _sync_directory(self.key.parent)
        for entry in self.data["entries"]:
            target = self.key.parent / entry["name"]
            if entry["new"] is not None:
                os.replace(self.stage(target), target)
        _sync_directory(self.key.parent)
        self._write_record("committed")
        self._validate_files(committed=True)
        self.cleanup()

    def _validate_files(self, *, committed: bool = False) -> None:
        """Check every entry before recovery changes any of them."""
        for entry in self.data["entries"]:
            target = self.key.parent / entry["name"]
            actual = _identity(target)
            backup = _identity(self.backup(target))
            prepared = _identity(self.stage(target))
            old, new = entry["old"], entry["new"]
            if committed:
                valid = actual == new and backup in (None, old) and prepared is None
            elif self.data["state"] in ("preparing", "rolled_back"):
                valid = actual == old and backup is None
            else:
                valid = (
                    (actual == old and backup is None)
                    or (
                        old is not None and backup == old and actual in (None, new, old)
                    )
                    or (old is None and backup is None and actual in (None, new))
                )
                valid = valid and prepared in (None, new)
            if not valid:
                raise SaveRecoveryError(
                    f"recovery files changed or are missing for {target}; retained {self.record}"
                )

    def rollback(self) -> None:
        self._validate_files()
        for entry in self.data["entries"]:
            target = self.key.parent / entry["name"]
            if self.backup(target).exists():
                os.replace(self.backup(target), target)
            elif entry["old"] is None and target.exists():
                target.unlink()
        _sync_directory(self.key.parent)
        self._write_record("rolled_back")
        self.cleanup()

    def cleanup(self) -> None:
        for entry in self.data["entries"]:
            target = self.key.parent / entry["name"]
            for leftover in (self.stage(target), self.backup(target)):
                if _identity(leftover) is not None:
                    leftover.unlink()
        with contextlib.suppress(FileNotFoundError):
            self.record_temporary.unlink()
        with contextlib.suppress(FileNotFoundError):
            self.record.unlink()
        _sync_directory(self.key.parent)


@contextlib.contextmanager
def paired_save(audio: Path, *, overwrite: bool) -> Iterator[PairSave]:
    with destination_lock(audio):
        transaction = PairSave(audio, overwrite=overwrite)
        # A failed initial record write has not changed either destination.
        try:
            transaction.prepare()
        except BaseException as original:
            if transaction.record.exists() and transaction.data["entries"]:
                # Only ours: prepare refuses an existing record before entries.
                try:
                    transaction.rollback()
                except BaseException as recovery:
                    raise SaveRecoveryError(
                        f"save preparation failed; {transaction.recovery_location}; "
                        f"original error: {original}; recovery error: {recovery}",
                        original_error=original,
                        recovery_error=recovery,
                    ) from original
            if transaction.data["entries"]:
                with contextlib.suppress(FileNotFoundError):
                    transaction.record_temporary.unlink()
            raise
        try:
            yield transaction
            if transaction.data["state"] != "committed":
                raise RuntimeError("paired save was not committed")
        except BaseException as original:
            try:
                if transaction.data["state"] == "committed":
                    transaction._validate_files(committed=True)
                    transaction.cleanup()
                else:
                    transaction.rollback()
            except BaseException as recovery:
                location = (
                    transaction.recovery_location
                    if transaction.record.exists()
                    else "the new pair is committed; no transaction record remains"
                )
                raise SaveRecoveryError(
                    f"save failed and recovery could not finish; {location}; "
                    f"original error: {original}; recovery error: {recovery}",
                    original_error=original,
                    recovery_error=recovery,
                ) from original
            raise


def _load_transaction(path: str | Path) -> PairSave:
    key = _key(path)
    record = _record_path(key)
    _identity(record)
    data = json.loads(record.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("unsupported transaction record")
    token = data.get("token")
    if (
        not isinstance(token, str)
        or len(token) != 32
        or uuid.UUID(hex=token).hex != token
    ):
        raise ValueError("invalid transaction identifier")
    if data.get("state") not in ("preparing", "publishing", "committed", "rolled_back"):
        raise ValueError("invalid transaction state")
    entries = data.get("entries")
    if not isinstance(entries, list) or len(entries) != 2:
        raise ValueError("invalid transaction entries")
    names = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("invalid transaction entry")
        name = entry.get("name")
        if not isinstance(name, str) or Path(name).name != name or name in (".", ".."):
            raise ValueError("transaction paths must be sibling file names")
        names.append(name)
        for field in ("old", "new"):
            identity = entry.get(field)
            if identity is not None and (
                not isinstance(identity, list)
                or len(identity) != 4
                or not all(type(value) is int for value in identity)
            ):
                raise ValueError("invalid file identity")
    audio = key.parent / names[0]
    if (
        key.parent / names[1] != key
        or audio.suffix.lower() not in (".wav", ".wave", ".bwf")
        or _key(audio) != key
    ):
        raise ValueError("transaction does not describe this audio/sidecar pair")
    if data["state"] in ("publishing", "committed") and entries[0]["new"] is None:
        raise ValueError("published audio identity is missing")
    transaction = PairSave(audio, overwrite=True)
    transaction.token = token
    transaction.data = data
    return transaction


def recover_save(path: str | Path) -> None:
    """Recover an interrupted audio/sidecar save; refuses an active writer.

    Give the audio path or its associated sidecar. Uncommitted saves restore
    the previous state. Committed saves retain the new pair and finish cleanup.
    All recorded file identities are checked before changing destinations.
    Changed, missing or malformed recovery files are retained for inspection.
    No transaction is a no-op. The small hidden writer lock file is retained.
    """
    with destination_lock(path) as key:
        if not _record_path(key).exists() and not _record_path(key).is_symlink():
            return
        try:
            transaction = _load_transaction(key)
            if transaction.data["state"] == "committed":
                transaction._validate_files(committed=True)
                transaction.cleanup()
            else:
                transaction.rollback()
        except Exception as error:
            raise SaveRecoveryError(
                f"cannot recover save; retained {_record_path(key)}: {error}",
                recovery_error=error,
            ) from error
