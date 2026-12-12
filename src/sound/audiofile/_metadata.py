"""Read-only harvested metadata for an audio file.

:class:`AudioMetadata` is a normalized snapshot of whatever metadata the
file itself volunteered — combined from any of the bext, olym, iXML,
LIST-INFO and PEAK chunks of a RIFF/WAVE file, or from libsndfile's tag accessors
for non-WAVE containers. It is intentionally a small surface of common
fields, each tagged with the source chunk it came from in
:attr:`AudioMetadata.sources`.

For full chunk access (anything not normalized here, or raw byte access
to bext / iXML / cue / PEAK), use :attr:`sound.AudioFile.riff` directly.

This module does **not** attempt to be the authoritative metadata store —
that role belongs to the (future) text-based side-car files. The harvester
exists to make the file's own embedded metadata easy to browse without
having to know which chunk carries which field.
"""

from __future__ import annotations

import contextlib
import datetime
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, cast

from sound.audiofile._wavemetadatachunks import (
    BextChunk,
    ListInfoChunk,
    OlymChunk,
    PEAKChunk,
    iXMLChunk,
)

if TYPE_CHECKING:
    from sound.audiofile._riffwave import RIFFWAVEMetaData


@dataclass(frozen=True)
class LoudnessInfo:
    """BWF v2 loudness measurements (EBU R 128). Values in LUFS / LU / dBTP."""

    integrated_lufs: float
    range_lu: float
    max_truepeak_dbtp: float
    max_momentary_lufs: float
    max_shortterm_lufs: float


@dataclass(frozen=True)
class AudioMetadata:
    """Normalized, read-only snapshot of metadata embedded in the audio file.

    Every field is ``None`` unless some source chunk supplied it. When
    multiple chunks could supply the same field, the precedence is documented
    on the field below; the chunk that actually contributed is recorded in
    :attr:`sources` (e.g. ``{"recording_datetime": "bext", "title": "LIST-INFO/INAM"}``).
    """

    # Combined local date + time. Sourced from (in order of preference):
    # bext (origination_date + origination_time), olym (datetimeoriginal),
    # LIST-INFO/ICRD (date only — time is midnight), sndfile.date (date only).
    # Naive datetime (no timezone): bext defines this as local time at the
    # archival entity, and none of the other sources carry a TZ.
    recording_date: datetime.date | None = None
    recording_time: datetime.time | None = None
    recording_datetime: datetime.datetime | None = None

    file_number: int | None = None  # olym.filenumber

    description: str | None = None  # bext.description
    originator: str | None = None  # bext.originator
    originator_reference: str | None = None  # bext.originatorreference
    title: str | None = None  # LIST-INFO/INAM, sndfile.title
    comment: str | None = None  # iXML NOTE, LIST-INFO/ICMT, sndfile.comment
    copyright: str | None = None  # LIST-INFO/ICOP, sndfile.copyright
    software: str | None = None  # LIST-INFO/ISFT, sndfile.software
    artist: str | None = None  # LIST-INFO/IART, sndfile.artist
    device_model: str | None = None  # olym.model

    # bext.timereference — first sample's position relative to midnight,
    # in samples.
    time_reference_samples: int | None = None

    umid: str | None = None  # bext v1+
    coding_history: str | None = None  # bext
    loudness: LoudnessInfo | None = None  # bext v2

    # iXML TRACK_LIST: the name of each track, in the order in which they
    # are interleaved; only if every track has one.
    track_names: tuple[str, ...] | None = None
    # iXML LOCATION, with the keys of a sidecar's ``location``: description,
    # latitude and longitude (decimal degrees), elevation (metres).
    location: Mapping[str, Any] | None = None

    # PEAK chunk: one ``(value, frame)`` per channel.
    peak_per_channel: tuple[tuple[float, int], ...] | None = None

    # For every populated field, which chunk supplied it. Use this when you
    # need to know the provenance of a value, or to decide whether to trust
    # one source over another for a downstream sidecar.
    sources: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # These harvested mappings have scalar values. Copy before wrapping so
        # neither the caller nor a cached metadata reader can mutate them.
        if self.location is not None:
            object.__setattr__(self, "location", MappingProxyType(dict(self.location)))
        object.__setattr__(self, "sources", MappingProxyType(dict(self.sources)))


def _clean(s: str | None) -> str | None:
    """Strip whitespace + nulls; return None for empty strings."""
    if s is None:
        return None
    s = s.strip().rstrip("\x00").strip()
    return s or None


def _parse_bext_datetime(
    date: datetime.date | None, time: datetime.time | None
) -> datetime.datetime | None:
    """Combine bext origination_date + origination_time into a naive datetime.

    Returns ``None`` for missing, malformed, or range-form dates (e.g.
    ``"2023/2025"``, ``"2023--2025"``). Tolerates ``YYYY:MM:DD`` (Sound
    Devices' variant) by mapping colons to hyphens.
    """
    if not date or not time:
        return None
    try:
        return datetime.datetime.combine(date, time)
    except ValueError:
        return None


def _parse_iso_date_only(date_str: str) -> datetime.datetime | None:
    """Parse a date-only string into a naive datetime at midnight."""
    date_str = _clean(date_str) or ""
    if not date_str or "/" in date_str or "--" in date_str:
        return None
    date_str = date_str.replace(":", "-")
    try:
        return datetime.datetime.fromisoformat(f"{date_str}T00:00:00")
    except ValueError:
        return None


def _harvest_bext(
    rwf: RIFFWAVEMetaData, data: dict[str, Any], sources: dict[str, str]
) -> None:
    from ._wavemetadatachunks import BextChunkV1, BextChunkV2

    bext = cast(BextChunk, rwf.get_metadatachunk("bext"))

    if bext.originationdate is not None:
        data["recording_date"] = bext.originationdate
        sources["recording_date"] = "bext"
    if bext.originationtime is not None:
        data["recording_time"] = bext.originationtime
        sources["recording_time"] = "bext"
    dt = _parse_bext_datetime(bext.originationdate, bext.originationtime)
    if dt is not None:
        data["recording_datetime"] = dt
        sources["recording_datetime"] = "bext"
    if desc := _clean(bext.description):
        data["description"] = desc
        sources["description"] = "bext"
    if orig := _clean(bext.originator):
        data["originator"] = orig
        sources["originator"] = "bext"
    if ref := _clean(bext.originatorreference):
        data["originator_reference"] = ref
        sources["originator_reference"] = "bext"
    if bext.timereference:
        data["time_reference_samples"] = bext.timereference
        sources["time_reference_samples"] = "bext"
    if bext.codinghistory:
        data["coding_history"] = bext.codinghistory
        sources["coding_history"] = "bext"
    if isinstance(bext, BextChunkV1) and bext.umid and set(bext.umid) != {"0"}:
        data["umid"] = bext.umid
        sources["umid"] = "bext"
    if isinstance(bext, BextChunkV2):
        loudness = LoudnessInfo(
            integrated_lufs=bext.loudnessvalue / 100.0,
            range_lu=bext.loudnessrange / 100.0,
            max_truepeak_dbtp=bext.maxtruepeaklevel / 100.0,
            max_momentary_lufs=bext.maxmomentaryloudness / 100.0,
            max_shortterm_lufs=bext.maxshorttermloudness / 100.0,
        )
        data["loudness"] = loudness
        sources["loudness"] = "bext"


def _harvest_olym(
    rwf: RIFFWAVEMetaData, data: dict[str, Any], sources: dict[str, str]
) -> None:
    """Harvests recorder model, file number and recording datetime from an
    Olympus olym chunk."""
    olym = cast(OlymChunk, rwf.get_metadatachunk("olym"))
    if olym.model:
        data["device_model"] = olym.model
        sources["device_model"] = "olym"
    if filenumber := olym.filenumber:
        data["file_number"] = filenumber
        sources["file_number"] = "olym"
    # Only fill recording_datetime if bext didn't already.
    if "recording_datetime" not in data and olym.datetimeoriginal:
        data["recording_datetime"] = olym.datetimeoriginal
        sources["recording_datetime"] = "olym"


def _harvest_ixml(
    rwf: RIFFWAVEMetaData, data: dict[str, Any], sources: dict[str, str]
) -> None:
    """Harvests track names, location and note from an iXML chunk."""
    root = cast(iXMLChunk, rwf.get_metadatachunk("iXML")).xmlroot

    def text(element: Any, tag: str) -> str | None:
        return _clean(element.findtext(tag))

    if "comment" not in data and (note := text(root, "NOTE")) is not None:
        data["comment"] = note
        sources["comment"] = "iXML/NOTE"
    tracks = []
    for position, track in enumerate(root.findall("TRACK_LIST/TRACK")):
        try:
            order = int(text(track, "INTERLEAVE_INDEX") or "")
        except ValueError:
            order = position + 1
        tracks.append((order, position, text(track, "NAME")))
    names = tuple(name for _, _, name in sorted(tracks, key=lambda t: t[:2]))
    if names and all(names):
        data["track_names"] = names
        sources["track_names"] = "iXML/TRACK_LIST"
    place = root.find("LOCATION")
    if place is not None:
        location: dict[str, Any] = {}
        if (name := text(place, "LOCATION_NAME")) is not None:
            location["description"] = name
        try:
            latitude, longitude = (
                float(part) for part in (text(place, "LOCATION_GPS") or "").split(",")
            )
        except ValueError:
            pass
        else:
            location["latitude"], location["longitude"] = latitude, longitude
        with contextlib.suppress(ValueError):
            location["elevation"] = float(text(place, "LOCATION_ALTITUDE") or "")
        if location:
            data["location"] = location
            sources["location"] = "iXML/LOCATION"


def _harvest_listinfo(
    rwf: RIFFWAVEMetaData, data: dict[str, Any], sources: dict[str, str]
) -> None:
    info = cast(ListInfoChunk, rwf.get_metadatachunk("LIST-INFO")).info
    # Maps INFO ID → (target field, label for sources).
    mapping = (
        ("INAM", "title"),
        ("ICMT", "comment"),
        ("ICOP", "copyright"),
        ("ISFT", "software"),
        ("IART", "artist"),
    )
    for key, target in mapping:
        if target in data:
            continue  # already populated by a higher-priority source
        if (val := _clean(info.get(key))) is not None:
            data[target] = val
            sources[target] = f"LIST-INFO/{key}"
    if "recording_datetime" not in data and (
        dt := _parse_iso_date_only(info.get("ICRD", ""))
    ):
        data["recording_datetime"] = dt
        sources["recording_datetime"] = "LIST-INFO/ICRD"


def _harvest_peak(
    rwf: RIFFWAVEMetaData, data: dict[str, Any], sources: dict[str, str]
) -> None:
    peak = cast(PEAKChunk, rwf.get_metadatachunk("PEAK"))
    positions = tuple(peak.positionpeak)
    if positions:
        data["peak_per_channel"] = positions
        sources["peak_per_channel"] = "PEAK"


# libsndfile tag → target field.
_SNDFILE_STRING_FIELDS = ("title", "comment", "copyright", "software", "artist")


def _harvest_sndfile_tags(
    tags: Mapping[str, str], data: dict[str, Any], sources: dict[str, str]
) -> None:
    """Pull title/comment/copyright/software/artist/date from libsndfile tags."""
    for name in _SNDFILE_STRING_FIELDS:
        if name in data:
            continue
        val = _clean(tags.get(name))
        if val is not None:
            data[name] = val
            sources[name] = f"sndfile/{name}"
    if "recording_datetime" not in data and (
        dt := _parse_iso_date_only(tags.get("date", ""))
    ):
        data["recording_datetime"] = dt
        sources["recording_datetime"] = "sndfile/date"


def harvest_metadata(
    riff: RIFFWAVEMetaData | None = None,
    sndfile_tags: Mapping[str, str] | None = None,
) -> AudioMetadata:
    """Build an :class:`AudioMetadata` snapshot of what a file says about itself.

    Reads any of bext, olym, iXML, LIST-INFO, and PEAK on the RIFF/WAVE side
    (in that precedence order for fields they share), then fills what is
    still missing from libsndfile's tags. A chunk that fails to parse is
    skipped with a warning — a malformed metadata chunk never blocks reading
    the audio.
    """
    data: dict[str, Any] = {}
    sources: dict[str, str] = {}
    if riff is not None:
        names = riff.metadatachunks
        for chunkid, harvester in (
            ("bext", _harvest_bext),
            ("olym", _harvest_olym),
            ("iXML", _harvest_ixml),
            ("LIST-INFO", _harvest_listinfo),
            ("PEAK", _harvest_peak),
        ):
            if chunkid not in names:
                continue
            try:
                harvester(riff, data, sources)
            except Exception as e:
                warnings.warn(
                    f"skipping unreadable '{chunkid}' chunk: {e}", stacklevel=2
                )
    if sndfile_tags:
        _harvest_sndfile_tags(sndfile_tags, data, sources)
    return AudioMetadata(**data, sources=sources)
