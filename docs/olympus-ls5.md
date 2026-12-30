# Olympus LS-5 recording metadata

These notes describe stereo PCM WAVE files made by an Olympus LS-5.
They combine [ExifTool's Olympus WAV table](https://exiftool.org/TagNames/Olympus.html#WAV)
with observations from 17 short test recordings (file numbers 366–382)
and 102 files from 11 long field recordings in Costa Rica. The sample
counts below refer to these sets. ExifTool also lists the LS-10 and LS-11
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
ID. Its absolute position can vary between WAVE files. All 119 payloads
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
offset on the recording timeline. **File-relative timing across an
automatic split remains an assumption.** Keep the original millisecond
values and verify positions against audible events.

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

The saved Folder A table contains 5–20 (16 entries). The initial copy
had 16 WAV files. A seventeenth WAV was added separately, so the local
table and WAVs may represent different moments. Compare complete snapshots
before interpreting a discrepancy as recorder behaviour.

## Pending experiment with a split recording

1. Save a fresh copy of the card's folder listing and companion files
   before recording. Keep the existing recordings in Folder A.
2. Record continuously in that folder at 96 kHz, stereo, 24-bit PCM.
   At six bytes per frame, the observed full segment size predicts a
   split near 1 h 02 min 08 s. Allow at least 65 minutes and confirm
   that a second file was created.
3. Place marks near 10 s, 30 s, 61 min, 63 min and 64 min. Speak a
   distinct label at each mark. Note elapsed time on an independent
   timer and whether the displayed time or index numbering restarts.
4. Stop normally and save both WAVs and a fresh copy of the companion
   files separately. Compare the tables, timestamps and all 16 slots
   in both headers.
5. For a mark at 63 min, expect about 52,000 ms if positions restart
   at the predicted split, or 3,780,000 ms if measured from the start
   of the take. Use the actual first file's frame count and rate for
   the final comparison. Check for duplicated tables and compare the
   marks with the spoken labels independently of the importer.
