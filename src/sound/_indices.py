"""Integer parameters follow Python's index protocol, never numeric coercion."""

from __future__ import annotations

import operator
from typing import SupportsIndex, cast

import numpy as np


def as_index(value: object, name: str) -> int:
    """Return a Python integer; reject booleans, floats and numeric text.

    Type validation is separate from range validation: some indices, such as
    datetime_at's frame, deliberately permit negative or extrapolated values.
    """
    if isinstance(value, (bool, np.bool_)):
        raise TypeError(f"{name} must be an integer, not a boolean")
    try:
        return operator.index(cast(SupportsIndex, value))
    except TypeError as error:
        raise TypeError(f"{name} must be an integer; got {value!r}") from error
