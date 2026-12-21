"""Safety of working annotation documents and Raven table exports."""

import pytest
from conftest import ramp

from sound import (
    Annotation,
    AnnotationFile,
    SaveInProgressError,
    open_sound,
    read_annotations,
    write_annotations,
    write_raven_selections,
    write_sidecar,
)
from sound import _persistence as persistence


def test_raven_requires_explicit_replacement(make_wav, tmp_path):
    table = tmp_path / "events.TXT"
    with open_sound(make_wav("a.wav", ramp(10))) as snd:
        assert write_raven_selections(table, [Annotation(0, 5)], snd) == table
        before = table.read_bytes()
        with pytest.raises(FileExistsError, match="overwrite=True"):
            write_raven_selections(table, [], snd)
        assert table.read_bytes() == before
        write_raven_selections(table, [], snd, overwrite=True)
        assert table.read_bytes().splitlines() == before.splitlines()[:1]


def test_wrong_export_paths_leave_originals_intact(make_wav, tmp_path):
    audio = make_wav("a.WAV", ramp(10))
    sidecar = write_sidecar(audio)
    notes = write_annotations(tmp_path / "notes.annot.json", [Annotation(1, 4)])
    with open_sound(sidecar) as snd:
        for path in (audio, sidecar, notes):
            before = path.read_bytes()
            with pytest.raises(ValueError, match=r"\.txt"):
                write_raven_selections(path, notes, snd, overwrite=True)
            if path != notes:
                with pytest.raises(ValueError, match="audio or sidecar"):
                    write_annotations(path, [])
            assert path.read_bytes() == before
        with pytest.raises(ValueError, match=r"\.txt"):
            write_raven_selections(tmp_path / "events", notes, snd)
        assert not (tmp_path / "events").exists()


def test_raven_protects_input_document_even_with_txt_suffix(make_wav, tmp_path):
    path = write_annotations(tmp_path / "notes.txt", [Annotation(1, 4)])
    before = path.read_bytes()
    with open_sound(make_wav("a.wav", ramp(10))) as snd:
        with pytest.raises(ValueError, match="source file"):
            write_raven_selections(path, path, snd, overwrite=True)
    assert path.read_bytes() == before


def test_source_aliases_protected_across_slices_and_offline_edits(make_wav, tmp_path):
    first = make_wav("first.wav", ramp(10))
    second = make_wav("second.wav", ramp(10))
    sidecar = write_sidecar([first, second])
    with open_sound(sidecar) as snd:
        doc = AnnotationFile.from_sound(snd, [Annotation(1, 4)])
        excerpt = snd.slice_frames(0, 5)
        for source in (second, sidecar):
            alias = tmp_path / (source.name + ".txt")
            alias.hardlink_to(source)
            with pytest.raises(ValueError, match="source file"):
                write_raven_selections(alias, [], excerpt, overwrite=True)
            assert alias.samefile(source)
        wave_alias = tmp_path / "copy.wav"
        wave_alias.hardlink_to(first)
        with pytest.raises(ValueError, match="recording itself"):
            excerpt.write(wave_alias, overwrite=True)
        assert wave_alias.samefile(first)

    for source in (second, sidecar):
        alias = tmp_path / (source.name + ".json")
        alias.hardlink_to(source)
        with pytest.raises(ValueError, match="source file"):
            doc.write(alias)
        assert alias.samefile(source)


@pytest.mark.parametrize("raven", [True, False])
def test_text_writers_lock_and_clean_up_failed_replacements(
    make_wav, tmp_path, monkeypatch, raven
):
    target = tmp_path / ("export.txt" if raven else "notes.annot.json")
    unrelated = target.with_name(target.name + ".part")
    unrelated.write_bytes(b"other writer")
    with open_sound(make_wav("a.wav", ramp(10))) as snd:

        def save(items):
            if raven:
                write_raven_selections(target, items, snd, overwrite=True)
            else:
                write_annotations(target, items)

        save([Annotation(1, 4)])
        before = target.read_bytes()
        with persistence.file_lock(target), pytest.raises(SaveInProgressError):
            save([])
        assert target.read_bytes() == before

        def fail(stage, destination):
            assert destination == target
            assert stage != unrelated and stage.parent == target.parent
            assert stage.read_bytes()
            raise PermissionError("injected failure")

        with monkeypatch.context() as patch:
            patch.setattr(persistence.os, "replace", fail)
            with pytest.raises(PermissionError, match="injected failure"):
                save([])
        assert target.read_bytes() == before
        assert list(tmp_path.glob("*.part")) == [unrelated]
        assert unrelated.read_bytes() == b"other writer"
        save([])
        if not raven:
            assert read_annotations(target) == []
