"""Edges: where a sound in a rough box starts and stops."""

import dataclasses

import numpy as np
import pytest

from sound import Annotation, annotation_table, open_sound
from soundlab import (
    SnapSettings,
    band_level,
    floor_of,
    snap,
    snapped,
    split,
    split_into,
)

RATE = 48000
# A sound is found to start up to about half a window early and to stop as
# much late, give or take the smoothing and a column.
SLACK = SnapSettings().window // 2 + round(SnapSettings().smooth * RATE) + 16
RAMP = 0.001  # seconds of fade in and out, as a bird's sound has, not a click


def burst(signal, start_s, stop_s, hz, amplitude=0.3):
    """Add a tone from ``start_s`` to ``stop_s`` to ``signal`` (in place)."""
    a, b = round(start_s * RATE), round(stop_s * RATE)
    t = np.arange(b - a) / RATE
    fade = np.minimum(1, np.minimum(t, t[::-1]) / RAMP)
    signal[a:b] += amplitude * np.sin(2 * np.pi * hz * t) * np.sin(fade * np.pi / 2)
    return a, b


def noise(seconds, level=0.001, seed=1):
    return level * np.random.default_rng(seed).standard_normal(round(seconds * RATE))


def band(low_hz, high_hz):
    return low_hz / RATE, high_hz / RATE


@pytest.fixture
def wav(make_wav):
    def _wav(samples):
        samples = np.atleast_2d(np.asarray(samples, dtype=np.float32).T).T
        return make_wav("rec.wav", samples, RATE, bits=32, floating=True)

    return _wav


def test_a_tone_is_found_where_it_is(wav):
    signal = noise(1.0)
    a, b = burst(signal, 0.40, 0.55, 4000)
    with open_sound(wav(signal)) as sound:
        rough = Annotation(round(0.3 * RATE), round(0.7 * RATE), *band(3000, 5000))
        edges = snap(sound, rough)
    assert edges is not None
    assert abs(edges.start - a) < SLACK and abs(edges.stop - b) < SLACK
    # Never well inside the tone (the fades are quiet).
    ramp = round(RAMP * RATE)
    assert edges.start <= a + ramp and edges.stop >= b - ramp
    assert not (edges.open_start or edges.open_stop)


def test_a_sound_outside_the_band_is_not_seen(wav):
    signal = noise(1.0)
    burst(signal, 0.35, 0.45, 9000)  # another bird, higher
    a, b = burst(signal, 0.50, 0.60, 3000)
    with open_sound(wav(signal)) as sound:
        rough = Annotation(round(0.3 * RATE), round(0.7 * RATE), *band(2000, 4000))
        edges = snap(sound, rough)
        everything = snap(sound, Annotation(rough.start, rough.stop))
    assert abs(edges.start - a) < SLACK and abs(edges.stop - b) < SLACK
    assert everything.start < round(0.36 * RATE)  # all frequencies: both


def test_the_channel_of_the_box_is_the_one_looked_at(wav):
    left, right = noise(1.0, seed=1), noise(1.0, seed=2)
    a, b = burst(right, 0.4, 0.5, 4000)
    burst(left, 0.6, 0.65, 4000)
    with open_sound(wav(np.column_stack([left, right]))) as sound:
        box = Annotation(round(0.3 * RATE), round(0.8 * RATE), *band(3000, 5000))
        with pytest.raises(ValueError, match="which channel"):
            snap(sound, box)
        on_right = snap(sound, Annotation(box.start, box.stop, box.low, box.high, 1))
    assert abs(on_right.start - a) < SLACK and abs(on_right.stop - b) < SLACK


def test_nothing_in_the_box(wav):
    with open_sound(wav(noise(1.0))) as sound:
        box = Annotation(1000, 40000, *band(3000, 5000))
        assert snap(sound, box) is None
        assert split(sound, box) == []
        assert snapped(sound, box) is None


def test_a_box_too_tight_is_said_to_be(wav):
    signal = noise(1.0)
    burst(signal, 0.40, 0.55, 4000)
    with open_sound(wav(signal)) as sound:
        tight = Annotation(round(0.45 * RATE), round(0.70 * RATE), *band(3000, 5000))
        edges = snap(sound, tight, floor_db=floor_of(sound, _quiet(tight)))
    assert edges.open_start and not edges.open_stop
    assert edges.start == tight.start


def _quiet(box):
    """A stretch of the first 0.2 s, where these signals have only noise."""
    return Annotation(0, round(0.2 * RATE), box.low, box.high, box.channel)


def test_a_trill_is_split_into_its_elements(wav):
    signal = noise(1.0)
    elements = [
        burst(signal, 0.3 + i * 0.02, 0.3 + i * 0.02 + 0.010, 5000) for i in range(12)
    ]
    with open_sound(wav(signal)) as sound:
        box = Annotation(
            round(0.25 * RATE), round(0.6 * RATE), *band(4000, 6000), label="A"
        )
        found = split(sound, box)
        parts = split_into(sound, box)
        whole = snap(sound, box)
    assert len(found) == 12
    for (a, b), edges in zip(elements, found, strict=True):
        assert abs(edges.start - a) < SLACK and abs(edges.stop - b) < SLACK
    assert (whole.start, whole.stop) == (found[0].start, found[-1].stop)
    assert all(p.label == "A" and p.edges == "split" and p.id == "" for p in parts)
    assert parts[0].snap == SnapSettings().as_dict()
    # With a gap that the elements do not reach, they are one.
    with open_sound(wav(signal)) as sound:
        assert len(split(sound, box, SnapSettings(min_gap=0.02))) == 1


def echoed_trill(signal, n=10, period=0.012, length=0.008, echo_db=-3, tau=0.004):
    """A fast trill whose gaps are filled with the echo of each element."""
    elements = []
    for i in range(n):
        a, b = burst(signal, 0.3 + i * period, 0.3 + i * period + length, 5000)
        t = np.arange(round(0.004 * RATE)) / RATE
        tail = 0.3 * 10 ** (echo_db / 20) * np.exp(-t / tau)
        signal[b : b + len(t)] += tail * np.sin(2 * np.pi * 5000 * (t + length))
        elements.append((a, b))
    return elements


def test_a_trill_filled_with_echo_is_split_at_its_dips(wav):
    signal = noise(1.0)
    elements = echoed_trill(signal)
    box = Annotation(round(0.25 * RATE), round(0.5 * RATE), *band(4000, 6000))
    with open_sound(wav(signal)) as sound:
        # The level never falls below the threshold between the elements.
        assert len(split(sound, box, SnapSettings(min_gap=0))) == 1
        found = split(sound, box, SnapSettings(dip_db=6))
        whole = snap(sound, box, SnapSettings(dip_db=6))
        assert len(split(sound, box, SnapSettings(dip_db=20))) == 1
        parts = split_into(sound, box, SnapSettings(dip_db=6))
    assert len(found) == len(elements)
    # Each starts at its element, give or take what a window smears.
    for (a, _), edges in zip(elements, found, strict=True):
        assert abs(edges.start - a) < SLACK
    # The parts meet at the bottom of each dip, in the gap before the next.
    for (_, b), (a, _), left, right in zip(
        elements, elements[1:], found, found[1:], strict=False
    ):
        assert left.stop == right.start and b < left.stop <= a
        assert not (left.open_stop or right.open_start)
    # Onsets found at dips are as regular as the trill. The first is found at
    # the threshold, which a window smears a little differently.
    onsets = np.diff([e.start for e in found]) / RATE
    assert np.allclose(onsets[1:], 0.012, atol=0.0001)
    assert abs(onsets[0] - 0.012) < 0.001
    assert (whole.start, whole.stop) == (found[0].start, found[-1].stop)
    assert parts[0].snap["dip_db"] == 6


def test_a_gap_that_min_gap_joins_is_split_at_the_threshold(wav):
    signal = noise(1.0)
    elements = [
        burst(signal, 0.3 + i * 0.02, 0.3 + i * 0.02 + 0.010, 5000) for i in range(12)
    ]
    box = Annotation(round(0.25 * RATE), round(0.6 * RATE), *band(4000, 6000))
    joined = SnapSettings(min_gap=0.05)
    with open_sound(wav(signal)) as sound:
        assert len(split(sound, box, joined)) == 1
        found = split(sound, box, SnapSettings(min_gap=0.05, dip_db=6))
    # Each element as without min_gap, and no bit of the noise between them.
    assert len(found) == len(elements)
    for (a, b), edges in zip(elements, found, strict=True):
        assert abs(edges.start - a) < SLACK and abs(edges.stop - b) < SLACK


def test_a_dip_makes_no_part_shorter_than_the_shortest_sound(wav):
    signal = noise(1.0)
    echoed_trill(signal)
    box = Annotation(round(0.25 * RATE), round(0.5 * RATE), *band(4000, 6000))
    with open_sound(wav(signal)) as sound:
        found = split(sound, box, SnapSettings(dip_db=6, min_duration=0.02))
    assert len(found) > 1
    assert all(e.stop - e.start >= 0.02 * RATE for e in found)


def test_a_sound_that_wavers_is_not_split(wav):
    signal = noise(1.0)
    a, b = burst(signal, 0.40, 0.55, 4000)
    # 3 dB of slow tremolo is not a gap between two sounds.
    t = np.arange(b - a) / RATE
    gain_db = -3 * (1 + np.sin(2 * np.pi * 40 * t)) / 2
    signal[a:b] *= 10 ** (gain_db / 20)
    with open_sound(wav(signal)) as sound:
        box = Annotation(round(0.3 * RATE), round(0.7 * RATE), *band(3000, 5000))
        found = split(sound, box, SnapSettings(dip_db=6))
    assert len(found) == 1
    assert abs(found[0].start - a) < SLACK and abs(found[0].stop - b) < SLACK


def test_a_click_is_not_a_sound(wav):
    signal = noise(1.0)
    burst(signal, 0.40, 0.401, 4000)  # 1 ms
    a, b = burst(signal, 0.50, 0.55, 4000)
    with open_sound(wav(signal)) as sound:
        box = Annotation(round(0.3 * RATE), round(0.7 * RATE), *band(3000, 5000))
        found = split(sound, box, SnapSettings(min_duration=0.008))
    assert len(found) == 1 and abs(found[0].start - a) < SLACK


def test_decay_cuts_off_a_tail_of_echo(wav):
    signal = noise(1.0)
    a, b = burst(signal, 0.40, 0.50, 4000)
    # An echo: the tone going on 30 dB lower and fading for another 80 ms.
    t = np.arange(round(0.08 * RATE)) / RATE
    tail = 0.3 * 10 ** (-30 / 20) * np.exp(-t / 0.03)
    signal[b : b + len(t)] += tail * np.sin(2 * np.pi * 4000 * (t + 0.1))
    with open_sound(wav(signal)) as sound:
        box = Annotation(round(0.3 * RATE), round(0.7 * RATE), *band(3000, 5000))
        long = snap(sound, box)
        cut = snap(sound, box, SnapSettings(decay_db=20))
    assert long.stop > b + round(0.02 * RATE)
    assert abs(cut.stop - b) < SLACK
    assert cut.start == long.start


def test_snapped_keeps_all_but_the_edges(wav):
    signal = noise(1.0)
    burst(signal, 0.40, 0.55, 4000)
    with open_sound(wav(signal)) as sound:
        box = Annotation(
            round(0.3 * RATE),
            round(0.7 * RATE),
            *band(3000, 5000),
            label="B",
            id="x",
            parent="s",
            flags="shifted",
        )
        found = snapped(sound, box, SnapSettings(threshold_db=10))
    assert (found.label, found.id, found.parent, found.flags) == (
        "B",
        "x",
        "s",
        frozenset({"shifted"}),
    )
    assert found.edges == "snap"
    assert found.snap == SnapSettings(threshold_db=10).as_dict()


def test_the_level_of_a_band():
    t = np.arange(RATE) / RATE
    tone = np.sin(2 * np.pi * 6000 * t)
    inside = band_level(tone, *band(5000, 7000))
    outside = band_level(tone, *band(1000, 2000))
    assert len(inside) == (RATE - 256) // 32 + 1  # band_level's own defaults
    assert np.median(inside) == pytest.approx(0, abs=3)  # about full scale
    assert np.median(inside) - np.median(outside) > 60
    assert len(band_level(tone[:100], None, None)) == 0
    with pytest.raises(ValueError, match="one channel"):
        band_level(np.zeros((1000, 2)), None, None)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"threshold_db": 0},
        {"min_gap": -1},
        {"window": 2},
        {"hop": 300},
        {"margin": 0.5},
        {"decay_db": 0},
        {"dip_db": -3},
        {"window": 100.5},
        {"threshold_db": "12"},
    ],
)
def test_settings_that_make_no_sense(kwargs):
    with pytest.raises(ValueError):
        SnapSettings(**kwargs)


def test_settings_by_name_as_an_annotation_keeps_them():
    settings = SnapSettings(threshold_db=9.5, decay_db=20, window=512)
    # All of them, so that the edges can be found again when defaults change.
    assert settings.as_dict()["dip_db"] is None and len(settings.as_dict()) == 9
    assert SnapSettings.from_dict(settings.as_dict()) == settings
    # Settings left out are the defaults.
    assert SnapSettings.from_dict({"hop": 32}) == SnapSettings(hop=32)
    for wrong, said in (
        ({"loud": 3}, "not settings of a snap: loud"),
        ({"window": 100.5}, "`window` must be whole frames"),
    ):
        with pytest.raises(ValueError, match=said):
            SnapSettings.from_dict(wrong)


def test_settings_as_text():
    settings = SnapSettings(threshold_db=9.5, decay_db=20, window=512)
    assert SnapSettings.from_text(settings.as_text()) == settings
    assert "decay_db=none" in SnapSettings().as_text()
    assert SnapSettings.from_text("hop=16") == SnapSettings(hop=16)
    for wrong in ("speed=1", "hop", "hop=x"):
        with pytest.raises(ValueError):
            SnapSettings.from_text(wrong)


def test_the_background_found_against_is_kept_and_finds_the_same_again(wav):
    signal = noise(1.0)
    burst(signal, 0.40, 0.55, 4000)
    with open_sound(wav(signal)) as sound:
        box = Annotation(round(0.3 * RATE), round(0.7 * RATE), *band(3000, 5000))
        edges = snap(sound, box)
        found = snapped(sound, box)
        # From the margins: that level, given again, finds the same.
        assert edges.floor_db is not None and found.floor_from == "margins"
        assert found.floor_db == edges.floor_db
        assert snap(sound, box, floor_db=edges.floor_db) == edges
        # Given: kept as given, with where it came from.
        quiet = floor_of(sound, _quiet(box))
        given = snapped(sound, box, floor_db=quiet, floor_from="n1")
        assert (given.floor_db, given.floor_from) == (quiet, "n1")
        parts = split_into(sound, box, floor_db=quiet, floor_from="n1")
        assert [(p.floor_db, p.floor_from) for p in parts] == [(quiet, "n1")]
        assert split(sound, box)[0].floor_db == edges.floor_db


def test_an_annotation_is_found_again_from_what_it_keeps(wav):
    from sound import Box
    from soundlab import find_again

    signal = noise(1.0)
    burst(signal, 0.40, 0.55, 4000)
    elements = [
        burst(signal, 0.7 + i * 0.02, 0.7 + i * 0.02 + 0.010, 5000) for i in range(4)
    ]
    with open_sound(wav(signal)) as sound:
        box = Annotation(round(0.3 * RATE), round(0.65 * RATE), *band(3000, 5000))
        found = snapped(sound, box, SnapSettings(threshold_db=10))
        assert found.rough == Box(box.start, box.stop, box.low, box.high)
        again = find_again(sound, found)
        assert (again.start, again.stop) == (found.start, found.stop)
        # As a table of annotations has the settings, they are read back too.
        said = annotation_table([found], sound)[0]["snap"]
        assert SnapSettings.from_text(said).as_dict() == found.snap
        # Each part of a split is that part again, not the whole run.
        run = Annotation(round(0.68 * RATE), round(0.79 * RATE), *band(4000, 6000))
        parts = split_into(sound, run)
        assert len(parts) == len(elements)
        for part in parts:
            again = find_again(sound, part)
            assert (again.start, again.stop) == (part.start, part.stop)
        # Without what it needs, it cannot be.
        for wrong in (
            Annotation(0, 10, edges="hand"),
            Annotation(0, 10, edges="snap", snap=SnapSettings().as_dict()),
            # What it keeps as settings are not those of a snap.
            dataclasses.replace(found, snap={"loud": 3}),
            dataclasses.replace(found, snap={"window": 100.5}),
        ):
            with pytest.raises(ValueError):
                find_again(sound, wrong)
