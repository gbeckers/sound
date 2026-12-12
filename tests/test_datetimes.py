"""Times and durations given in other forms than datetime and seconds."""

from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from conftest import ramp
from test_sound_base import ArraySound

from sound import Annotation, AudioFile, SegmentedSound, annotation_table
from sound._datetimes import as_datetime, as_seconds

CET = timezone(timedelta(hours=1))
AMSTERDAM = ZoneInfo("Europe/Amsterdam")


class FakeTimestamp(datetime):
    """Stands in for pandas.Timestamp: a datetime with nanoseconds."""

    def __new__(cls, *args, nanosecond=0, **kwargs):
        self = super().__new__(cls, *args, **kwargs)
        self.nanosecond = nanosecond
        return self


# --- as_datetime ------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        datetime(2026, 12, 10, 19, 49, 0, 250000, tzinfo=CET),
        "2026-12-10T19:49:00.250+01:00",
        "2026-12-10 19:49:00.250+01:00",
        "2026-12-10T18:49:00.25Z",
        FakeTimestamp(2026, 12, 10, 19, 49, 0, 250000, tzinfo=CET),
    ],
)
def test_forms_with_a_zone_give_the_same_moment(value):
    result = as_datetime(value)
    assert type(result) is datetime
    assert result == datetime(2026, 12, 10, 18, 49, 0, 250000, tzinfo=UTC)


ON_THE_MINUTE = datetime(2026, 12, 10, 19, 49)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-12-10T19:49:00", ON_THE_MINUTE),
        ("2026-12-10T19:49", ON_THE_MINUTE),
        ("20261210T194900", ON_THE_MINUTE),
        (np.datetime64("2026-12-10T19:49:00"), ON_THE_MINUTE),
        (np.datetime64("2026-12-10T19:49", "m"), ON_THE_MINUTE),
        (np.datetime64("2026-12-10T19:49:00.000", "ms"), ON_THE_MINUTE),
        (np.datetime64("2026-12-10T19:49:00.000000000", "ns"), ON_THE_MINUTE),
        (np.datetime64("2026-12-10T19", "h"), datetime(2026, 12, 10, 19)),
    ],
)
def test_forms_without_a_zone_stay_naive(value, expected):
    result = as_datetime(value)
    assert type(result) is datetime and result.tzinfo is None
    assert result == expected


def test_datetime_is_returned_as_it_is():
    when = datetime(2026, 10, 25, 2, 30, fold=1, tzinfo=AMSTERDAM)
    assert as_datetime(when) is when


def test_a_subclass_keeps_zone_and_fold():
    when = FakeTimestamp(2026, 10, 25, 2, 30, fold=1, tzinfo=AMSTERDAM)
    result = as_datetime(when)
    assert result.tzinfo is AMSTERDAM and result.fold == 1


@pytest.mark.parametrize(
    ("nanosecond", "microsecond"), [(0, 7), (499, 7), (500, 8), (999, 8)]
)
def test_nanoseconds_of_a_timestamp_round_to_the_nearest_microsecond(
    nanosecond, microsecond
):
    when = FakeTimestamp(2026, 12, 10, 19, 49, 0, 7, nanosecond=nanosecond)
    assert as_datetime(when) == datetime(2026, 12, 10, 19, 49, 0, microsecond)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-10T19:49:00.000000499", datetime(2026, 12, 10, 19, 49)),
        ("2026-12-10T19:49:00.000000500", datetime(2026, 12, 10, 19, 49, 0, 1)),
        ("2026-12-10T19:49:00.999999500", datetime(2026, 12, 10, 19, 49, 1)),
        ("1969-12-31T23:59:59.999999500", datetime(1970, 1, 1)),
        ("1969-12-31T23:59:59.999999499", datetime(1969, 12, 31, 23, 59, 59, 999999)),
    ],
)
def test_datetime64_finer_than_microseconds_rounds_to_the_nearest(text, expected):
    assert as_datetime(np.datetime64(text, "ns")) == expected


def test_datetime64_in_picoseconds():
    # Picoseconds reach only about 106 days either side of 1970.
    value = np.datetime64("1970-01-02T00:00:00", "ps") + np.timedelta64(1_500_000, "ps")
    assert as_datetime(value) == datetime(1970, 1, 2, 0, 0, 0, 2)


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-10",
        "20261210",
        date(2026, 12, 10),
        np.datetime64("2026-12-10"),
        np.datetime64("2026-12", "M"),
    ],
)
def test_a_date_alone_is_refused(value):
    with pytest.raises(ValueError, match="time of day"):
        as_datetime(value, "start")


@pytest.mark.parametrize("value", ["10 Dec 2026 19:49", "10/12/2026 19:49", "", "now"])
def test_text_that_is_not_iso_8601_is_refused(value):
    with pytest.raises(ValueError, match="ISO 8601"):
        as_datetime(value, "when")


@pytest.mark.parametrize(
    ("value", "match"),
    [
        (np.datetime64("NaT"), "NaT"),
        (np.datetime64("NaT", "ns"), "NaT"),
        (np.datetime64("10000-01-01T00:00", "s"), "1 to 9999"),
    ],
)
def test_datetime64_that_is_no_usable_time_is_refused(value, match):
    with pytest.raises(ValueError, match=match):
        as_datetime(value)


@pytest.mark.parametrize("value", [1765396140.0, 1765396140, None, [2026, 12, 10]])
def test_other_types_are_refused(value):
    with pytest.raises(TypeError, match="ISO 8601"):
        as_datetime(value, "when")


def test_a_real_pandas_timestamp():
    pd = pytest.importorskip("pandas")
    when = pd.Timestamp("2026-12-10T19:49:00.000001500", tz="Europe/Amsterdam")
    result = as_datetime(when)
    assert type(result) is datetime
    assert result == datetime(2026, 12, 10, 19, 49, 0, 2, tzinfo=AMSTERDAM)


# --- as_seconds -------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        1.5,
        np.float32(1.5),
        timedelta(seconds=1.5),
        np.timedelta64(1500, "ms"),
        np.timedelta64(1_500_000_000, "ns"),
    ],
)
def test_durations(value):
    assert as_seconds(value) == 1.5


def test_integer_durations():
    assert as_seconds(2) == 2.0 and as_seconds(np.int64(2)) == 2.0
    assert as_seconds(np.timedelta64(1, "W")) == 7 * 86400


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        np.timedelta64("NaT"),
        np.timedelta64(1, "M"),
        np.timedelta64(1, "Y"),
        np.timedelta64(5),
    ],
)
def test_durations_without_a_fixed_finite_length_are_refused(value):
    with pytest.raises(ValueError):
        as_seconds(value)


@pytest.mark.parametrize("value", ["1.5", True, None])
def test_durations_of_other_types_are_refused(value):
    with pytest.raises(TypeError):
        as_seconds(value)


def test_a_real_pandas_timedelta():
    pd = pytest.importorskip("pandas")
    assert as_seconds(pd.Timedelta(milliseconds=1500)) == 1.5


# --- reading by the clock ---------------------------------------------------


def clock(start, seconds=4 * 3600):
    """A Sound at 1 Hz whose frame i holds i, so frames are seconds."""
    return ArraySound(
        np.arange(seconds, dtype="int32").reshape(-1, 1), 1.0, start_datetime=start
    )


@pytest.mark.parametrize(
    "when",
    [
        datetime(2026, 12, 10, 19, 49, 7, tzinfo=CET),
        "2026-12-10T19:49:07+01:00",
        "2026-12-10T18:49:07Z",
        "2026-12-10T19:49:07",
        datetime(2026, 12, 10, 19, 49, 7),
        np.datetime64("2026-12-10T19:49:07"),
        np.datetime64("2026-12-10T19:49:07.000000000", "ns"),
        FakeTimestamp(2026, 12, 10, 19, 49, 7),
    ],
)
def test_read_at_takes_every_form(when):
    snd = clock(datetime(2026, 12, 10, 19, 49, tzinfo=CET))
    assert snd.frame_at(when) == 7
    assert snd.read_at(when, np.timedelta64(3, "s"))[:, 0].tolist() == [7, 8, 9]


def test_a_time_without_a_zone_is_on_the_clock_of_the_recording():
    snd = clock(datetime(2026, 12, 10, 19, 49, tzinfo=AMSTERDAM))
    assert snd.frame_at("2026-12-10T19:49:10") == 10
    assert snd.frame_at("2026-12-10T18:49:10+00:00") == 10  # 19:49:10 here
    utc = clock(datetime(2026, 12, 10, 18, 49, tzinfo=UTC))
    assert utc.frame_at("2026-12-10T18:49:10") == 10


def test_the_hour_that_occurs_twice_is_the_first_unless_fold_says_otherwise():
    # Amsterdam, 2025-10-26: 03:00 CEST becomes 02:00 CET, so 02:00-03:00
    # comes twice. The recording starts at 01:30 CEST (23:30 UTC).
    snd = clock(datetime(2025, 10, 26, 1, 30, tzinfo=AMSTERDAM))
    assert snd.start_datetime.utcoffset() == timedelta(hours=2)
    assert snd.frame_at("2025-10-26T02:30") == 3600  # 02:30 CEST
    assert snd.frame_at(datetime(2025, 10, 26, 2, 30, fold=1)) == 7200  # CET
    assert snd.frame_at("2025-10-26T02:30+01:00") == 7200
    assert snd.frame_at("2025-10-26T03:30") == 10800


def test_the_skipped_hour_takes_the_offset_from_before_the_change():
    # Amsterdam, 2025-03-30: 02:00 CET becomes 03:00 CEST; 02:30 never was
    # on the clock. The recording starts at 01:00 CET (00:00 UTC).
    snd = clock(datetime(2025, 3, 30, 1, 0, tzinfo=AMSTERDAM))
    assert snd.frame_at("2025-03-30T01:30") == 1800
    assert snd.frame_at("2025-03-30T02:30") == 5400  # read as 02:30 CET
    assert snd.frame_at("2025-03-30T03:30") == 5400  # 03:30 CEST, the same moment


def test_a_fixed_offset_stays_fixed_across_a_change_of_the_clocks():
    snd = clock(datetime(2025, 10, 26, 1, 30, tzinfo=timezone(timedelta(hours=2))))
    assert snd.frame_at("2025-10-26T03:30") == 7200  # still read as +02:00


def test_start_datetime_of_a_sound_takes_the_forms_with_a_zone():
    for start in (
        "2026-12-10T19:49:00+01:00",
        FakeTimestamp(2026, 12, 10, 19, 49, tzinfo=CET),
    ):
        snd = clock(start, 10)
        assert snd.start_datetime == datetime(2026, 12, 10, 19, 49, tzinfo=CET)
        assert type(snd.start_datetime) is datetime
    for naive in ("2026-12-10T19:49:00", np.datetime64("2026-12-10T19:49:00")):
        with pytest.raises(ValueError, match="tz-aware"):
            clock(naive, 10)


def test_datetime_at_counts_elapsed_time_across_the_clocks_going_back():
    snd = clock(datetime(2025, 10, 26, 1, 30, tzinfo=AMSTERDAM))  # 23:30 UTC
    for frame, utc in [(3600, (0, 30)), (7200, (1, 30)), (10800, (2, 30))]:
        when = snd.datetime_at(frame)
        assert when.tzinfo is AMSTERDAM
        assert when.astimezone(UTC) == datetime(2025, 10, 26, *utc, tzinfo=UTC)
    # 02:30 is on the clock twice: first in CEST, then in CET.
    assert snd.datetime_at(3600).replace(tzinfo=None) == datetime(2025, 10, 26, 2, 30)
    assert snd.datetime_at(3600).utcoffset() == timedelta(hours=2)
    assert snd.datetime_at(7200).replace(tzinfo=None) == datetime(2025, 10, 26, 2, 30)
    assert snd.datetime_at(7200).utcoffset() == timedelta(hours=1)
    assert snd.datetime_at(7200).fold == 1
    assert snd.end_datetime.astimezone(UTC) == datetime(2025, 10, 26, 3, 30, tzinfo=UTC)
    assert all(snd.frame_at(snd.datetime_at(n)) == n for n in range(0, 14400, 300))


def test_datetime_at_counts_elapsed_time_across_the_clocks_going_forward():
    snd = clock(datetime(2025, 3, 30, 1, 0, tzinfo=AMSTERDAM))  # 00:00 UTC
    after = snd.datetime_at(3600)
    assert after.replace(tzinfo=None) == datetime(2025, 3, 30, 3, 0)  # CEST
    assert after.astimezone(UTC) == datetime(2025, 3, 30, 1, 0, tzinfo=UTC)
    assert all(snd.frame_at(snd.datetime_at(n)) == n for n in range(0, 14400, 300))


def test_from_datetimes_orders_by_the_moment_not_by_the_clock():
    # 02:30 CEST (00:30 UTC) comes before 02:15 CET (01:15 UTC).
    first = clock(datetime(2025, 10, 26, 2, 30, tzinfo=AMSTERDAM), 60)
    second = clock(datetime(2025, 10, 26, 2, 15, fold=1, tzinfo=AMSTERDAM), 60)
    snd = SegmentedSound.from_datetimes([second, first], fill=0)
    assert snd.children == (first, second)
    assert snd.offsets == (0, 2700)


def test_annotation_table_counts_elapsed_time_across_a_change():
    snd = clock(datetime(2025, 10, 26, 1, 30, tzinfo=AMSTERDAM))  # 23:30 UTC
    (row,) = annotation_table([Annotation(10800, 10810)], snd)
    assert row["start_datetime"].astimezone(UTC) == datetime(
        2025, 10, 26, 2, 30, tzinfo=UTC
    )
    assert row["start_datetime"].replace(tzinfo=None) == datetime(2025, 10, 26, 3, 30)
    assert row["stop_datetime"].astimezone(UTC) == datetime(
        2025, 10, 26, 2, 30, 10, tzinfo=UTC
    )


def test_a_piece_written_after_a_change_has_the_local_time_in_its_bext(
    make_wav, tmp_path
):
    source = make_wav("rec.wav", ramp(4 * 3600 * 10), 10)
    start = datetime(2025, 10, 26, 1, 30, tzinfo=AMSTERDAM)  # 23:30 UTC
    with AudioFile(source, start_datetime=start) as snd:
        out = snd.write(tmp_path / "late.wav", 3 * 3600 * 10)  # 3 h in
    with AudioFile(out.audio_path, timezone="Europe/Amsterdam") as piece:
        assert piece.sources["start_datetime"].startswith("bext")
        assert piece.start_datetime.replace(tzinfo=None) == datetime(
            2025, 10, 26, 3, 30
        )
        assert piece.start_datetime.astimezone(UTC) == datetime(
            2025, 10, 26, 2, 30, tzinfo=UTC
        )
