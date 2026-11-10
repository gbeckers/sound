"""Command line: ``python -m sound info FILE ...``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from ._info import describe_path, format_info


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
    args = parser.parse_args(argv)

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
