"""Describe a recording in detail, as a tree of labelled values.

:func:`describe` turns any :class:`~sound.Sound` into an :class:`Info` tree:
its shape and timing, channels, metadata, and the files it is made of, down to
the individual chunks of RIFF/WAVE files. :func:`format_info` renders the tree
as indented text. The command line (``python -m sound info``) and the
inspector window both show this same tree.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import html
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ._channel_stack import ChannelStackSound
from ._segmented import SegmentedSound
from ._sidecar import open_sound
from ._sound import Sound
from .audiofile._audioreader import AudioFile
from .audiofile._riffwave import RIFFWAVEMetaData
from .audiofile._waveformat import decode_channel_mask, get_waveformat_label

# Chunks larger than this are listed but not read into memory to be parsed.
_MAX_PARSED_CHUNK_BYTES = 16 * 1024 * 1024
_BYTES_PREVIEW = 32


@dataclass(frozen=True, repr=False)
class Info:
    """One labelled value, possibly with more detail underneath it.

    Its ``repr`` and ``str`` are the tree as indented text, as
    :func:`format_info` renders it, so that it reads well at the prompt. In
    Jupyter it shows as a tree whose sections open and close. Sections start
    closed, except the top one and those marked ``expanded``; this changes
    nothing else.
    """

    label: str
    value: str = ""
    children: tuple[Info, ...] = ()
    expanded: bool = False

    def __repr__(self) -> str:
        return format_info(self)

    def __str__(self) -> str:
        return format_info(self)

    def _repr_html_(self) -> str:
        """The tree as HTML, for Jupyter: sections open and close."""
        return f'<div class="sound-info">{_html(self, top=True)}</div>'

    def find(self, *labels: str) -> Info:
        """The descendant reached by following ``labels``; ``KeyError`` if none."""
        node = self
        for label in labels:
            for child in node.children:
                if child.label == label:
                    node = child
                    break
            else:
                raise KeyError(f"no {label!r} under {node.label!r}")
        return node


# ---------------------------------------------------------------------------
# Formatting values
# ---------------------------------------------------------------------------


def format_duration(seconds: float) -> str:
    """``3725.5`` → ``"1:02:05.500"``."""
    whole, milliseconds = divmod(round(seconds * 1000), 1000)
    hours, remainder = divmod(whole, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}.{milliseconds:03d}"


def format_bytes(n: int) -> str:
    """``1536`` → ``"1.5 kB (1,536 bytes)"``."""
    size = float(n)
    for unit in ("bytes", "kB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            break
        size /= 1024
    if unit == "bytes":
        return f"{n:,} bytes"
    return f"{size:.1f} {unit} ({n:,} bytes)"


def format_rate(rate: float) -> str:
    """``48000.0`` → ``"48,000 Hz"``."""
    return f"{rate:,.10g} Hz"


def _bytes_preview(data: bytes) -> str:
    if not any(data):
        return f"{len(data):,} bytes, all zero"
    head = data[:_BYTES_PREVIEW]
    text = "".join(chr(b) if 32 <= b < 127 else "." for b in head)
    more = " …" if len(data) > _BYTES_PREVIEW else ""
    return f"{len(data):,} bytes: {head.hex(' ')}{more}  |{text}|"


def _info(label: str, value: Any) -> Info:
    """Turn any value into an :class:`Info`, nesting mappings and sequences."""
    if isinstance(value, Info):
        return dataclasses.replace(value, label=label)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = dataclasses.asdict(value)
    if isinstance(value, Mapping):
        return Info(label, "", tuple(_info(str(k), v) for k, v in value.items()))
    if isinstance(value, (bytes, bytearray, memoryview)):
        return Info(label, _bytes_preview(bytes(value)))
    if isinstance(value, Sequence) and not isinstance(value, str):
        if all(isinstance(v, (str, int, float)) or v is None for v in value):
            return Info(label, ", ".join(str(v) for v in value))
        return Info(
            label,
            f"{len(value)} item{'' if len(value) == 1 else 's'}",
            tuple(_info(str(i), v) for i, v in enumerate(value)),
        )
    if isinstance(value, dt.datetime):
        return Info(label, value.isoformat(sep=" "))
    if isinstance(value, str) and ("\n" in value or "\r" in value):
        lines = [line for line in value.splitlines() if line.strip()]
        return Info(
            label,
            f"{len(lines)} lines",
            tuple(Info(str(i + 1), line) for i, line in enumerate(lines)),
        )
    return Info(label, "(empty)" if value is None or value == "" else str(value))


# ---------------------------------------------------------------------------
# RIFF/WAVE chunks
# ---------------------------------------------------------------------------


def _describe_chunk(riff: RIFFWAVEMetaData, chunkid: str, index: int) -> Info:
    position = riff.chunkindex[chunkid][index]
    children = [
        Info("offset", f"{position.chunkoffset:,}"),
        Info("size", format_bytes(position.bodysize)),
    ]
    summary = format_bytes(position.bodysize).split(" (")[0]
    if chunkid == "data":
        children.append(Info("content", "audio frames"))
    elif position.chunksize > _MAX_PARSED_CHUNK_BYTES:
        children.append(Info("content", "too large to show"))
    else:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                chunk = riff.get_metadatachunk(chunkid, index)
                fields = chunk.to_dict()
        except Exception as e:
            children.append(Info("unreadable", f"{type(e).__name__}: {e}"))
        else:
            if not fields:
                fields = {"content": chunk.body}
            if "formattag" in fields:
                tag = fields["formattag"]
                name = get_waveformat_label(tag, default="unknown")
                fields["formattag"] = f"{tag:#06x} ({name})"
            if "channelmask" in fields:
                mask = fields["channelmask"]
                layout, speakers = decode_channel_mask(mask)
                named = layout or ", ".join(speakers) or "unspecified"
                fields["channelmask"] = f"{mask:#010x} ({named})"
            children.extend(_info(k, v) for k, v in fields.items())
    return Info(f"'{chunkid}'", summary, tuple(children))


def _describe_riff(riff: RIFFWAVEMetaData) -> Info:
    order: dict[str, int] = {}
    chunks = []
    for chunkid, _offset, _size in riff.chunkpositions:
        index = order.get(chunkid, 0)
        order[chunkid] = index + 1
        chunks.append(_describe_chunk(riff, chunkid, index))
    return Info(
        "RIFF chunks", f"{riff.rifftype}/WAVE, {len(chunks)} chunks", tuple(chunks)
    )


# ---------------------------------------------------------------------------
# Sounds
# ---------------------------------------------------------------------------


def _describe_shape(sound: Sound) -> list[Info]:
    rate = format_rate(sound.samplerate)
    if isinstance(sound, AudioFile):
        if sound.samplerate != sound.nominal_samplerate:
            rate += f" (file header says {format_rate(sound.nominal_samplerate)})"
        elif sound.sources.get("samplerate") == "override":
            rate += " (override)"
    items = [
        Info(
            "duration", f"{format_duration(sound.duration)} ({sound.duration:,.6f} s)"
        ),
        Info("frames", f"{sound.nframes:,}"),
        Info("channels", str(sound.nchannels)),
        Info("sample rate", rate),
        Info("sample type", f"{sound.dtype} (as read)"),
    ]
    start, end = sound.start_datetime, sound.end_datetime
    if start is None or end is None:
        items.append(Info("start", "unknown"))
    else:
        source = ""
        if isinstance(sound, AudioFile) and "start_datetime" in sound.sources:
            source = f" (from {sound.sources['start_datetime']})"
        items.append(Info("start", start.isoformat(sep=" ") + source))
        items.append(Info("end", end.isoformat(sep=" ")))
    coverage = sound.coverage
    recorded = sum(e.stop - e.start for e in coverage)
    if recorded != sound.nframes:
        extents = tuple(
            Info(
                str(i),
                f"frames {e.start:,} – {e.stop:,} "
                f"({format_duration((e.stop - e.start) / sound.samplerate)})",
            )
            for i, e in enumerate(coverage)
        )
        items.append(
            Info(
                "recorded",
                f"{format_duration(recorded / sound.samplerate)} in "
                f"{len(coverage)} stretches; "
                f"{format_duration((sound.nframes - recorded) / sound.samplerate)} "
                "of gaps",
                extents,
            )
        )
    return items


def _describe_file(audio: AudioFile, *, chunks: bool) -> list[Info]:
    path = audio.path
    items = [Info("path", str(path))]
    if path.exists():
        items.append(Info("file size", format_bytes(path.stat().st_size)))
    items.append(Info("encoding", audio.encoding))
    embedded = audio.embedded_metadata
    fields = {
        f.name: getattr(embedded, f.name)
        for f in dataclasses.fields(embedded)
        if f.name != "sources" and getattr(embedded, f.name) is not None
    }
    if fields:
        nodes = []
        for name, value in fields.items():
            node = _info(name, value)
            if name in embedded.sources and node.value:
                # say which chunk or tag each value was taken from
                node = dataclasses.replace(
                    node, value=f"{node.value}  [{embedded.sources[name]}]"
                )
            nodes.append(node)
        items.append(Info("embedded metadata", "", tuple(nodes)))
    if chunks and audio.riff is not None:
        items.append(_describe_riff(audio.riff))
    return items


def _describe_parts(sound: Sound, *, chunks: bool) -> list[Info]:
    """What ``sound`` is made of: files, stacked channels or segments."""
    if isinstance(sound, AudioFile):
        return _describe_file(sound, chunks=chunks)
    if isinstance(sound, SegmentedSound):
        parts = []
        for i, (offset, child) in enumerate(
            zip(sound.offsets, sound.children, strict=True)
        ):
            parts.append(
                Info(
                    f"segment {i}",
                    f"{_part_name(child)}, at frame {offset:,}",
                    (*_describe_shape(child), *_describe_parts(child, chunks=chunks)),
                )
            )
        return parts
    if isinstance(sound, ChannelStackSound):
        parts = []
        first = 0
        for i, child in enumerate(sound.children):
            last = first + child.nchannels - 1
            span = f"channel {first}" if first == last else f"channels {first}–{last}"
            parts.append(
                Info(
                    f"file {i}",
                    f"{_part_name(child)}, {span}",
                    (*_describe_shape(child), *_describe_parts(child, chunks=chunks)),
                )
            )
            first = last + 1
        return parts
    return []


def _part_name(sound: Sound) -> str:
    if isinstance(sound, AudioFile):
        return sound.path.name
    if isinstance(sound, ChannelStackSound):
        return " + ".join(_part_name(c) for c in sound.children)
    return type(sound).__name__


def _kind(sound: Sound) -> str:
    if isinstance(sound, AudioFile):
        return "one audio file"
    if isinstance(sound, ChannelStackSound):
        return f"{len(sound.children)} files, one per channel group"
    if isinstance(sound, SegmentedSound):
        if sound.kind == "sequence":
            return f"sequence of {len(sound.children)} segments"
        gaps = sum(e.stop - e.start for e in sound.coverage) != sound.nframes
        return f"{len(sound.children)} segments" + (" with gaps" if gaps else "")
    return type(sound).__name__


def describe(sound: Sound, *, chunks: bool = True) -> Info:
    """Describe ``sound`` as a tree of labelled values.

    The top line names the file the recording's description comes from (its
    :attr:`~sound.Sound.source_path`) and the kind of object; when that file
    is a sidecar, a ``Sidecar`` section gives its full path. A recording that
    no file describes is named by its kind of object alone.

    Parameters
    ----------
    sound :
        Any Sound.
    chunks :
        Include the chunk-by-chunk contents of RIFF/WAVE files.
    """
    kind = type(sound).__name__
    source = sound.source_path
    sections = []
    if source is not None and source.suffix.lower() in (".yaml", ".yml"):
        sections.append(Info("Sidecar", str(source)))
    sections += [
        Info("Recording", _kind(sound), tuple(_describe_shape(sound)), expanded=True),
        Info(
            "Channels",
            str(sound.nchannels),
            tuple(
                Info(
                    str(i),
                    c.name
                    + (
                        f"  (× {c.scale:g} = {c.unit or 'calibrated value'})"
                        if c.scale is not None
                        else (f"  ({c.unit})" if c.unit else "")
                    ),
                )
                for i, c in enumerate(sound.channels)
            ),
        ),
    ]
    if sound.metadata:
        sections.append(_info("Metadata", sound.metadata))
    parts = _describe_parts(sound, chunks=chunks)
    if parts:
        label = "File" if isinstance(sound, AudioFile) else "Parts"
        sections.append(Info(label, "", tuple(parts)))
    if source is None:
        return Info(kind, "", tuple(sections))
    return Info(source.name, kind, tuple(sections))


def describe_path(path: str | Path, *, chunks: bool = True) -> Info:
    """Open the audio file or sidecar at ``path`` and describe it.

    Follows :func:`~sound.open_sound`. Pass a sidecar path explicitly to
    include its overrides.
    Anything the library warns about while opening, such as a truncated file,
    is reported in a ``Warnings`` section.
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with open_sound(path) as sound:
            info = describe(sound, chunks=chunks)
    sections = list(info.children)
    if caught:
        sections.append(
            Info(
                "Warnings",
                str(len(caught)),
                tuple(Info(str(i + 1), str(w.message)) for i, w in enumerate(caught)),
            )
        )
    return dataclasses.replace(info, children=tuple(sections))


def format_info(info: Info, *, indent: str = "  ") -> str:
    """Render an :class:`Info` tree as indented text."""
    lines: list[str] = []

    def walk(node: Info, depth: int) -> None:
        text = f"{indent * depth}{node.label}"
        if node.value:
            text += f": {node.value}"
        lines.append(text)
        for child in node.children:
            walk(child, depth + 1)

    walk(info, 0)
    return "\n".join(lines)


def _html(node: Info, *, top: bool = False) -> str:
    """One node as HTML; every label and value is escaped, as they come from
    inside files. The top node is always open: closed, it would show only a
    title."""
    text = f"<b>{html.escape(node.label)}</b>"
    if node.value:
        text += f": {html.escape(node.value)}"
    if not node.children:
        return f"<div>{text}</div>"
    children = "".join(_html(child) for child in node.children)
    state = " open" if top or node.expanded else ""
    return (
        f"<details{state}><summary>{text}</summary>"
        f'<div style="padding-left: 1.5em">{children}</div></details>'
    )
