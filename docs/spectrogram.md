# Spectrograms

A spectrogram answers a question about a Sound at a set of fixed times.
The same times should give the same spectra whether the caller reads a
whole recording, requests a small interval or iterates over blocks. Moving
a browser window must never move the underlying analysis grid.

This page defines the numerical transform in `sound`. Applications
choose how to sample or pool spectra, cache results, display levels, detect
events and measure features. Existing analyses keep their own definitions.

## Python interface

```python
from sound import Spectrogram, open_sound

with open_sound("forest.sound.yaml") as snd:
    spec = Spectrogram(snd, window_ms=10, hop_fraction=0.25)
    print(spec.grid)
    part = spec.read_frames(start=48000, count=48000, channels=0)
    times = part.centres / snd.samplerate
    power = part.power

    for block in spec.iter_blocks(blocksize=256, channels=[0]):
        # Each block contains at most 256 spectra, in recording order.
        print(block.centres[0], block.valid.sum())
```

The example assumes at least 96,000 audio frames. The spectrogram
borrows the open Sound.
The caller keeps it open and closes it. Construction resolves the grid without
reading audio or allocating arrays proportional to recording duration.

### Settings and resolved grid

| Constructor keyword | Default | Meaning |
| --- | --- | --- |
| `window_ms` or `window_frames` | 10 ms | Physical length of the window |
| `hop_fraction` or `hop_frames` | 0.25 | Distance between successive window starts |
| `window` | `"hann"` | Periodic Hann, the only taper in the first version |
| `padding` | 1 | Positive integer ratio of transform length to window length |
| `remove_mean` | `False` | Subtract the local arithmetic mean before tapering |

Supply at most one member of each pair. The default applies when both
are omitted. For example, `Spectrogram(snd, window_frames=512, hop_frames=128)`
uses exactly 512 and 128 samples at every rate.

Resolve the settings once using the effective rate
`F = snd.samplerate` in Hz, including any rate correction. The immutable `SpectrogramGrid` records `samplerate`, `window_frames` (L),
`hop_frames` (H), `fft_frames` (M), `window` and `remove_mean`.

- Resolve L as `round(window_ms * F / 1000)` unless supplied in frames.
- Resolve H as `round(hop_fraction * L)` unless supplied in frames.
- Round halfway cases to even. Set M to `padding * L`.
- Require finite positive durations, a fraction in (0, 1], L ≥ 4,
  1 ≤ H ≤ L and padding ≥ 1. Reject invalid resolved lengths without
  silently changing them. Frame counts and padding require integers,
  excluding booleans. Require a boolean for `remove_mean`.

At 48 kHz the defaults give L = 480, H = 120 and M = 480. Spectra are
2.5 ms apart and bins are 100 Hz apart. Padding by a factor of two
gives 50 Hz spacing with the same 10 ms of audio per window. It samples
the spectrum more densely without improving the window's resolving power.

### Reading by centre

```python
spec.read_frames(start=0, count=None, channels=None, *, calibrated=False)
spec.iter_blocks(blocksize, start=0, stop=None, channels=None, *, calibrated=False)
```

The position arguments follow [Sound reads](library.md). They count
**audio frames**. The requested interval is half-open and must be within
the Sound. An omitted end means the end of the Sound. A read returns
every grid centre in the interval, including invalid positions in gaps.
The window can use audio outside the requested interval.

`blocksize` counts **spectra** and must be a positive integer. An empty
interval returns a correctly shaped empty result or yields no blocks.
Iteration validates arguments when it begins. Working memory must be
bounded by the block dimensions, independent of recording duration.
Concatenating consecutive blocks gives the same centres, masks and
coefficients as reading the interval together, within numerical precision.

### Reading scattered rows

Use `read_rows` when you need spectra at widely separated times. It accepts
**zero-based grid row numbers**. For example, with a hop of 120 frames and
an even window, row 12 has its centre at frame 1440.

```python
import numpy as np

with open_sound("forest.sound.yaml") as snd:
    spec = Spectrogram(snd, window_frames=480, hop_frames=120)
    block = spec.read_rows([12, 72, 131, 218], channels=0, return_samples=True)
    for centre, valid, samples in zip(block.centres, block.valid, block.samples):
        if valid:
            print(centre, np.nanmin(samples), np.nanmax(samples))
```

This example assumes at least 26,161 audio frames. The full signature is
`spec.read_rows(rows, channels=None, *, calibrated=False, return_samples=False)`.

Supply a finite, ordered iterable of integers. Empty requests, arbitrary
order and repeated rows are allowed. Every row must be nonnegative and
its centre must be strictly before the end of the Sound. Equivalently,
the row number must be less than the ceiling of `snd.nframes / hop_frames`.
A centre in a gap is a valid request and produces a row with `valid=False`.

With `return_samples=True`, the block also holds the samples that supplied
each spectrum, in the same amplitude units as the transform. These are
float64 values **before** local mean subtraction, tapering or FFT padding.
Position j of row i corresponds to audio frame `block.starts[i] + j`.
Missing positions in a partial window contain NaN. An invalid row contains
only NaNs. The transform itself still uses zero extension at boundaries.
This distinction keeps artificial zeros out of extrema, while preserving
real zeros such as silence between scheduled stimuli.

One call batches the transforms and reads only the requested window
supports. Repeating a row within a call reuses its samples. Different
overlapping rows may read shared frames more than once. Working memory
depends on the batch size and window dimensions, independent of the
distance between rows. Split large requests into batches, for example
64 rows at a time. For a continuous interval, `read_frames` and
`iter_blocks` can read overlapping windows more efficiently.

### Result of a read

Each `SpectrogramBlock` carries its resolved grid and the following arrays.
Let W be the number of requested rows, L the window length in frames,
B = floor(M / 2) + 1 and C the
number of selected channels.

| Attribute | Shape | Meaning |
| --- | --- | --- |
| `starts` | (W,) | Signed integer frame positions of window starts, possibly negative |
| `centres` | (W,) | Window centres in recording frames, including half frames |
| `frequencies` | (B,) | Bin centres in Hz, ascending from zero |
| `valid` | (W,) | Centre belongs to defined audio |
| `partial` | (W,) | Valid window required boundary extension |
| `coefficients` | (W, B, C) | Unscaled complex DFT coefficients |
| `power` | (W, B, C) | Squared one-sided peak amplitudes, computed on demand |
| `samples` | (W, L, C) | Source amplitudes when requested with `read_rows`, otherwise `None` |

For `block.coefficients` and `block.power`, `block.timeaxis` is 0 and
`block.frequencyaxis` is 1. The time axis indexes requested rows.
`block.channelaxis` is 2 when present and `None` for an integer selector.
Check for `None` before using it in a NumPy reduction, since `axis=None`
reduces over all dimensions. Use `channels=[0]` to retain a channel axis.

An integer channel selector drops the last axis. A list retains it,
preserving order and duplicates. `None` selects all channels. The masks
are common to all channels because Sound coverage is common to them.
A block owns its results and remains usable after closing the Sound.
The `channels` and `units` tuples preserve selection order, including for a
single integer selector. With `calibrated=False` amplitudes are dimensionless
and each unit is `None`. See the [API reference](api.md#spectrograms).

## The time grid

Number audio frames from zero. For each nonnegative integer m, define

```{math}
s_m = mH - \lfloor L/2 \rfloor, \qquad
c_m = s_m + L/2.
```

The window occupies integer positions from `s_m` through `s_m + L - 1`.
Keep the centres in the requested interval. For even L the first centre
is 0. For odd L it is 0.5, the actual centre of the periodic Hann taper.
All requested boundaries are integer frames. An integer anchor and the
position half a frame later always belong to the same half-open interval.
The implementation therefore uses integer ceiling division by H for both
parities, avoiding floating-point rounding in row selection. Centres and
frequencies are returned in float64. The time in seconds is the centre divided by F.

| Rate | L | H | First three centres in frames |
| --- | ---: | ---: | --- |
| 48,000 Hz | 480 | 120 | 0, 120, 240 |
| 44,100 Hz | 441 | 110 | 0.5, 110.5, 220.5 |

For example, at 48 kHz the default read of [48000, 96000) returns 400
spectra. The first uses [47760, 48240). Splitting the read at 48001
places exactly one centre in the first part. The next centre is 48120.

An input interval can contain audio and still contain no centre. The
regular grid never inserts an extra window when a caller changes a read
boundary. A short isolated recorded extent can also fall between centres.
Applications promising complete overviews must check for this case.

### Comparing existing applications

[Sound Explorer](https://github.com/gbeckers/soundexplorer/blob/main/soundexplorer/docs/overview.md) draws overviews on a grid
anchored to the start of the sound. A sampled overview can omit windows.
The browser's [selection measurements](https://github.com/gbeckers/soundexplorer/blob/main/soundexplorer/docs/selection.md#details-of-the-selection)
use their own windows relative to the selection and subtract local means.

[Soundlab](https://github.com/gbeckers/soundexplorer/blob/main/soundlab/docs/representations.md) and
[Notelab's measurement spectrogram](https://github.com/gbeckers/notelab/blob/main/docs/measure_definitions.md#the-spectrogram)
place complete windows inside a target. For N target frames, window
length L and hop H, the first window starts at `((N - L) % H) // 2`
frames from the target start when N ≥ L. Times refer to the energy
centres of the windows. For example, with N = 18, L = 10 and H = 3,
a periodic Hann window gives centres at 6, 9 and 12 target frames.

Check both grid and [scaling](#transform-and-units) before comparing
values. `sound` reports squared one-sided peak amplitudes in `power`.
Soundlab and Notelab use one-sided power spectral density in squared
amplitude per Hz for measurements.

Notelab stores note positions in seconds on the file clock. Convert
these to frame indices with the file rate. The effective rate determines
physical durations and bin frequencies.

## Recording boundaries and gaps

Use [Sound coverage](design.md#the-core-model) even when a gap fill has
been configured. For each centre, find the single contiguous extent
containing it. Its start is inclusive and its stop exclusive.

| Centre and support | `valid` | `partial` | Result |
| --- | --- | --- | --- |
| Window fits inside that extent | True | False | Ordinary spectrum |
| Centre covered, window extends beyond the extent | True | True | Extend with zeros, retain full window normalization |
| Centre in a gap | False | False | NaN coefficients and power for every bin |

A partial window uses samples only from the extent containing its centre,
even if the far side of a short gap is within reach. This can attenuate
levels and introduce edge effects. The partial flag lets an analysis
exclude such windows. Transform padding beyond L never sets this flag.

Adjacent audio files without a gap form one extent. Intentional silence
in a playback sequence is defined audio. A window wholly within that
silence is valid and has zero power. A Sound with empty coverage has only
invalid grid positions. Callers must inspect the masks before pooling.

For example, with L = 8, H = 2 and coverage [0, 5) and [6, 12), the
window centred at 4 uses frames 0 through 4 followed by three zeros.
The window centred at 6 uses four leading zeros and frames 6 through 9.
No window mixes the two extents. This one-frame gap contains no centre,
so the masks alone cannot reconstruct coverage.

## Transform and units

The only numerical dependency is NumPy. Use the Sound's ordinary floating
amplitudes without clipping or peak normalization. For native integer PCM,
convert via the declared `SampleFormat`, subtracting the code
for zero and dividing by two raised to the number of meaningful bits minus
one. For example, native PCM24 uses a divisor of 8,388,608 even in an
int32 array. Float values outside [−1, 1] retain their magnitude.

With `calibrated=True`, use the existing calibrated read contract.
Require floating input and a finite nonzero scale and nonblank unit for
every selected channel before reading audio. A negative scale reverses
the sign of the coefficients. The power changes by the square of the
scale. Never combine channels or infer a physical reference level.

For each valid position and channel, let x[n] denote the samples in
window order after any requested calibration. With mean removal enabled,
subtract the arithmetic mean of the available samples in this window
before filling its unavailable positions with zeros. Otherwise use x
unchanged on available positions. Denote the resulting L values by y[n].

```{math}
w[n] = \tfrac12 - \tfrac12 \cos(2\pi n/L),
\qquad 0 \le n < L.
```

Append M − L zeros after tapering. For each integer k from zero through
floor(M / 2), compute

```{math}
X_m[k] = \sum_{n=0}^{L-1} y[n] w[n] e^{-2\pi i kn/M},
\qquad f_k = kF/M.
```

Phase is referenced to the nominal window start, including leading
boundary zeros. There is no phase shift to the centre. This is the
default unscaled forward real FFT convention.

Let S be the sum of all L taper values. Define the one-sided factor
d[k] as 1 at DC and at Nyquist when M is even, and 2 elsewhere.
For odd M the final bin lies below Nyquist and has factor 2.

```{math}
P_m[k] = \left(\frac{d[k]\,|X_m[k]|}{S}\right)^2.
```

This is amplitude-squared scaling. For a full window with M = L, an
interior bin-centred sinusoid of peak amplitude A gives power A² at
its bin when the negative-frequency image does not overlap that bin.
A constant A with mean removal disabled gives A² at DC. Power is in
squared amplitude units, or squared channel units for calibrated reads.

These values are neither a power spectral density nor contributions
that can simply be summed to recover mean square. Tone amplitude,
broadband energy and physical RMS levels require different conventions.
No logarithm, display floor or decibel reference is part of the transform.

## Precision and memory

The transform uses float64 arithmetic after reading, complex128
coefficients and float64 power. Source rounding and the existing
calibrated read precision still apply. A nonfinite sample in a requested
window raises `ValueError` with its audio frame, channel and window start.
A NaN row with `valid=False` represents a gap.

Use `iter_blocks` for long recordings. At 48 kHz with the default grid,
one second of stereo audio produces 400 × 241 × 2 complex coefficients,
about 3.1 MB. A single read of one hour would require over 11 GB for
the coefficients alone. The `power` property computes a new array each
time it is accessed. Store it locally if you use it more than once.
The library keeps no spectrogram cache.
