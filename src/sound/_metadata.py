"""Independent snapshots of descriptive metadata."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from types import MappingProxyType
from typing import Any


def copy_metadata(
    metadata: Mapping[str, Any], name: str = "metadata"
) -> dict[str, Any]:
    """Copy a mapping and its values using the values' deepcopy protocols.

    Custom objects are responsible for implementing independent copying.
    Serialization support is a separate concern.
    """
    try:
        return deepcopy(dict(metadata))
    except Exception as error:
        raise TypeError(f"{name} must support independent deep copying") from error


def metadata_snapshot(
    metadata: Mapping[str, Any], name: str = "metadata"
) -> Mapping[str, Any]:
    """Return an independent snapshot with a read-only outer mapping."""
    return MappingProxyType(copy_metadata(metadata, name))
