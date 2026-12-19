# Spectrograms — proposed specification

**Phase 4.4c.1, draft for review.** The API on this page is proposed.
It is not available in the released library. The worked examples specify
expected behaviour for a future implementation.

A spectrogram answers a question about a Sound at a set of fixed times.
The same times should give the same spectra whether the caller reads a
whole recording, requests a small interval or iterates over blocks. Moving
a browser window must never move the underlying analysis grid.

This proposal covers the numerical transform in `sound`. Applications
choose how to sample or pool spectra, cache results, display levels, detect
events and measure features. Existing analyses keep their own definitions.

## Proposed Python interface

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
        process(block.centres, block.power, block.valid)
```

`process` stands for the caller's own function. The example assumes at
least 96,000 audio frames. The spectrogram borrows the open Sound. The
caller keeps it open and closes it. Construction resolves the grid without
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
`F = snd.samplerate` in Hz, including any rate correction. The proposed
immutable `SpectrogramGrid` records `samplerate`, `window_frames` (L),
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

### Result of a read

Each `SpectrogramBlock` carries its resolved grid and the following arrays.
Let W be the number of grid positions, B = floor(M / 2) + 1 and C the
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

An integer channel selector drops the last axis. A list retains it,
preserving order and duplicates. `None` selects all channels. The masks
are common to all channels because Sound coverage is common to them.
A block owns its results and remains usable after closing the Sound.
It records the selected channel indices, whether calibration was applied
and the corresponding units. Uncalibrated amplitudes are dimensionless.

## The time grid

Number audio frames from zero. For each nonnegative integer m, define

```{math}
s_m = mH - \lfloor L/2 \rfloor, \qquad
c_m = s_m + L/2.
```

The window occupies integer positions from `s_m` through `s_m + L - 1`.
Keep the centres in the requested interval. For even L the first centre
is 0. For odd L it is 0.5, the actual centre of the periodic Hann taper.
Use integer starts and doubled centres for interval comparisons, avoiding
rounding errors at block boundaries. Expose centres and frequencies in
float64. The time in seconds is the centre divided by F.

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

Sound Explorer currently places windows relative to the visible interval.
The proposed grid makes their positions independent of the screen.
Notelab currently starts its first complete Hann window at frame 0, so
its first centre is L / 2. Its interior centres coincide with the proposed
grid only when H divides floor(L / 2). For example, with L = 10 and
H = 3, Notelab's centres begin at 5, 8, 11 while these begin at 0, 3,
6, 9. Compare integer frame coordinates before comparing spectra.

Notelab also expresses some annotation times in seconds on the file
header's clock. An adapter must convert those positions with the file
rate before requesting audio frames. The effective rate still determines
the physical window duration and frequency bins.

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
propose converting via the declared `SampleFormat`, subtracting the code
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

## Decisions for review

The following details are recommendations for the first implementation.

1. **Grid origin and short extents.** Keep the regular grid above. Let a
   browser request a supplementary spectrum for an extent missed by the
   grid through a future explicit operation. Keep supplementary results
   separate from regular spectra and out of ordinary means.
2. **Numerical precision.** Start with float64 arithmetic after reading,
   complex128 coefficients and float64 power. Source rounding and the
   existing calibrated read precision still apply. Benchmark memory and
   latency before offering a single-precision option.
3. **Input policy.** Convert native PCM explicitly as described above.
   Reject nonfinite samples in defined audio with an error identifying
   the affected window and channel. Reserve invalid rows for gaps.
4. **Mean removal at boundaries.** Use only available samples for the
   optional mean. Include defined silence. This choice keeps an offset
   from leaking into the artificial zeros.
5. **Result representation.** Retain unscaled complex coefficients and
   derive power on demand. Callers needing only a long-term overview
   can consume and discard one block at a time.

## Verification plan

Before adapting either browser, test the following independently of its
rendered output.

- Check small odd and even transforms against direct complex summation.
  Use an impulse away from the centre to check phase and a constant,
  an interior cosine and an alternating signal to check endpoint scaling.
- Check zero padding against the same physical window. Original bins
  must agree at the corresponding indices of the longer transform.
- Compare arbitrary splits and several block sizes against a single
  read. Include empty intervals, half-frame centres and corrected rates.
- Compare contiguous segments with a single file. Test gaps shorter and
  longer than a hop, all-gap input, intended silence, and a short extent
  with no centre. Changing samples across a gap must leave the near side
  unchanged.
- Compare native and floating PCM, including unsigned PCM8 and
  right-aligned PCM24. Check signed calibration, channel reordering,
  missing calibration and values above full scale.
- Check bounded reads with an instrumented Sound. Compare with the
  existing browsers only where grids, windows, boundary rules and
  scaling agree. No scientific analysis should change as a side effect
  of adding this API.
