"""Source files that must survive exports, including from slices and composites."""

from __future__ import annotations

import os
from pathlib import Path

from ._slice import SoundSlice
from ._sound import Sound
from .audiofile._audioreader import AudioFile


def collect_sources(sound: Sound) -> tuple[list[Sound], set[Path]]:
    """Collect leaves for encoding and all source paths protected from export."""
    leaves: list[Sound] = []
    paths: set[Path] = set()
    seen: set[int] = set()

    def visit(part: Sound) -> None:
        if id(part) in seen:
            return
        seen.add(id(part))
        if isinstance(part, SoundSlice):
            visit(part.source)
            return
        if part._absolute_source_path is not None:
            paths.add(part._absolute_source_path)
        if isinstance(part, AudioFile):
            paths.add(part._absolute_audio_path)
        children = getattr(part, "children", ())
        if not children:
            leaves.append(part)
        for child in children:
            visit(child)

    visit(sound)
    return leaves, paths


def is_source(target: Path, sources: set[Path]) -> bool:
    """Check both names and file identity, including aliases on case-insensitive disks."""
    resolved = target.resolve()
    try:
        existing = target.stat()
    except FileNotFoundError:
        existing = None
    for source in sources:
        if resolved == source.resolve():
            return True
        if existing is not None:
            try:
                if os.path.samestat(existing, source.stat()):
                    return True
            except FileNotFoundError:
                # Bound annotation documents can be edited offline.
                continue
    return False
