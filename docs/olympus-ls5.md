# Olympus LS-5 recording metadata

These notes describe stereo PCM WAVE files made by an Olympus LS-5.
They combine [ExifTool's Olympus WAV table](https://exiftool.org/TagNames/Olympus.html#WAV)
with observations from 17 short test recordings (file numbers 366–382),
102 files from 11 long field recordings in Costa Rica and two files
from a controlled split recording (383–384). ExifTool also lists the LS-10 and LS-11
in its [Olympus decoder](https://github.com/exiftool/exiftool/blob/master/lib/Image/ExifTool/Olympus.pm#L4138-L4209).
The additional observations here have only been checked on the LS-5.

## Reading the recorder metadata

For a WAVE file containing an `olym` chunk, inspect the recorder's values
alongside the audio properties read from the standard WAVE header.

```python
from sound.audiofile import AudioFile

with AudioFile("LS_50379.WAV") as audio:
    olympus = audio.riff.get_metadatachunk("olym")
    print(olympus.model, olympus.filenumber)
    print(olympus.datetimeoriginal, olympus.datetimeend)
    print(olympus.recordingtime, olympus.duration)
    print(olympus.index_marks_ms)
    print(olympus.format_code, olympus.ls5_format)
    print(audio.nominal_samplerate, audio.source_format.bits)
```

## Layout of the `olym` chunk

Offsets are decimal, zero-based and relative to the **payload**, immediately
after the four-byte chunk ID and four-byte size. Locate the chunk by its
ID. Its absolute position can vary between WAVE files. All 121 payloads
examined here were 972 bytes long. Ranges include both endpoints.
Integers in this table are unsigned and little-endian.

| Offset | Encoding | Meaning or observed bytes |
| --- | --- | --- |
| 0–3 | Bytes | `02 64 73 73` (byte 2 followed by ASCII `dss`). |
| 4–11 | Bytes | `01 00 01 00 02 00 00 00`. Purpose unknown. |
| 12–27 | ASCII | Model, here `LS_5` padded with spaces. |
| 28–31 | 32-bit | File number, e.g. 379 in `LS_50379.WAV`. |
| 32–37 | Bytes | `FE FF FF FF FF FF`. Purpose unknown. |
| 38–49 | ASCII | Recorder start, `YYMMDDhhmmss`. |
| 50–61 | ASCII | Recorder end, same encoding. |
| 62–67 | ASCII | File recording time, `hhmmss`. |
| 68–137 | Bytes | `FF 07` followed by 68 bytes of `FF`. |
| 138–511 | Bytes | All zero. |
| 512–515 | 32-bit | File duration in milliseconds. |
| 516–675 | 16 × 10 bytes | Index table. Each group ends with a 32-bit position. |
| 676 | Byte | Observed LS-5 PCM format code. |
| 677–691 | Bytes | All `FF`. |
| 692–791 | Bytes | All zero. |
| 792 | Byte | `FF`. |
| 793–971 | Bytes | All zero. |

The model, number, time fields, duration and index positions follow
ExifTool. The grouping of the six bytes preceding each position is a
convenient way to describe the spacing. Those bytes were all `FF` in the
sample, including for occupied slots. Constant bytes may have meanings
that these recordings do not reveal.

The clock fields have second resolution and no time zone. The recorder
can have the wrong date. Check field notes before assigning absolute
times. For the two-digit year, `sound` uses 2000–2099. ExifTool interprets
70–99 as 1970–1999.

## PCM format experiments

Compare byte 676 (`0x2A4`) with the rate and bit depth in the WAVE
`fmt ` chunk. Use the latter to interpret audio samples.

| Sample rate | 16-bit PCM | 24-bit PCM |
| --- | --- | --- |
| 44,100 Hz | `0x31` (374) | `0xB1` (366–373, 378–381) |
| 48,000 Hz | `0x33` (375) | `0xB3` (376) |
| 96,000 Hz | `0x35` (382) | `0xB5` (377) |

Numbers in parentheses identify the short test files. At each rate the
two codes differ by `0x80`. The first five combinations predicted
`0x35` for 96 kHz at 16 bits. A separate recording, `LS_50382.WAV`,
confirmed it. The field recordings all gave `0xB1`. The decoder returns
`None` for an unrecognised format, without extrapolating bit meanings.

Across the short tests, only the file number, times, duration, mark
positions and byte 676 varied. We found no independent field for LOW CUT,
MIC SENSE or the REC LEVEL dial. The headers alone cannot establish
the gain or filter response applied to the audio.

## Index marks

For slot *n* from 1 through 16, read four bytes at
`522 + 10 * (n - 1)`. The last position starts at 672. The value
`0xFFFFFFFF` means unused. Zero is a valid mark. File 379 gave
`{1: 5366, 2: 12106, 3: 23089}` in milliseconds.

`sound.olympus.index_annotations` converts milliseconds to the nearest
frame at the nominal file rate (ties to even), then adds the file's
offset on the recording timeline. **Check marks from split recordings
before using them.** The importer assigns each mark to the file containing
its index table. On the LS-5 tested here, that misplaced both marks made
after the split. See the [playback experiment](#split-index-experiment).

## Automatic file splits

All 11 field recordings contained 7–11 files each. Within each group
the start and end clock readings repeated across files, while the
embedded file number increased by one. File durations describe individual
segments. At 44,100 Hz and 24 bits, the full stereo segments contained
357,892,096 frames, or 2,147,352,576 audio bytes, just below 2 GiB.

For example, files 255–263 contain 3,205,791,744 frames in total.
Dividing by 44,100 gives 20 h 11 min 33.690 s. The recorder clock spans
20 h 17 min 04 s, a difference of 330.310 s. The headers alone cannot
explain the difference or justify inserting silence or correcting the rate.

`sound.olympus.suggest_splits` looks within each directory for matching
start and end times, consecutive embedded numbers and compatible stereo
PCM. It allows up to 1 MiB below 2 GiB for full segments, requires equal
intermediate lengths and permits a shorter final file. This tolerance
is an implementation choice. A candidate may lack its first or last
segment. Check the original file list before accepting it.

## Companion files on the card

Each of the following files in the test copy occupies 512 bytes.

| File | Observation |
| --- | --- |
| `DSS_FLDA/FLD_NAME.DAT` | Five 16-byte slots at offsets 0, 16, 32, 48 and 64 contain ASCII `Folder A` through `Folder E`, padded with zeros. The remaining bytes are zero. |
| `OLYML_TB.DAT` | Reading pairs as unsigned **big-endian** values gives a short sequence followed by `0xFFFF` pairs. In the card root, MUSIC and empty folders B–E, every pair was `0xFFFF`. |
| `DSS_FLDA/RECOVERY.DAT` | All bytes were zero. Its role during interrupted recording remains unknown. |

In each field folder with *N* WAV files, the table contained values
5 through *N* + 4. For example, the nine files numbered 255–263
corresponded to values 5–13. A directory or ordering table is plausible.
There is no established link between these values and split boundaries.

The first Folder A copy contained files 366–381 and entries 5–20.
The later copy included the next three WAVs (one independent recording
and two segments of one take) and a table with entries 5–23. Only
bytes 32–37 changed, from six `FF` bytes to `00 15 00 16 00 17`.
Both `FLD_NAME.DAT` and `RECOVERY.DAT` were unchanged. The table grew
by one entry per new WAV, with no visible delimiter between takes.
There was no intermediate snapshot after file 382.

(split-index-experiment)=
## Incorrect placement of index marks after automatic file splitting

On one **Olympus LS-5 running firmware 1.00**, the recorder stored all
five marks in the first file. The last two positions matched elapsed
time in the second file. Playing the files separately on the recorder
reproduced the error. This suggests a firmware bug. Its internal cause
and its presence on other units, firmware versions or models are unknown.

### How to reproduce the experiment

1. Record stereo PCM at 96 kHz and 24 bits continuously for about
   65 minutes. Let the recorder split the file automatically.
2. Place marks about 10 seconds, 30 seconds and 61 minutes into the
   first file. Watch the elapsed time and index counter at the split.
3. Place two more marks at one and two minutes on the second file's
   elapsed time display. Stop normally after about three minutes in
   that file.
4. Play each file separately on the recorder and check where it seeks
   for each mark. Compare the 16 index slots in each original WAV header
   in slot order before sorting by time.

### Results

The elapsed time display reset to zero at the split. The index counter
continued. The table uses one-based storage slots, independently of
the numbers displayed by the recorder.

| File | Frames | Duration from frames at 96 kHz | Occupied slots |
| --- | ---: | ---: | --- |
| `LS_50383.WAV` | 357,892,096 | 01:02:08.043 | 1–5 |
| `LS_50384.WAV` | 17,428,480 | 00:03:01.547 | None |

Both headers reported format code `0xB5` and the same recorder clock
interval (2026-12-30 20:59:04 to 22:04:18). The only differences between
the two `olym` payloads were the file number, the two duration fields
and the index positions. We found no segment identifier in the marks.

| Slot in file 383 | Stored milliseconds | File being recorded | Intended position in continuous audio |
| --- | ---: | --- | ---: |
| 1 | 10,090 | 383 | 00:00:10.090 |
| 2 | 30,157 | 383 | 00:00:30.157 |
| 3 | 3,661,192 | 383 | 01:01:01.192 |
| 4 | 59,971 | 384 | 01:03:08.014 |
| 5 | 119,999 | 384 | 01:04:08.042 |

During playback the recorder located all five marks in file 383 at
their stored offsets, including slots 4 and 5 near the beginning.
It found no marks in file 384. The intended positions above use the
operator's observations. For slots 4 and 5, add 357,892,096 / 96,000
seconds to the stored position in seconds, rounding only the final
result to milliseconds. This assumes consecutive audio without a gap.

### Limits of recovery

The drop in position between slots 3 and 4 agrees with the observed
split. A drop can flag a possible reset, but many splits leave no such
clue. For example, marks at 10 and 30 seconds in the first file followed
by marks at 60 and 120 seconds in the second yield an increasing sequence
that could equally describe four marks in the first file.

Check field notes or audible cues before assigning a mark to another
segment. Preserve the source file, slot and raw milliseconds alongside
any inferred position and record the evidence for the correction.
The importer does not perform this reconstruction.
