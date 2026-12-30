## Writing sound

{meth}`~sound.Sound.write` writes a stretch of a recording, or all of it, to a
new WAVE file. The files that are read are never changed.

```python
with open_sound("night.sound.yaml") as snd:
    rate = snd.samplerate

    # Ten seconds, starting an hour in.
    result = snd.write("call.wav", round(3600 * rate), round(3610 * rate))

    # The first channel of a recording of many files, as one file.
    snd.write("night_left.wav", channels=[0])

with open_sound(result.source_path) as excerpt:
    print(excerpt.samplerate, excerpt.channels)
```

**Migration from a single output path.** `write()` now returns a frozen
{class}`~sound.WriteResult`. Use `result.audio_path` wherever a WAVE path
is required. `result.sidecar_path` is the YAML path or `None`.
`result.source_path` selects the sidecar if written, otherwise the WAVE file.
Use it to reopen the recording with all saved overrides. Passing `sidecar=False`
omits any information that only the sidecar could store.

- By default samples are copied exactly in a shared source encoding, or
  written as floating values when no shared encoding can represent them.
  The automatic read dtype preserves PCM32 and float64 source precision too.
- Give `encoding="PCM_16"` (or `PCM_U8`, `PCM_24`, `PCM_32`, `FLOAT`, `DOUBLE`)
  to explicitly convert. PCM conversion rounds to nearest, ties to even, using
  the same power-of-two scale as reading. No dither is added. Out-of-range
  rounded codes raise; `clip=True` explicitly permits saturation. NaN and
  infinity always raise for integer PCM, even with clipping enabled.
- Output beyond the ordinary RIFF size limit is written as RF64 rather than
  BW64.
- The new file says when it starts and carries the names of the channels and
  the description, recordist, notes, copyright and location of the recording.
  What a WAVE file cannot say, such as a time zone, a measured sample rate,
  the scale and unit of a channel, or the microphones, is written to a
  sidecar next to it (`call.sound.yaml`). By default the writer creates a
  sidecar only when needed.
- An existing file is replaced only with `overwrite=True`, and a file that
  the recording itself reads never.
- Gaps at any nesting depth are written using the root Sound's fill, or an
  explicit write fill such as `fill=0` that overrides it. Child fill settings
  are not inherited. Without either, writing across gaps raises. The source
  coverage remains unchanged. Exporting fills creates stored WAVE samples;
  reopening that output reports full coverage and does not retain a gap mask.

See the [Sound sidecar file format](sidecar-format.md) for all fields and
examples. Use {func}`~sound.load_sidecar` and {func}`~sound.write_sidecar` to
read and write descriptions from Python.

All classes and functions are listed in the [reference](api.md).

### Recovering an interrupted save

Audio and its associated sidecar are prepared and validated before replacing
existing outputs. Failures before commit trigger restoration of the previous
files. If restoration fails, the exception identifies retained recovery files.
After commit the new pair is retained, even if cleanup reports an error.

If a process is killed during saving, `open_sound` and sidecar loading refuse
the unfinished transaction rather than applying a potentially mismatched
sidecar. Once the writer has stopped:

```python
from sound import recover_save, open_sound

recover_save("export.wav")  # export.sound.yaml is accepted too
# Inspect the recovered audio if it exists. Open the YAML for its overrides.
with open_sound("export.wav") as snd:
    print(snd.describe())
```

Recovery restores the previous state for an uncommitted save, including removing
outputs that did not previously exist. If the save committed, recovery keeps the
new outputs and completes cleanup. With no pending save, it does nothing.
`SaveInProgressError` indicates an active writer or pending transaction;
`SaveRecoveryError` means recovery could not safely finish. Preserve its listed
files for inspection if recovery fails. Do not recover while another application
is modifying the outputs.

A small hidden `.export.sound.yaml.lock` file remains after saving. It coordinates
writers and does not mean recovery is needed. It must remain in place while any
writer or recovery might be running. Reading recordings never creates lock files.
Only files listed in the transaction are changed during recovery; unexpected file
identities cause it to stop.

Single sidecar saves also use complete temporary output before replacing an
existing file. The original is intact if
serialization or writing fails before replacement. A post-replacement filesystem
sync error can still occur after the new complete file is visible.

The pair is recoverable rather than simultaneously atomic for every reader.
Coordinate other applications and already-open readers with writing; direct
`AudioFile` access bypasses the sidecar guard. Power-loss durability depends on
the filesystem and platform. Old and new data coexist temporarily during an
overwrite, so leave space for the new recording.
