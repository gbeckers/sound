"""Preserve original bytes through failed or interrupted save operations."""

import dataclasses
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import ramp, wav_bytes

from sound import (
    AudioFile,
    Channel,
    SaveInProgressError,
    SaveRecoveryError,
    Segment,
    Sidecar,
    _sidecar,
    _wavewriter,
    dump_sidecar,
    load_sidecar,
    open_sound,
    recover_save,
    save_sidecar,
    sound_from_sidecar,
    write_sidecar,
)
from sound import _persistence as persistence


def visible(directory):
    return {
        p.name: p.read_bytes()
        for p in directory.iterdir()
        if not p.name.endswith(".lock")
    }


@pytest.fixture
def recording(tmp_path):
    source = tmp_path / "source.wav"
    source.write_bytes(wav_bytes(ramp(20)))
    audio = tmp_path / "export.wav"
    sidecar = tmp_path / "export.sound.yaml"
    return source, audio, sidecar


def originals(audio, sidecar, state):
    if state in ("audio", "both"):
        audio.write_bytes(wav_bytes(ramp(5)))
    if state in ("sidecar", "both"):
        sidecar.write_text(
            "# original calibration\nsound: 1\nsegments: [export.wav]\nsamplerate: 47999.2\n",
            encoding="utf-8",
        )


@pytest.mark.parametrize(
    ("state", "wanted", "point"),
    [
        (state, wanted, point)
        for state in ("none", "audio", "sidecar", "both")
        for wanted in (False, True)
        for point in (
            "backup",
            "backup_sidecar",
            "publish_audio",
            "publish_sidecar",
            "validate",
        )
        if not (point == "backup" and state == "none")
        and not (point == "backup_sidecar" and state not in ("sidecar", "both"))
        and not (point == "publish_sidecar" and not wanted)
    ],
)
def test_failed_pair_save_restores_exact_original_state(
    recording, state, wanted, point, monkeypatch
):
    source, audio, sidecar = recording
    originals(audio, sidecar, state)
    before = visible(audio.parent)
    real_replace = os.replace
    failed = False

    def replace(src, dst):
        nonlocal failed
        src, dst = Path(src), Path(dst)
        matches = (
            (point == "backup" and dst.name.endswith(".backup"))
            or (
                point == "backup_sidecar"
                and src == sidecar
                and dst.name.endswith(".backup")
            )
            or (
                point == "publish_audio" and dst == audio and src.name.endswith(".part")
            )
            or (
                point == "publish_sidecar"
                and dst == sidecar
                and src.name.endswith(".part")
            )
        )
        if matches and not failed:
            failed = True
            raise PermissionError("injected publication failure")
        return real_replace(src, dst)

    monkeypatch.setattr(persistence.os, "replace", replace)
    if point == "validate":

        def fail(*args):
            raise ValueError("injected validation failure")

        monkeypatch.setattr(_wavewriter, "_what_is_lost", fail)
    with AudioFile(source, channels=[Channel("mic", 2.0, "Pa")]) as sound:
        with pytest.raises((PermissionError, ValueError), match="injected"):
            sound.write(audio, overwrite=True, sidecar=wanted)
    assert visible(audio.parent) == before
    assert source.read_bytes() == before[source.name]


@pytest.mark.parametrize("failure", ["serialize", "flush", "replace"])
@pytest.mark.parametrize("api", ["dump", "save", "write"])
def test_atomic_sidecar_failure_preserves_original(
    recording, failure, api, monkeypatch
):
    source, audio, sidecar = recording
    text = "# important notes\nsound: 1\nsegments: [source.wav]\nsamplerate: 47999.2\n"
    sidecar.write_text(text, encoding="utf-8")
    old = sidecar.read_bytes()
    description = dataclasses.replace(load_sidecar(sidecar), samplerate=48001.5)
    if failure == "serialize":
        if api == "save":
            ruamel = pytest.importorskip("ruamel.yaml")

            def broken_dump(self, document, stream):
                stream.write("partial YAML")
                raise ValueError("injected serializer failure")

            monkeypatch.setattr(ruamel.YAML, "dump", broken_dump)
        else:

            def broken_dump(*args, **kwargs):
                raise ValueError("injected serializer failure")

            monkeypatch.setattr(_sidecar.yaml, "safe_dump", broken_dump)
    elif failure == "flush":

        def fail(*args):
            raise OSError("injected flush failure")

        monkeypatch.setattr(persistence.os, "fsync", fail)
    else:
        real_replace = os.replace

        def replace(src, dst):
            if Path(dst) == sidecar:
                raise PermissionError("injected replacement failure")
            return real_replace(src, dst)

        monkeypatch.setattr(persistence.os, "replace", replace)
    with pytest.raises((ValueError, OSError), match="injected"):
        if api == "dump":
            dump_sidecar(description, sidecar)
        elif api == "save":
            save_sidecar(description, sidecar)
        else:
            write_sidecar(source, path=sidecar, overwrite=True)
    assert sidecar.read_bytes() == old
    assert set(visible(sidecar.parent)) == {source.name, sidecar.name}


def test_overwrite_false_is_checked_inside_sidecar_lock(recording, monkeypatch):
    source, audio, sidecar = recording
    real_write = _sidecar._write_sidecar

    def raced_write(description, path, *, overwrite):
        path.write_text("created before lock acquisition", encoding="utf-8")
        return real_write(description, path, overwrite=overwrite)

    monkeypatch.setattr(_sidecar, "_write_sidecar", raced_write)
    with pytest.raises(FileExistsError):
        write_sidecar(source, path=sidecar)
    assert sidecar.read_text() == "created before lock acquisition"


def test_rollback_failure_retains_originals_and_reports_both_errors(
    recording, monkeypatch
):
    source, audio, sidecar = recording
    originals(audio, sidecar, "both")
    before = visible(audio.parent)
    real_replace = os.replace

    def replace(src, dst):
        src, dst = Path(src), Path(dst)
        if dst == sidecar and src.name.endswith(".part"):
            raise PermissionError("publish failed")
        if src.name.endswith(".backup"):
            raise PermissionError("rollback failed")
        return real_replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(persistence.os, "replace", replace)
        with AudioFile(source, channels=[Channel("mic", 2, "Pa")]) as sound:
            with pytest.raises(SaveRecoveryError) as error:
                sound.write(audio, overwrite=True)
    assert "publish failed" in str(error.value.original_error)
    assert "rollback failed" in str(error.value.recovery_error)
    assert ".backup" in str(error.value)
    assert len(list(audio.parent.glob("*.backup"))) == 2
    for path in (audio, sidecar):
        with pytest.raises(SaveInProgressError):
            open_sound(path)
    with pytest.raises(SaveInProgressError):
        load_sidecar(sidecar)
    with pytest.raises(SaveInProgressError):
        dump_sidecar(Sidecar((Segment((audio.name,)),)), sidecar)
    with AudioFile(source) as sound, pytest.raises(SaveInProgressError):
        sound.write(audio)
    with pytest.raises(SaveInProgressError):
        sound_from_sidecar(Sidecar((Segment((audio.name,)),)), audio.parent)
    recover_save(audio)
    assert visible(audio.parent) == before
    recover_save(sidecar)  # idempotent


def test_committed_cleanup_failure_keeps_new_consistent_pair(recording, monkeypatch):
    source, audio, sidecar = recording
    originals(audio, sidecar, "both")
    real_unlink = Path.unlink

    def unlink(path, *args, **kwargs):
        if path.name.endswith(".backup"):
            raise PermissionError("backup cleanup failed")
        return real_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", unlink)
        with AudioFile(source, channels=[Channel("mic", 2, "Pa")]) as sound:
            with pytest.raises(SaveRecoveryError, match="cleanup failed"):
                sound.write(audio, overwrite=True)
    recover_save(sidecar)
    with open_sound(sidecar) as sound:
        assert sound.nframes == 20
        assert sound.channels[0].scale == 2
    assert not list(audio.parent.glob("*.backup"))


def run_child(directory, code):
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code), str(directory)],
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
        },
        capture_output=True,
        text=True,
        timeout=20,
    )


@pytest.mark.parametrize(
    ("state", "point"),
    [
        (state, point)
        for state in ("none", "both")
        for point in (
            "preparing",
            "publishing",
            "backup",
            "audio",
            "sidecar",
            "committed",
            "rolled_back",
        )
        if not (point == "backup" and state == "none")
    ],
)
def test_process_death_is_detected_and_recoverable(recording, point, state):
    source, audio, sidecar = recording
    originals(audio, sidecar, state)
    before = visible(audio.parent)
    child = run_child(
        audio.parent,
        f"""
        import os, sys
        from pathlib import Path
        from sound import AudioFile, Channel
        from sound import _persistence as p
        root = Path(sys.argv[1])
        point = {point!r}
        real_record = p.PairSave._write_record
        def record(self, state):
            real_record(self, state)
            if state == point:
                os._exit(91)
        p.PairSave._write_record = record
        real_replace = os.replace
        def replace(src, dst):
            src, dst = Path(src), Path(dst)
            if point == 'rolled_back' and dst.name == 'export.sound.yaml' and src.name.endswith('.part'):
                raise PermissionError('force rollback')
            result = real_replace(src, dst)
            if (point == 'backup' and dst.name.endswith('.backup')) or (
                src.name.endswith('.part') and (
                    (point == 'audio' and dst.name == 'export.wav') or
                    (point == 'sidecar' and dst.name == 'export.sound.yaml')
                )
            ):
                os._exit(91)
            return result
        p.os.replace = replace
        with AudioFile(root / 'source.wav', channels=[Channel('mic', 2, 'Pa')]) as sound:
            sound.write(root / 'export.wav', overwrite=True)
    """,
    )
    assert child.returncode == 91, child.stderr
    for path in (audio, sidecar):
        with pytest.raises(SaveInProgressError):
            open_sound(path)
    with pytest.raises(SaveInProgressError):
        load_sidecar(sidecar)
    recover_save(sidecar)
    if point == "committed":
        with open_sound(sidecar) as sound:
            assert sound.nframes == 20
            assert sound.channels[0].scale == 2
        assert set(visible(audio.parent)) == {source.name, audio.name, sidecar.name}
    else:
        assert visible(audio.parent) == before


def test_active_writer_blocks_other_processes_and_recovery(recording):
    source, audio, sidecar = recording
    with persistence.destination_lock(audio):
        child = run_child(
            audio.parent,
            """
            import sys
            from pathlib import Path
            from sound import recover_save, SaveInProgressError, write_sidecar
            root = Path(sys.argv[1])
            for operation in (lambda: recover_save(root / 'export.wav'),
                              lambda: write_sidecar(root / 'source.wav', path=root / 'export.sound.yaml')):
                try:
                    operation()
                except SaveInProgressError:
                    pass
                else:
                    raise AssertionError('writer lock was bypassed')
            print('locked')
        """,
        )
    assert child.returncode == 0, child.stderr
    assert child.stdout.strip() == "locked"


def test_recovery_refuses_modified_files_without_touching_other_backups(
    recording, monkeypatch
):
    source, audio, sidecar = recording
    originals(audio, sidecar, "both")

    def fail_cleanup(self):
        raise PermissionError("injected cleanup failure")

    with monkeypatch.context() as patch:
        patch.setattr(persistence.PairSave, "cleanup", fail_cleanup)
        with AudioFile(source, channels=[Channel("mic", 2, "Pa")]) as sound:
            with pytest.raises(SaveRecoveryError):
                sound.write(audio, overwrite=True)
    audio.write_bytes(b"externally modified")
    before = visible(audio.parent)
    with pytest.raises(SaveRecoveryError, match="changed or are missing"):
        recover_save(audio)
    assert visible(audio.parent) == before


def test_recovery_validates_record_paths_before_modifying_files(recording):
    source, audio, sidecar = recording
    transaction = persistence.PairSave(audio, overwrite=True)
    with persistence.destination_lock(audio):
        transaction.prepare()
    record = json.loads(transaction.record.read_text())
    record["entries"][0]["name"] = "../source.wav"
    transaction.record.write_text(json.dumps(record))
    before = visible(audio.parent)
    with pytest.raises(SaveRecoveryError, match="sibling file names"):
        recover_save(audio)
    assert visible(audio.parent) == before


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_atomic_sidecar_save_preserves_permissions(recording):
    source, audio, sidecar = recording
    sidecar.write_text("sound: 1\nsegments: [source.wav]\n")
    sidecar.chmod(0o640)
    save_sidecar(load_sidecar(sidecar), sidecar)
    assert sidecar.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize("point", ["audio", "committed"])
def test_interrupted_removal_of_obsolete_sidecar_recovers_consistently(
    recording, point
):
    source, audio, sidecar = recording
    originals(audio, sidecar, "both")
    before = visible(audio.parent)
    child = run_child(
        audio.parent,
        f"""
        import os, sys
        from pathlib import Path
        from sound import AudioFile
        from sound import _persistence as p
        root = Path(sys.argv[1])
        real_replace = os.replace
        def replace(src, dst):
            result = real_replace(src, dst)
            if {point!r} == 'audio' and Path(dst).name == 'export.wav' and str(src).endswith('.part'):
                os._exit(91)
            return result
        p.os.replace = replace
        real_record = p.PairSave._write_record
        def record(self, state):
            real_record(self, state)
            if state == {point!r}:
                os._exit(91)
        p.PairSave._write_record = record
        with AudioFile(root / 'source.wav') as sound:
            sound.write(root / 'export.wav', overwrite=True, sidecar=False)
    """,
    )
    assert child.returncode == 91, child.stderr
    recover_save(audio)
    if point == "audio":
        assert visible(audio.parent) == before
    else:
        assert not sidecar.exists()
        with open_sound(audio) as sound:
            assert sound.nframes == 20 and sound.samplerate == 48000


def test_recovery_can_itself_be_interrupted_and_repeated(recording, monkeypatch):
    source, audio, sidecar = recording
    originals(audio, sidecar, "both")
    before = visible(audio.parent)
    real_replace = os.replace

    def replace(src, dst):
        if Path(src).name.endswith(".backup") or (
            Path(dst) == sidecar and Path(src).name.endswith(".part")
        ):
            raise PermissionError("injected failure")
        return real_replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(persistence.os, "replace", replace)
        with AudioFile(source, channels=[Channel("mic", 2, "Pa")]) as sound:
            with pytest.raises(SaveRecoveryError):
                sound.write(audio, overwrite=True)
    child = run_child(
        audio.parent,
        """
        import os, sys
        from pathlib import Path
        from sound import recover_save
        from sound import _persistence as p
        real_replace = os.replace
        def replace(src, dst):
            result = real_replace(src, dst)
            if str(src).endswith('.backup'):
                os._exit(91)
            return result
        p.os.replace = replace
        recover_save(Path(sys.argv[1]) / 'export.wav')
    """,
    )
    assert child.returncode == 91, child.stderr
    recover_save(audio)
    assert visible(audio.parent) == before


@pytest.mark.parametrize("fail_at", range(1, 13))
def test_flush_failures_leave_original_or_committed_pair(
    recording, monkeypatch, fail_at
):
    source, audio, sidecar = recording
    originals(audio, sidecar, "both")
    before = visible(audio.parent)
    real_sync = os.fsync
    calls = 0
    failed = False

    def sync(descriptor):
        nonlocal calls, failed
        calls += 1
        if calls == fail_at:
            failed = True
            raise OSError("injected sync failure")
        return real_sync(descriptor)

    with monkeypatch.context() as patch:
        patch.setattr(persistence.os, "fsync", sync)
        with AudioFile(source, channels=[Channel("mic", 2, "Pa")]) as sound:
            try:
                sound.write(audio, overwrite=True)
            except OSError as error:
                assert "injected sync failure" in str(error)
    # Windows performs fewer directory-sync operations. Every injected point
    # that exists must still leave a complete old or new pair after recovery.
    if persistence._record_path(persistence._key(audio)).exists():
        recover_save(audio)
    if audio.read_bytes() == before[audio.name]:
        assert visible(audio.parent) == before
    else:
        with open_sound(sidecar) as sound:
            assert sound.nframes == 20 and sound.channels[0].scale == 2
    assert failed == (calls >= fail_at)


def test_reading_does_not_create_save_artifacts(recording):
    source, audio, sidecar = recording
    before = set(source.parent.iterdir())
    with open_sound(source) as sound:
        assert sound.nframes == 20
    assert set(source.parent.iterdir()) == before


@pytest.mark.parametrize("collision", ["single", "stage", "backup", "journal"])
def test_temporary_name_collisions_do_not_remove_existing_files(
    recording, monkeypatch, collision
):
    source, audio, sidecar = recording
    token = "1" * 32
    if collision == "single":
        reserved = sidecar.with_name(f".{sidecar.name}.{token}.part")
    elif collision == "journal":
        reserved = sidecar.with_name(f".{sidecar.name}.{token}.journal.part")
    else:
        ending = "part" if collision == "stage" else "backup"
        reserved = audio.with_name(f".{audio.name}.{token}.{ending}")
    reserved.write_bytes(b"not owned by this save")
    before = visible(audio.parent)
    monkeypatch.setattr(persistence.uuid, "uuid4", lambda: SimpleNamespace(hex=token))
    with pytest.raises(FileExistsError):
        if collision == "single":
            dump_sidecar(Sidecar((Segment((source.name,)),)), sidecar)
        else:
            with AudioFile(source) as sound:
                sound.write(audio)
    assert visible(audio.parent) == before


def test_uncommitted_internal_save_restores_originals(recording):
    source, audio, sidecar = recording
    originals(audio, sidecar, "both")
    before = visible(audio.parent)
    with pytest.raises(RuntimeError, match="not committed"):
        with persistence.paired_save(audio, overwrite=True) as transaction:
            transaction.stage(audio).write_bytes(b"unfinished")
    assert visible(audio.parent) == before


def test_missing_second_backup_stops_recovery_before_restoring_first(
    recording, monkeypatch
):
    source, audio, sidecar = recording
    originals(audio, sidecar, "both")
    real_replace = os.replace

    def replace(src, dst):
        if Path(src).name.endswith(".backup") or (
            Path(dst) == sidecar and Path(src).name.endswith(".part")
        ):
            raise PermissionError("injected failure")
        return real_replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(persistence.os, "replace", replace)
        with AudioFile(source, channels=[Channel("mic", 2, "Pa")]) as sound:
            with pytest.raises(SaveRecoveryError):
                sound.write(audio, overwrite=True)
    transaction = persistence._load_transaction(audio)
    transaction.backup(sidecar).unlink()
    before = visible(audio.parent)
    with pytest.raises(SaveRecoveryError, match="changed or are missing"):
        recover_save(audio)
    assert visible(audio.parent) == before


def test_malformed_record_is_retained_and_blocks_opening(recording):
    source, audio, sidecar = recording
    originals(audio, sidecar, "both")
    record = persistence._record_path(persistence._key(audio))
    record.write_text('{"version": 1,')
    before = visible(audio.parent)
    with pytest.raises(SaveRecoveryError):
        recover_save(audio)
    assert visible(audio.parent) == before
    with pytest.raises(SaveInProgressError):
        open_sound(audio)
