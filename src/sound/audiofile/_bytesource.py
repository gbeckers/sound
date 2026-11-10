""":class:`ByteSource` protocol and implementations.

:class:`ByteSource` protocol provides abstraction for random access to bytes
from files or memory.

:class:`MMapBufferSource` is a memory-mapped file source.

:class:`BytesBufferSource` is a bytes-like object source, to be used for testing purposes.

These sources implement a view() method that returns a memoryview object for efficient data reading.
Note that the memoryview is only valid as long as the source instance has not been closed. Using
them as context managers ensures that the memoryview is released when the context is exited. E.g.:

>>> import struct
>>> with MMapBufferSource(path) as source:
...     mv = source.view() # mv is a memoryview object
...     fourcc = struct.unpack_from('<I', mv[:4])[0].decode('ascii')
>>> print(f'FourCC: {fourcc:08x}')

"""

from __future__ import annotations

import mmap
from pathlib import Path
from typing import IO, Protocol, runtime_checkable


@runtime_checkable
class ByteSource(Protocol):
    @property
    def size(self) -> int: ...
    def view(self) -> memoryview: ...
    def read(self, start: int, size: int) -> bytes: ...
    def close(self) -> None: ...
    def __enter__(self) -> ByteSource: ...
    def __exit__(self, exc_type, exc, tb) -> None: ...


class MMapBufferSource:
    """
    Buffered byte source of memory-mapped file data.

    This can be used for efficient viewing of bytes in potentially large files.
    The `view` method returns a memoryview of the memory-mapped data. Note
    that the memoryview only remains valid as long as the `MMapBufferSource`
    instance has not been closed.

    Attributes
    ----------
    size :
        The size of the memory-mapped file in bytes.

    Example
    -------
    >>> import struct
    >>> path = 'path/to/file.wav'
    >>> with MMapBufferSource(path) as source:
    ...     mv = source.view() # mv is a memoryview object
    ...     fourcc, size = struct.unpack_from('<4sI', mv[:8])
    >>> print(fourcc, size)
    """

    def __init__(self, path: str | Path):
        """
        Initializes an object for handling memory-mapped file views.

        Parameters
        ----------
        path :
            The file path to be memory-mapped.
        """
        self._path = Path(path)
        self._file: IO[bytes] = open(self._path, "rb")  # noqa: SIM115 — persistent mmap; closed in close()
        self._mmap = mmap.mmap(
            self._file.fileno(),
            0,
            access=mmap.ACCESS_READ,
        )
        self._view = memoryview(self._mmap)

    @property
    def size(self) -> int:
        """Returns the size of the memory-mapped file in bytes."""
        return len(self._mmap)

    def view(self) -> memoryview:
        """
        Returns a memoryview object for the associated memory-mapped data.

        This method provides direct access to a memoryview, which can be used for
        manipulating the underlying buffer without creating a copy of the data.
        Note that the memoryview is only valid as long as the MMapBufferSource
        instance has not been closed

        Returns
        -------
        A memoryview object corresponding to the data buffer.
        """
        return self._view

    def read(self, start: int, size: int) -> bytes:
        """
        Reads a specific portion of data from the underlying memory view.

        Parameters
        ----------
        start :
            The starting position within the memory view from where to begin
            reading data.
        size :
            The number of bytes to read from the specified starting position.

        Returns
        -------
        A bytes object that is a copy of the data.
        """
        b = self.view()[start : start + size].tobytes()
        if len(b) != size:
            raise EOFError(
                f"Could not read {size:,} bytes from {self._path} "
                f"(length: {self.size:,} bytes) at start {start:,}"
            )
        return b

    def close(self) -> None:
        """Releases the memory-mapped file resources."""
        self._view.release()
        self._mmap.close()
        self._file.close()

    def __enter__(self) -> MMapBufferSource:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class BytesBufferSource:
    """
    A byte source that wraps a bytes object.

    This class is useful for testing purposes when we don't want to
    create an actual file.
    """

    def __init__(self, data: bytes):
        self._data = data

    @property
    def size(self) -> int:
        return len(self._data)

    def view(self) -> memoryview:
        return memoryview(self._data)

    def read(self, start: int, size: int) -> bytes:
        b = self._data[start : start + size]
        if len(b) != size:
            raise EOFError(
                f"Could not read {size:,} bytes from bytes object "
                f"(length: {self.size:,} bytes) at start {start:,}"
            )
        return b

    def close(self) -> None:
        pass

    def __enter__(self) -> BytesBufferSource:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        pass


def make_source(obj: str | Path | bytes) -> MMapBufferSource | BytesBufferSource:
    """Create a ByteSource from a file path or bytes object.

    Supports memory-mapped files, returning a `MMapBufferSource`,
    and bytes objects, returning a `BytesBufferSource`.
    """
    if isinstance(obj, (str, Path)):
        return MMapBufferSource(obj)
    if isinstance(obj, (bytes,)):
        return BytesBufferSource(obj)
    raise TypeError(f"Unsupported source type: {type(obj)}")
