"""Turning the forms in which people give times and durations into Python's.

Times are accepted as :class:`datetime.datetime` (which includes
``pandas.Timestamp``, a subclass), as ISO 8601 text, and as
:class:`numpy.datetime64`. All become a plain :class:`datetime.datetime`, at
microsecond resolution: finer parts are rounded to the nearest microsecond,
halves upward (later). One frame lasts about 21 µs at 48 kHz and 2.6 µs at
384 kHz, and times are rounded to whole frames after this, so the rounding does
not move a result by more than a frame.

Whether a time says its zone is kept as it is: a value without an offset stays
naive, and the caller decides which zone it is in. ``numpy.datetime64`` never
has a zone. Note that pandas gives the times of a column with a zone as naive
``datetime64`` values in UTC when it is turned into NumPy (``.values``,
``.to_numpy()``), whereas its ``Timestamp`` objects keep their zone.

A date without a time of day is refused in every form: it does not say when
in the day a recording starts.
"""

from __future__ import annotations

import datetime as dt
import math
import numbers
from typing import Any

import numpy as np

DateTimeLike = dt.datetime | str | np.datetime64
"""A time as ``sound`` accepts it: a ``datetime`` (``pandas.Timestamp``
included), ISO 8601 text such as ``"2026-12-10T19:49:00+01:00"``, or a
``numpy.datetime64``."""

_ONE_SECOND = dt.timedelta(seconds=1)
_EPOCH = dt.datetime(1970, 1, 1)

# numpy units that are finer than a microsecond, as parts of a microsecond.
_SUBMICROSECOND = {"ns": 10**3, "ps": 10**6, "fs": 10**9, "as": 10**12}
# numpy units that say no time of day (dates), or have no fixed length.
_DATE_UNITS = ("Y", "M", "W", "D")

_FORMS = (
    "a datetime (or pandas.Timestamp), ISO 8601 text such as "
    "'2026-12-10T19:49:00+01:00', or a numpy.datetime64"
)


def as_datetime(value: object, where: str = "time") -> dt.datetime:
    """``value`` as a plain :class:`datetime.datetime`.

    A value with an offset or zone keeps it; one without stays naive.

    Parameters
    ----------
    value :
        The time.
    where :
        Name of the parameter or field, for error messages.

    Raises
    ------
    TypeError
        ``value`` is none of the accepted forms.
    ValueError
        ``value`` is text that is not ISO 8601, a date without a time of day,
        ``NaT``, or outside the years 1 to 9999.
    """
    if isinstance(value, dt.datetime):
        return _from_datetime(value)
    if isinstance(value, str):
        return _from_text(value, where)
    if isinstance(value, np.datetime64):
        return _from_datetime64(value, where)
    if isinstance(value, dt.date):
        raise ValueError(
            f"`{where}` needs a time of day, not only a date; got {value!r}"
        )
    raise TypeError(f"`{where}` must be {_FORMS}; got {type(value).__name__}")


def _from_datetime(value: dt.datetime) -> dt.datetime:
    if type(value) is dt.datetime:
        return value
    # A subclass such as pandas.Timestamp, which may hold nanoseconds.
    plain = dt.datetime(
        value.year,
        value.month,
        value.day,
        value.hour,
        value.minute,
        value.second,
        value.microsecond,
        tzinfo=value.tzinfo,
        fold=value.fold,
    )
    nanosecond = getattr(value, "nanosecond", 0)
    if isinstance(nanosecond, int) and nanosecond >= 500:
        plain += dt.timedelta(microseconds=1)
    return plain


def _from_text(value: str, where: str) -> dt.datetime:
    try:
        dt.date.fromisoformat(value)
    except ValueError:
        pass
    else:
        raise ValueError(
            f"`{where}` needs a time of day, not only a date; got {value!r}. "
            f"Write it as e.g. '{value}T00:00:00' if midnight is meant"
        )
    try:
        return dt.datetime.fromisoformat(value)
    except ValueError:
        raise ValueError(
            f"`{where}` must be an ISO 8601 date and time such as "
            f"'2026-12-10T19:49:00+01:00'; got {value!r}"
        ) from None


def _from_datetime64(value: np.datetime64, where: str) -> dt.datetime:
    if np.isnat(value):
        raise ValueError(f"`{where}` is NaT (not a time)")
    unit, count = np.datetime_data(value.dtype)
    if unit == "generic":
        raise ValueError(f"`{where}` has no unit: {value!r}")
    if unit in _DATE_UNITS:
        raise ValueError(
            f"`{where}` needs a time of day, but {value!r} is a date (unit {unit!r})"
        )
    if unit in _SUBMICROSECOND:
        per_microsecond = _SUBMICROSECOND[unit]
        ticks = int(value.astype(np.int64)) * count
        microseconds = (ticks + per_microsecond // 2) // per_microsecond
        try:
            return _EPOCH + dt.timedelta(microseconds=microseconds)
        except OverflowError:
            raise ValueError(f"`{where}` is outside the years 1 to 9999") from None
    # Microseconds or coarser: the conversion is exact.
    converted = value.astype("datetime64[us]").astype(object)
    if not isinstance(converted, dt.datetime):
        raise ValueError(f"`{where}` is outside the years 1 to 9999: {value!r}")
    return converted


def as_seconds(value: Any, where: str = "duration") -> float:
    """A duration in seconds, from a number, ``timedelta`` or ``timedelta64``.

    ``pandas.Timedelta`` is a ``timedelta`` and is accepted as one.

    Raises
    ------
    TypeError
        ``value`` is none of the accepted forms.
    ValueError
        ``value`` is not finite, ``NaT``, or a ``timedelta64`` in months or
        years, which have no fixed length.
    """
    if isinstance(value, dt.timedelta):
        return value / _ONE_SECOND
    if isinstance(value, np.timedelta64):
        if np.isnat(value):
            raise ValueError(f"`{where}` is NaT (not a duration)")
        unit, _ = np.datetime_data(value.dtype)
        if unit in ("Y", "M", "generic"):
            raise ValueError(
                f"`{where}` must have a unit of fixed length (weeks or "
                f"shorter); got {value!r}"
            )
        return float(value / np.timedelta64(1, "s"))
    if isinstance(value, bool):
        raise TypeError(f"`{where}` must be seconds (a number); got {value!r}")
    if isinstance(value, numbers.Real):
        seconds = float(value)
        if not math.isfinite(seconds):
            raise ValueError(f"`{where}` must be finite; got {value!r}")
        return seconds
    raise TypeError(
        f"`{where}` must be seconds (a number), a timedelta or a "
        f"numpy.timedelta64; got {type(value).__name__}"
    )


# ---------------------------------------------------------------------------
# Elapsed time
# ---------------------------------------------------------------------------
#
# Python subtracts, adds and compares two aware datetimes that share a tzinfo
# by their wall clocks, ignoring a change of UTC offset between them (a change
# of the clocks for daylight saving time). Elapsed time is therefore always
# computed in UTC here, and a zone only decides how a moment is written.


def in_utc(moment: dt.datetime) -> dt.datetime:
    """``moment`` (tz-aware) in UTC, e.g. as a key for sorting or comparing."""
    return moment.astimezone(dt.UTC)


def seconds_between(earlier: dt.datetime, later: dt.datetime) -> float:
    """Seconds elapsed from ``earlier`` to ``later``, both tz-aware."""
    return (in_utc(later) - in_utc(earlier)) / _ONE_SECOND


def add_seconds(moment: dt.datetime, seconds: float) -> dt.datetime:
    """The moment ``seconds`` after ``moment`` (tz-aware), in its zone.

    Rounded to the microsecond, as :class:`datetime.timedelta` is. In the hour
    that a zone has twice, the result has ``fold`` set to say which.
    """
    return (in_utc(moment) + dt.timedelta(seconds=seconds)).astimezone(moment.tzinfo)
