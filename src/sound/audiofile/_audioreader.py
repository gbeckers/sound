""":class:`AudioFile` — one audio file as a :class:`~sound.Sound`."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np

from .._datetimes import DateTimeLike, as_datetime
from .._indices import as_index
from .._samples import SampleFormat, UnsupportedRepresentationError, format_for_dtype
from .._sound import Channel, Sound
from ._audioreaderpcm import (
    NativePCMReader,
    SamplesReader,
    WAVEFmtUnsupportedError,
    _resolve_nativesampleformat,
    validate_dtype,
)
from ._metadata import AudioMetadata, harvest_metadata
from ._riffwave import RIFFWAVEError, RIFFWAVEMetaData


class UnreadableAudioError(ValueError):
    """A file that exists but cannot be read as audio.

    It is not audio at all, it is empty, or it is in a format that neither
    ``sound`` nor libsndfile reads. A file that is missing, or that cannot be
    opened, raises :class:`OSError` instead, and a format that needs
    libsndfile when ``soundfile`` cannot be imported raises
    :class:`ImportError`.
    It is a :class:`ValueError`, which is what was raised before it existed.
    """


# Embedded field → key in :attr:`Sound.metadata`.
_DESCRIPTIVE_FIELDS = (
    ("description", "description"),
    ("artist", "recordist"),
    ("device_model", "recorder"),
    ("comment", "notes"),
    ("copyright", "copyright"),
)


_FIXED_OFFSET = re.compile(r"([+-])(\d{2}):(\d{2})")


def as_tzinfo(timezone: dt.tzinfo | str | None) -> dt.tzinfo:
    """Turn a time zone as text, or ``None`` (UTC), into a ``tzinfo``.

    Text is an IANA name such as ``"Europe/Amsterdam"``, which follows that
    zone's changes of the clocks, or a fixed offset from UTC written
    ``±HH:MM`` as in ISO 8601, east positive: ``"+01:00"`` is one hour ahead
    of UTC all year. Any offset under 24 hours is accepted.
    """
    if timezone is None:
        return dt.UTC
    if isinstance(timezone, dt.tzinfo):
        return timezone
    if isinstance(timezone, str) and (match := _FIXED_OFFSET.fullmatch(timezone)):
        sign, hours, minutes = match.groups()
        if int(hours) < 24 and int(minutes) < 60:
            offset = dt.timedelta(hours=int(hours), minutes=int(minutes))
            return dt.timezone(-offset if sign == "-" else offset)
    else:
        try:
            return ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            pass
    raise ValueError(
        f"unknown timezone {timezone!r}; expected an IANA name like "
        f"'Europe/Amsterdam' or 'UTC', or a fixed offset from UTC like '+01:00'"
    )


def _embedded_start(
    metadata: AudioMetadata, nominal_samplerate: float
) -> tuple[dt.datetime | None, str | None]:
    """Naive start time that the file states for its first frame, and its source.

    Only sources that carry a time of day count (bext, olym). For bext, the
    ``timereference`` field (samples since midnight) gives sub-second
    precision; it is used when it agrees with the origination time to within
    a second, because some recorders put unrelated timecode there.
    """
    start = metadata.recording_datetime
    source = metadata.sources.get("recording_datetime")
    if start is None or source not in ("bext", "olym"):
        return None, None
    timeref = metadata.time_reference_samples
    if source == "bext" and timeref:
        midnight = start.replace(hour=0, minute=0, second=0, microsecond=0)
        seconds = timeref / nominal_samplerate
        if abs(seconds - (start - midnight).total_seconds()) < 1.0:
            return midnight + dt.timedelta(seconds=seconds), "bext/timereference"
    return start, source


class AudioFile(Sound):
    """One audio file, read on demand.

    Uncompressed WAVE (RIFF, RF64, BW64; PCM or IEEE float) is decoded
    natively. Anything else is handed to libsndfile through the ``soundfile``
    package.

    Parameters
    ----------
    path :
        The audio file.
    dtype :
        ``"auto"`` (default) returns full-scale-relative floats: float32
        for PCM8/16/24 and IEEE float32, float64 for PCM32 and IEEE float64.
        Signed PCM codes are divided by ``2**(bits - 1)``; unsigned PCM8
        first subtracts 128. Float samples retain their values, including
        NaN, infinity and values outside [-1, 1]. Explicit ``"float32"``
        permits rounding, underflow and overflow; ``"float64"`` requests
        double precision. ``"native"`` returns decoded values: PCM24 is
        right-aligned in int32, PCM8 retains its signedness, and floats are
        unchanged. Other codecs decode to float64 by default and have no
        native-code representation; no claim is made to recover their
        original pre-encoding samples. Integer dtype requests are not
        supported; use explicit write encoding for quantization.
    samplerate :
        Overrides the rate in the file header, e.g. with a measured value.
    start_datetime :
        Overrides the embedded time of the first frame: a ``datetime``, ISO
        8601 text or ``numpy.datetime64`` (see :data:`~sound.DateTimeLike`).
        A value without an offset or zone is interpreted in ``timezone``.
    timezone :
        Applied to naive timestamps, which is what audio files contain: a
        ``tzinfo``, an IANA name such as ``"Europe/Amsterdam"``, or a fixed
        offset from UTC such as ``"+01:00"`` (east positive). Defaults to
        UTC. Use a fixed offset for a recorder whose clock does not change
        for daylight saving time.
    channels :
        One :class:`~sound.Channel` or name per channel. By default the
        names of the tracks in the file's iXML chunk, if it names as many
        tracks as there are channels, and else ``ch0``, ``ch1``, ….
    metadata :
        Entries that override the descriptive metadata found in the file.
    datachunkindex :
        Integer ``data`` chunk index for native WAVE; negative indices count
        from the end. Nonzero selection is unavailable for fallback formats.

    Attributes
    ----------
    sources :
        Where ``samplerate``, ``start_datetime`` and ``channels`` came from:
        a chunk name such as ``"fmt"``, ``"bext/timereference"`` or
        ``"iXML/TRACK_LIST"``, or ``"override"``. What the file does not say
        is not in it.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        dtype: str = "auto",
        samplerate: float | None = None,
        start_datetime: DateTimeLike | None = None,
        timezone: dt.tzinfo | str | None = None,
        channels: Sequence[Channel | str] | None = None,
        metadata: Mapping[str, Any] | None = None,
        datachunkindex: int = 0,
    ) -> None:
        validate_dtype(dtype)
        datachunkindex = as_index(datachunkindex, "datachunkindex")
        self._path = Path(path)
        # Readers may open the file again after a change of working directory.
        # Keep the caller's spelling for the public path and source_path.
        reader_path = self._path.absolute()
        self._datachunkindex = 0
        self._riff: RIFFWAVEMetaData | None = None
        self._reader: SamplesReader
        tags: dict[str, str] = {}
        if self._path.stat().st_size == 0:  # OSError if it is not there
            raise UnreadableAudioError(
                f"cannot read {self._path} as audio: it is empty"
            )
        try:
            self._riff = riff = RIFFWAVEMetaData(self._path)
            sampledtype, is_int24 = _resolve_nativesampleformat(riff.fmt)
            if "data" not in riff.chunkindex:
                raise RIFFWAVEError(f"{self._path} has no 'data' chunk")
            datachunks = riff.chunkindex["data"]
            if not -len(datachunks) <= datachunkindex < len(datachunks):
                raise ValueError(
                    f"datachunkindex {datachunkindex} outside the {len(datachunks)} data chunks"
                )
            self._datachunkindex = datachunkindex % len(datachunks)
            datachunk = datachunks[datachunkindex]
            self._reader = NativePCMReader(
                reader_path,
                offset=datachunk.bodyoffset,
                size=datachunk.bodysize,
                sampledtype=sampledtype,
                is_int24=is_int24,
                nchannels=riff.fmt.nchannels,
                samplerate=riff.fmt.samplerate,
                dtype=dtype,
            )
            samplerate_source = "fmt"
        except (RIFFWAVEError, WAVEFmtUnsupportedError) as native_error:
            # Not a WAVE file, or a WAVE codec we do not decode ourselves.
            if datachunkindex != 0:
                raise ValueError(
                    "nonzero datachunkindex requires native WAVE decoding"
                ) from native_error
            from ._audioreaderlibsndfile import SoundFileReader

            try:
                sndfile = SoundFileReader(reader_path, dtype=dtype)
            except (ImportError, UnsupportedRepresentationError):
                raise
            except Exception as e:
                raise UnreadableAudioError(
                    f"cannot read {self._path} as audio: {native_error}; "
                    f"libsndfile: {e}"
                ) from e
            self._reader = sndfile
            tags = sndfile.tags
            samplerate_source = "sndfile"

        reader = self._reader
        self._nominal_samplerate = float(reader.samplerate)
        self._embedded = harvest_metadata(self._riff, tags)
        tz = as_tzinfo(timezone)
        sources = {"samplerate": samplerate_source}
        if samplerate is not None:
            sources["samplerate"] = "override"
        start: dt.datetime | None
        if start_datetime is not None:
            start = as_datetime(start_datetime, "start_datetime")
            sources["start_datetime"] = "override"
        else:
            start, source = _embedded_start(self._embedded, self._nominal_samplerate)
            if source is not None:
                sources["start_datetime"] = source
        if start is not None and start.tzinfo is None:
            start = start.replace(tzinfo=tz)
        names = self._embedded.track_names
        if channels is not None:
            sources["channels"] = "override"
        elif (
            names is not None
            and len(names) == reader.nchannels
            and len(set(names)) == len(names)
        ):
            channels = names
            sources["channels"] = "iXML/TRACK_LIST"
        self.sources: Mapping[str, str] = sources

        descriptive: dict[str, Any] = {
            key: value
            for field, key in _DESCRIPTIVE_FIELDS
            if (value := getattr(self._embedded, field)) is not None
        }
        if self._embedded.location is not None:
            descriptive["location"] = dict(self._embedded.location)
        descriptive.update(metadata or {})
        super().__init__(
            samplerate=self._nominal_samplerate if samplerate is None else samplerate,
            nframes=reader.nframes,
            nchannels=reader.nchannels,
            dtype=reader.dtype,
            sample_format=(
                reader.source_format
                if reader.dtype.kind in "iu"
                else format_for_dtype(reader.dtype)
            ),
            start_datetime=start,
            channels=channels,
            metadata=descriptive,
            source_path=self._path,
        )
        # A single-file sidecar can later replace the root source path.
        assert self._absolute_source_path is not None
        self._absolute_audio_path = self._absolute_source_path

    @property
    def path(self) -> Path:
        """The audio file that samples are read from.

        Not always :attr:`~sound.Sound.source_path`: when a sidecar was
        applied, that is the sidecar.
        """
        return self._path

    @property
    def encoding(self) -> str:
        """``"<container>/<codec>"``, e.g. ``"WAVE/PCM_24"`` or ``"FLAC/PCM_16"``."""
        return self._reader.encoding

    @property
    def source_format(self) -> SampleFormat:
        """Decoded source encoding, before output representation conversion."""
        return self._reader.source_format

    @property
    def nominal_samplerate(self) -> float:
        """The sample rate stated in the file header, whatever the override."""
        return self._nominal_samplerate

    @property
    def embedded_metadata(self) -> AudioMetadata:
        """What the file says about itself (bext, olym, LIST-INFO, PEAK, tags)."""
        return self._embedded

    @property
    def riff(self) -> RIFFWAVEMetaData | None:
        """Chunk-level access for WAVE files; ``None`` for other containers."""
        return self._riff

    def _read(self, start: int, stop: int, channels: list[int] | None) -> np.ndarray:
        return self._reader.read(start, stop, channels)

    def close(self) -> None:
        self._reader.close()

    def __repr__(self) -> str:
        return (
            f"<AudioFile {self._path.name!r}: {self.nframes} frames, "
            f"{self.nchannels} ch, {self.samplerate:g} Hz, {self.encoding}>"
        )
