"""Command line: ``python -m sound info FILE ...`` and ``python -m sound benchmark FILE``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from ._benchmark import (
    DEFAULT_MAX_OUTPUT_BYTES,
    DEFAULT_REPEATS,
    DEFAULT_SECONDS,
    run_cli,
)
from ._info import describe_path, format_info
from .audiofile._audioreaderpcm import VALID_DTYPES


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m sound",
        description="Tools for sound recordings.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    info = commands.add_parser(
        "info",
        help="show everything known about audio files or sidecars",
        description=(
            "Show shape, timing, channels, metadata and, for WAVE files, the "
            "contents of every chunk. An audio file with a sidecar named "
            "after it is shown with the sidecar's overrides applied."
        ),
    )
    info.add_argument("paths", nargs="+", metavar="FILE", help="audio file or sidecar")
    info.add_argument(
        "--no-chunks",
        action="store_true",
        help="leave out the chunk-by-chunk contents of WAVE files",
    )
    bench = commands.add_parser(
        "benchmark",
        help="time reads from a recording where it is stored",
        description=(
            "Time reads of several lengths from a recording, to see how fast "
            "its storage and encoding can be read. By default every read is of "
            "a part not read before (cold); nothing is written and no settings "
            "are changed."
        ),
    )
    bench.add_argument("path", metavar="FILE", help="audio file or sidecar")
    bench.add_argument(
        "--seconds",
        type=float,
        nargs="+",
        default=list(DEFAULT_SECONDS),
        metavar="S",
        help="lengths of the reads in seconds (default: %(default)s)",
    )
    bench.add_argument(
        "--repeats",
        type=int,
        default=DEFAULT_REPEATS,
        help="timed reads per length (default: %(default)s)",
    )
    bench.add_argument(
        "--warm",
        action="store_true",
        help="read each part once before timing it, to time reading from the cache",
    )
    bench.add_argument(
        "--max-output-mb",
        type=float,
        default=DEFAULT_MAX_OUTPUT_BYTES / 1e6,
        metavar="MB",
        help="refuse reads that would return more than this (default: %(default)g)",
    )
    bench.add_argument(
        "--seed", type=int, help="seed for where the parts start (default: random)"
    )
    bench.add_argument(
        "--dtype",
        default="float32",
        choices=VALID_DTYPES,
        help="dtype to read as (default: %(default)s)",
    )
    bench.add_argument(
        "--threads",
        type=int,
        nargs="+",
        metavar="N",
        help=(
            "decoding threads to compare with serial reading, each at least 2 "
            "(default: the number in use)"
        ),
    )
    bench.add_argument(
        "--chunk-kib",
        type=float,
        metavar="KIB",
        help="chunk size for pipelined reads in KiB (default: the size in use)",
    )
    args = parser.parse_args(argv)
    if args.command == "benchmark":
        return run_cli(
            args.path,
            seconds=args.seconds,
            repeats=args.repeats,
            warm=args.warm,
            max_output_mb=args.max_output_mb,
            seed=args.seed,
            dtype=args.dtype,
            threads=args.threads,
            chunk_kib=args.chunk_kib,
        )

    failed = False
    printed = False
    for path in args.paths:
        try:
            text = format_info(describe_path(path, chunks=not args.no_chunks))
        except (OSError, ValueError, ImportError) as e:
            print(f"{path}: {e}", file=sys.stderr)
            failed = True
            continue
        if printed:
            print()
        print(text)
        printed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
