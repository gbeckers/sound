# Release notes

## Unreleased

- `SpectrogramBlock` exposes `timeaxis`, `frequencyaxis` and `channelaxis`
  for coefficients and power. An integer channel selector gives 
  `channelaxis=None`.
- Segment now accepts single files
- write_sidecar now accepts a single `Segment` directly
- improve default suggestion for organizing multiple files into a sound (stacked 
  vs segmented)

## 0.3.1

### Export safety

- **Raven export now requires a `.txt` destination and defaults to
  `overwrite=False`.** Pass `overwrite=True` to replace an existing table.
  Export protects source audio, sidecars and any input annotation path.
- Annotation documents remain editable in place. The writer rejects known
  audio and YAML extensions and protects files in a bound document's layout.
- Annotation and Raven writers use unique temporary files and retain a
  hidden lock file beside each destination. WAVE and text exports also
  check for hard links to source files.

### Windows

- Installing `sound` on Windows now also installs `tzdata` so named time
  zones such as `Europe/Amsterdam` work without a system time zone database.

## 0.3.0

This release adds in-memory audio, frame slices and fixed-grid spectrograms.
The sidecar and annotation formats remain at version 1. Python 3.12 or
newer is still required.

### Working with excerpts

- Create an in-memory `ArraySound` from mono or multichannel NumPy samples.
- Borrow an excerpt with `Sound.slice_frames()` and keep an independent
  in-memory copy with `Sound.materialize()`. Both preserve gaps and calibration.
- A `SoundSlice` uses its source's file rate for `file_samplerate()`.
  A materialized copy has no backing file and uses its effective sample rate.

### Spectrograms

- Compute [spectrograms](docs/spectrogram.md) on a fixed time grid, in
  a single read or in blocks. Inspect complex coefficients, one-sided
  power and masks for gaps and partially covered windows.
- Read scattered spectrogram rows in batches with `Spectrogram.read_rows`.
  Request the underlying samples alongside the spectra with `return_samples=True`.

### Fixes

- Keep deferred audio reads and export protection tied to the opening
  directory when a recording is opened by relative path.

## 0.2.0

This release introduces a new API for working with recordings and playback
sequences. It requires Python 3.12 or newer and is incompatible with 0.1.0.
If a project depends on the earlier API, pin `sound==0.1.0` until you have
adapted and tested its code.

### Working with recordings

- Open audio files directly or open a `.sound.yaml` description to apply
  timing, channel information, calibration and metadata. Opening an audio
  file ignores neighboring sidecars.
- Read a window across file boundaries by frame or time of day. Stack
  simultaneous files as channels and distinguish gaps in recordings from
  intentional silence in playback sequences.
- Read samples in their native representation or as floating amplitudes.
  Request calibrated amplitudes explicitly with `calibrated=True`.
- Export a region or an entire sound to WAVE. Use `python -m sound info`
  to inspect a file or sidecar from the command line.

### Playback sequences and annotations

- Schedule repeated sounds at frame offsets and render a playback file
  without first copying the individual stimuli.
- Store labeled points and intervals with persistent IDs, optional channel
  and frequency bounds, and parent relationships. Bind an annotation
  document to a sound to check its frame and channel arrangement.
- Exchange interval annotations with Raven selection tables.

The [sidecar specification](docs/sidecar-format.md) and
[annotation specification](docs/annotation-format.md) both define version 1.
Their version numbers are independent of the Python package version.

## 0.1.0 — 2020-02-21

First release on [PyPI](https://pypi.org/project/sound/0.1.0/).
