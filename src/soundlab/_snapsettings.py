"""The settings with which edges are found in a sound; see :mod:`soundlab._edges`.

Annotations hold them too: each says with which settings its edges were
found, and an annotations file says with which the annotator is finding them
in that recording. The ``sound`` library keeps them there by name, as
:meth:`SnapSettings.as_dict` gives them, without knowing what they mean;
:meth:`SnapSettings.from_dict` makes them settings again.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

# Settings that are a whole number of frames; the others are seconds or dB.
_FRAMES: Final = ("window", "hop")
# Settings that may be None: then they are not used.
_OPTIONAL: Final = ("decay_db", "dip_db")


@dataclass(frozen=True)
class SnapSettings:
    """How :func:`~soundlab.snap` and :func:`~soundlab.split` find edges.

    Parameters
    ----------
    threshold_db :
        How far above the floor a sound is, in dB.
    min_gap :
        Sounds less than this many seconds apart are one.
    min_duration :
        Sounds shorter than this many seconds are none.
    smooth :
        Seconds over which the level is smoothed.
    window :
        Length of the spectrogram window, in frames.
    hop :
        Frames from one column of the spectrogram to the next.
    margin :
        The part of the box at each end, as a fraction of it, whose level is
        the floor.
    decay_db :
        Stop a sound where it has fallen this many dB below its peak;
        ``None``: only at the threshold.
    dip_db :
        Split a sound where its level dips this many dB below the lower of
        the peaks on either side, even if it does not fall below the
        threshold there, as between the elements of a fast trill whose gaps
        are filled with echo; ``None``: only where it falls below the
        threshold.
    """

    threshold_db: float = 12.0
    min_gap: float = 0.005
    min_duration: float = 0.003
    smooth: float = 0.001
    window: int = 128
    hop: int = 16
    margin: float = 0.1
    decay_db: float | None = None
    dip_db: float | None = None

    def __post_init__(self) -> None:
        for f in dataclasses.fields(self):
            value = getattr(self, f.name)
            if value is None and f.name in _OPTIONAL:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"`{f.name}` must be a number; got {value!r}")
            if f.name in _FRAMES and value != int(value):
                raise ValueError(f"`{f.name}` must be whole frames; got {value!r}")
            # Stored as the kind it is, so that equal settings are equal.
            kind = int if f.name in _FRAMES else float
            object.__setattr__(self, f.name, kind(value))
        if not self.threshold_db > 0:
            raise ValueError(f"`threshold_db` must be > 0; got {self.threshold_db}")
        for name in ("min_gap", "min_duration", "smooth"):
            if not getattr(self, name) >= 0:
                raise ValueError(f"`{name}` must be >= 0; got {getattr(self, name)}")
        if not (self.window >= 4 and 1 <= self.hop <= self.window):
            raise ValueError(
                f"needs a window of 4 frames or more and 1 <= hop <= window; "
                f"got {self.window} and {self.hop}"
            )
        if not 0 < self.margin < 0.5:
            raise ValueError(f"`margin` must be between 0 and 0.5; got {self.margin}")
        for name in _OPTIONAL:
            value = getattr(self, name)
            if value is not None and not value > 0:
                raise ValueError(f"`{name}` must be > 0; got {value}")

    def as_dict(self) -> dict[str, float | int | None]:
        """All settings by name, as an annotations file keeps them.

        Defaults are included, so that what was done is still known when the
        defaults change. :meth:`from_dict` reads it back.
        """
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, values: Mapping[str, Any]) -> SnapSettings:
        """Settings from a mapping, as :meth:`as_dict` gives it.

        A setting that is not in it has its default; a name that is not a
        setting is an error, since then the settings would not be those with
        which the edges were found.
        """
        if not isinstance(values, Mapping):
            raise ValueError(f"settings are a mapping of names; got {values!r}")
        names = {f.name for f in dataclasses.fields(cls)}
        unknown = sorted(set(values) - names)
        if unknown:
            raise ValueError(f"not settings of a snap: {', '.join(unknown)}")
        return cls(**values)

    def as_text(self) -> str:
        """All settings as ``key=value`` words, for a table of annotations.

        :meth:`from_text` reads it back.
        """
        return " ".join(
            f"{name}={'none' if value is None else repr(value)}"
            for name, value in self.as_dict().items()
        )

    @classmethod
    def from_text(cls, text: str) -> SnapSettings:
        """Settings from ``key=value`` words, as :meth:`as_text` writes them."""
        names = {f.name for f in dataclasses.fields(cls)}
        given: dict[str, float | None] = {}
        for word in text.split():
            name, is_, value = word.partition("=")
            if not is_ or name not in names:
                raise ValueError(f"not a setting of a snap: {word!r}")
            try:
                given[name] = None if value == "none" else float(value)
            except ValueError:
                raise ValueError(f"not a number: {word!r}") from None
        return cls(**given)  # type: ignore[arg-type]
