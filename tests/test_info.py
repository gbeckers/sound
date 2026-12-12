"""describe / format_info and the ``python -m sound info`` command."""

import struct
from html.parser import HTMLParser

import pytest
from conftest import bext_chunk, chunk, ramp, wav_bytes

from sound import (
    AudioFile,
    Info,
    SegmentedSound,
    describe,
    describe_path,
    format_bytes,
    format_duration,
    format_info,
    open_sound,
    write_sidecar,
)
from sound.__main__ import main


@pytest.fixture
def rich_wav(make_wav):
    """A WAVE file with bext, LIST-INFO, cue, iXML and an unknown chunk."""
    listinfo = chunk(b"LIST", b"INFO" + chunk(b"IART", b"G. Beckers\x00"))
    cue = struct.pack("<I", 1) + struct.pack("<II4sIII", 1, 4410, b"data", 0, 0, 4410)
    extra = (
        bext_chunk("2025-05-03", "04:12:10")
        + listinfo
        + chunk(b"cue ", cue)
        + chunk(b"iXML", b"<BWFXML><TAPE>001</TAPE></BWFXML>")
        + chunk(b"junk", b"hello\x00\x01\x02")
    )
    return make_wav("rec.wav", ramp(48000, 2), extra=extra)


def test_formatting_helpers():
    assert format_duration(3725.5) == "1:02:05.500"
    assert format_duration(0) == "0:00:00.000"
    assert format_bytes(512) == "512 bytes"
    assert format_bytes(1536) == "1.5 kB (1,536 bytes)"


def test_describe_audio_file(rich_wav):
    with AudioFile(rich_wav) as af:
        info = describe(af)
    assert info.label == "rec.wav"
    assert [s.label for s in info.children] == [
        "Recording",
        "Channels",
        "Metadata",
        "File",
    ]
    recording = info.find("Recording")
    assert recording.value == "one audio file"
    assert recording.find("duration").value == "0:00:01.000 (1.000000 s)"
    assert recording.find("frames").value == "48,000"
    assert recording.find("sample rate").value == "48,000 Hz"
    assert recording.find("start").value == "2025-05-03 04:12:10+00:00 (from bext)"
    assert info.find("Metadata", "recordist").value == "G. Beckers"
    assert info.find("File", "encoding").value == "WAVE/PCM_16"
    embedded = info.find("File", "embedded metadata")
    assert embedded.find("artist").value == "G. Beckers  [LIST-INFO/IART]"


def test_describe_lists_every_chunk_in_file_order(rich_wav):
    with AudioFile(rich_wav) as af:
        chunks = describe(af).find("File", "RIFF chunks")
    assert chunks.value == "RIFF/WAVE, 7 chunks"
    assert [c.label for c in chunks.children] == [
        "'fmt'",
        "'bext'",
        "'LIST-INFO'",
        "'cue'",
        "'iXML'",
        "'junk'",
        "'data'",
    ]
    assert chunks.find("'fmt'", "formattag").value == "0x0001 (WAVE_FORMAT_PCM)"
    assert chunks.find("'fmt'", "offset").value == "12"
    assert chunks.find("'bext'", "originationdate").value == "2025-05-03"
    assert chunks.find("'bext'", "reserved").value == "254 bytes, all zero"
    assert chunks.find("'bext'", "description").value == "(empty)"
    assert chunks.find("'LIST-INFO'", "info", "IART").value == "G. Beckers"
    assert chunks.find("'cue'", "cuepoints").value == "1 item"
    assert chunks.find("'cue'", "cuepoints", "0", "position").value == "4410"
    assert chunks.find("'iXML'", "TAPE").value == "001"
    assert chunks.find("'junk'", "content").value == (
        "8 bytes: 68 65 6c 6c 6f 00 01 02  |hello...|"
    )
    assert chunks.find("'data'", "content").value == "audio frames"
    assert chunks.find("'data'", "size").value == "187.5 kB (192,000 bytes)"


def test_describe_without_chunks(rich_wav):
    with AudioFile(rich_wav) as af:
        info = describe(af, chunks=False)
    with pytest.raises(KeyError, match="RIFF chunks"):
        info.find("File", "RIFF chunks")


def test_unreadable_chunk_is_reported_not_raised(make_wav):
    path = make_wav("bad.wav", ramp(10), extra=chunk(b"iXML", b"<unclosed>"))
    with pytest.warns(UserWarning, match="unreadable 'iXML'"), AudioFile(path) as af:
        ixml = describe(af).find("File", "RIFF chunks", "'iXML'")
    assert ixml.find("unreadable").value.startswith("MalformedChunkError")


def test_describe_overrides(make_wav):
    wav = make_wav("rec.wav", ramp(48000))
    sidecar = write_sidecar(wav, samplerate=47998.7, channels=["mic"])
    assert describe_path(wav).label == wav.name
    info = describe_path(sidecar)
    assert info.find("Sidecar").value.endswith("rec.sound.yaml")
    assert info.find("Recording", "sample rate").value == (
        "47,998.7 Hz (file header says 48,000 Hz)"
    )
    assert info.find("Recording", "start").value == "unknown"
    assert info.find("Channels", "0").value == "mic"


def test_describe_segmented_recording_with_gaps(make_wav):
    files = [
        AudioFile(make_wav(f"{i}.wav", ramp(1000), 1000), dtype="native")
        for i in range(2)
    ]
    info = describe(SegmentedSound(files, [0, 3000]))
    assert (info.label, info.value) == ("SegmentedSound", "")
    recording = info.find("Recording")
    assert recording.value == "2 segments with gaps"
    assert recording.find("recorded").value == (
        "0:00:02.000 in 2 stretches; 0:00:02.000 of gaps"
    )
    assert recording.find("recorded", "1").value == (
        "frames 3,000 – 4,000 (0:00:01.000)"
    )
    segment = info.find("Parts", "segment 1")
    assert segment.value == "1.wav, at frame 3,000"
    assert segment.find("encoding").value == "WAVE/PCM_16"
    assert segment.find("RIFF chunks", "'fmt'", "nchannels").value == "1"


def test_describe_channel_split_sidecar(make_wav):
    left, right = make_wav("L.wav", ramp(100)), make_wav("R.wav", ramp(100, 2))
    info = describe_path(write_sidecar([[left, right]]))
    assert info.label == "L-R.sound.yaml"
    assert info.find("Recording").value == "2 files, one per channel group"
    assert info.find("Parts", "file 0").value == "L.wav, channel 0"
    assert info.find("Parts", "file 1").value == "R.wav, channels 1–2"


def test_sidecar_start_is_attributed_to_the_sidecar(make_wav, tmp_path):
    for i, time in enumerate(["04:00:00", "04:00:07"]):
        make_wav(f"r{i}.wav", ramp(1000), 1000, extra=bext_chunk("2025-05-03", time))
    info = describe_path(write_sidecar([tmp_path / "r0.wav", tmp_path / "r1.wav"]))
    starts = [
        info.find("Parts", f"segment {i}", "start").value.split(" (from ")[1]
        for i in range(2)
    ]
    assert starts == ["bext)", "sidecar)"]  # r1 is placed after r0, not at 04:00:07


def test_warnings_are_collected(tmp_path):
    path = tmp_path / "cut.wav"
    path.write_bytes(wav_bytes(ramp(100))[:-50])
    info = describe_path(path)
    assert info.find("Warnings").value == "1"
    assert "extends past the end" in info.find("Warnings", "1").value
    assert info.find("Recording", "frames").value == "75"


def test_format_info():
    info = Info("top", "", (Info("a", "1"), Info("b", "", (Info("c", "2"),))))
    assert format_info(info) == "top\n  a: 1\n  b\n    c: 2"


def test_command_line(rich_wav, capsys):
    assert main(["info", str(rich_wav)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("rec.wav: AudioFile\n  Recording: one audio file\n")
    assert "      'fmt': 16 bytes\n" in out
    assert main(["info", "--no-chunks", str(rich_wav)]) == 0
    assert "RIFF chunks" not in capsys.readouterr().out


def test_command_line_uses_only_requested_description(make_wav, capsys):
    wav = make_wav("rec.wav", ramp(10))
    sidecar = write_sidecar(wav, samplerate=47998.7)
    assert main(["info", str(wav), str(sidecar)]) == 0
    raw, described = capsys.readouterr().out.split("rec.sound.yaml: AudioFile")
    assert "48,000 Hz" in raw and "47,998.7 Hz" not in raw
    assert "47,998.7 Hz" in described


def test_command_line_reports_failures_and_carries_on(rich_wav, tmp_path, capsys):
    missing = tmp_path / "missing.wav"
    assert main(["info", str(missing), str(rich_wav)]) == 1
    captured = capsys.readouterr()
    assert "missing.wav" in captured.err
    assert captured.out.startswith("rec.wav: AudioFile\n")


def test_info_repr_is_the_text_tree():
    info = Info("top", "", (Info("a", "1"),))
    assert repr(info) == str(info) == format_info(info) == "top\n  a: 1"


def test_sound_describe_method(rich_wav):
    with AudioFile(rich_wav) as af:
        info = af.describe()
        assert info == describe(af, chunks=False)
        assert af.describe(chunks=True) == describe(af)
    assert info.find("Recording", "frames").value == "48,000"
    with pytest.raises(KeyError, match="RIFF chunks"):
        info.find("File", "RIFF chunks")
    assert repr(info).startswith("rec.wav: AudioFile\n  Recording: one audio file\n")


def test_sound_describe_method_on_segmented_sound(make_wav):
    files = [
        AudioFile(make_wav(f"{i}.wav", ramp(1000), 1000), dtype="native")
        for i in range(2)
    ]
    info = SegmentedSound(files, [0, 1000]).describe()
    assert info.find("Recording").value == "2 segments"
    with pytest.raises(KeyError, match="RIFF chunks"):
        info.find("Parts", "segment 1", "RIFF chunks")


class _Sections(HTMLParser):
    """Collect each <details> as (summary text, open?), checking tags nest."""

    def __init__(self):
        super().__init__()
        self.stack = []
        self.sections = []
        self.texts = []
        self._summary = None

    def handle_starttag(self, tag, attrs):
        self.stack.append(tag)
        if tag == "details":
            self.sections.append(["", "open" in dict(attrs)])
        elif tag == "summary":
            self._summary = self.sections[-1]

    def handle_endtag(self, tag):
        assert self.stack.pop() == tag
        if tag == "summary":
            self._summary = None

    def handle_data(self, data):
        self.texts.append(data)
        if self._summary is not None:
            self._summary[0] += data


def _sections(info):
    parser = _Sections()
    parser.feed(info._repr_html_())
    parser.close()
    assert parser.stack == []
    return parser


def test_info_html_is_a_tree_of_sections():
    info = Info(
        "top",
        "",
        (
            Info("a", "1"),
            Info("b", "x", (Info("c", "2"),)),
            Info("d", "", (Info("e", "3"),), expanded=True),
        ),
    )
    parser = _sections(info)
    assert parser.sections == [["top", True], ["b: x", False], ["d", True]]
    assert "".join(parser.texts) == "topa: 1b: xc: 2de: 3"


def test_info_html_top_is_open_even_if_not_expanded():
    parser = _sections(Info("top", "", (Info("a", "1"),)))
    assert parser.sections == [["top", True]]


def test_info_html_escapes_labels_and_values():
    info = Info("<b>", "", (Info("note", "<script>alert(1)</script> & co"),))
    page = info._repr_html_()
    assert "<script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; co" in page
    assert "".join(_sections(info).texts) == "<b>note: <script>alert(1)</script> & co"


def test_info_html_opens_only_recording(rich_wav):
    with AudioFile(rich_wav) as af:
        sections = _sections(af.describe(chunks=True)).sections
    assert [title for title, is_open in sections if is_open] == [
        "rec.wav: AudioFile",
        "Recording: one audio file",
    ]
    closed = {title for title, is_open in sections if not is_open}
    assert {"Channels: 2", "Metadata", "File"} <= closed
    assert {"RIFF chunks: RIFF/WAVE, 7 chunks", "'fmt': 16 bytes"} <= closed


def test_info_html_closes_segments(make_wav):
    files = [
        AudioFile(make_wav(f"{i}.wav", ramp(1000), 1000), dtype="native")
        for i in range(3)
    ]
    sections = _sections(SegmentedSound(files, [0, 1000, 2000]).describe()).sections
    assert [title for title, is_open in sections if is_open] == [
        "SegmentedSound",
        "Recording: 3 segments",
    ]
    assert ["Parts", False] in sections
    for i in range(3):
        assert [f"segment {i}: {i}.wav, at frame {i * 1000:,}", False] in sections


def test_describe_names_the_sidecar_it_was_opened_from(make_wav):
    wav = make_wav("rec.wav", ramp(48000))
    sidecar = write_sidecar(wav, channels=["mic"])
    with open_sound(sidecar) as snd:
        info = snd.describe()
    assert (info.label, info.value) == ("rec.sound.yaml", "AudioFile")
    assert info.children[0] == Info("Sidecar", str(sidecar))
    assert info.find("File", "path").value == str(wav)


def test_describe_segmented_recording_from_a_sidecar(make_wav):
    files = [make_wav(f"{i}.wav", ramp(1000), 1000) for i in range(2)]
    sidecar = write_sidecar(files)
    with open_sound(sidecar) as snd:
        info = snd.describe()
    assert (info.label, info.value) == (sidecar.name, "SegmentedSound")
    assert info.find("Sidecar").value == str(sidecar)
    assert describe_path(sidecar, chunks=False) == info


def test_describe_plain_audio_file_has_no_sidecar_section(rich_wav):
    with AudioFile(rich_wav) as af:
        info = af.describe()
    assert (info.label, info.value) == ("rec.wav", "AudioFile")
    with pytest.raises(KeyError, match="Sidecar"):
        info.find("Sidecar")
