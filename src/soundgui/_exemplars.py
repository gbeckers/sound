"""The exemplar strip: one small spectrogram of each label used, to compare with.

While annotating, people drift when they label from memory: what was an ``A``
an hour ago becomes a ``D`` now. The strip shows, below the picture, the first
annotation of each label at the level that is being marked, in the order the
labels were first used, with how often each is used. The label of the box
being made, or of the annotation chosen, is outlined, and a click on a
thumbnail chooses that annotation.

All thumbnails of a strip are drawn to one frequency scale (the band that the
annotations of the level span together) and one time scale (so that the
longest fits), so that a sound that is higher, lower, shorter or longer than
another looks so.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QScrollArea, QSizePolicy, QWidget

#: Height of a thumbnail, and the widest and narrowest one, in pixels.
HEIGHT = 64
WIDEST = 160
NARROWEST = 12
_GAP = 8  # between thumbnails
_WINDOW = 256  # frames of a window of the thumbnails' spectrograms
_NFFT = 1024  # with zeros, for rows finer than the window's bins


def thumbnail_levels(
    samples: np.ndarray,
    samplerate: float,
    low: float,
    high: float,
    columns: int,
    rows: int = HEIGHT,
) -> np.ndarray:
    """A small spectrogram: levels in dB, ``rows`` × ``columns``, highest first.

    Parameters
    ----------
    samples :
        One channel, the stretch to show.
    samplerate :
        Its sample rate.
    low, high :
        The band to show, in Hz.
    columns, rows :
        The size of the result.

    The columns are spread evenly over ``samples``, each a Hann window of
    256 frames (shorter for a shorter stretch); the rows are evenly spaced in
    frequency, from the nearest bin of a spectrum padded with zeros.
    """
    samples = np.asarray(samples, dtype=np.float64)
    if samples.ndim != 1:
        raise ValueError(f"needs one channel; got samples of shape {samples.shape}")
    columns, rows = max(1, int(columns)), max(1, int(rows))
    window = min(_WINDOW, max(16, len(samples)))
    padded = np.pad(samples, (0, max(0, window - len(samples))))
    starts = np.linspace(0, len(padded) - window, columns).round().astype(int)
    frames = padded[starts[:, None] + np.arange(window)[None, :]]
    taper = np.hanning(window)
    power = np.abs(np.fft.rfft(frames * taper, n=_NFFT, axis=1)) ** 2
    power /= (taper.sum() / 2) ** 2  # 0 dB: a full-scale sine
    frequencies = np.linspace(high, low, rows)  # the highest first
    bins = np.clip(np.round(frequencies / samplerate * _NFFT), 0, _NFFT // 2)
    return 10 * np.log10(np.maximum(power[:, bins.astype(int)].T, 1e-20))


def thumbnail_image(
    levels: np.ndarray, colors: np.ndarray, db_range: float
) -> tuple[QImage, np.ndarray]:
    """An image of ``levels`` in ``colors`` (256 of 0xFFRRGGBB).

    The highest level in it is the highest colour, ``db_range`` below that
    the lowest. Returns the image and the pixels it is a view on, which must
    be kept as long as the image is.
    """
    ceiling = float(levels.max())
    index = np.clip((levels - (ceiling - db_range)) * (255.0 / db_range), 0, 255)
    pixels = np.ascontiguousarray(colors[index.astype(np.uint8)])
    height, width = pixels.shape
    image = QImage(pixels.data, width, height, 4 * width, QImage.Format.Format_RGB32)
    return image, pixels


@dataclass
class Exemplar:
    """One label in the strip."""

    label: str
    #: How many annotations at the level have it.
    count: int
    #: The index of the annotation shown, among the panel's annotations.
    index: int
    image: QImage
    pixels: np.ndarray  # kept for the image


class ExemplarStrip(QWidget):
    """A row of thumbnails, one of each label; see the module.

    :attr:`chosen` is emitted with the index of an annotation when its
    thumbnail is clicked.
    """

    chosen = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.exemplars: list[Exemplar] = []
        #: The label that is outlined.
        self.current = ""
        #: What is said when there is nothing to show.
        self.empty = ""
        self._ink = QColor(255, 150, 30)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_exemplars(
        self, exemplars: list[Exemplar], current: str, empty: str = ""
    ) -> None:
        self.exemplars, self.current, self.empty = exemplars, current, empty
        self.setToolTip(
            "The first of each label, to compare with; click one to choose it"
            if exemplars
            else ""
        )
        self.updateGeometry()
        self.adjustSize()
        self.update()

    def _label_height(self) -> int:
        return self.fontMetrics().height() + 4

    def _cells(self) -> list[QRectF]:
        """Where each thumbnail is drawn."""
        cells, x = [], float(_GAP)
        for exemplar in self.exemplars:
            width = float(exemplar.image.width())
            cells.append(QRectF(x, 2, width, HEIGHT))
            text = self.fontMetrics().horizontalAdvance(self._caption(exemplar))
            x += max(width, text) + _GAP
        return cells

    def _caption(self, exemplar: Exemplar) -> str:
        return f"{exemplar.label or '–'} ×{exemplar.count}"

    def sizeHint(self) -> QSize:
        cells = self._cells()
        width = int(cells[-1].right() + 2 * _GAP + 40) if cells else 200
        if not cells and self.empty:
            width = self.fontMetrics().horizontalAdvance(self.empty) + 2 * _GAP
        return QSize(width, HEIGHT + self._label_height() + 4)

    def index_at(self, x: float, y: float) -> int | None:
        """The annotation whose thumbnail is at a place, by its index."""
        for exemplar, cell in zip(self.exemplars, self._cells(), strict=True):
            if cell.adjusted(-2, -2, 2, self._label_height()).contains(x, y):
                return exemplar.index
        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            index = self.index_at(event.position().x(), event.position().y())
            if index is not None:
                self.chosen.emit(index)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        palette = self.palette()
        painter.fillRect(self.rect(), palette.window())
        if not self.exemplars:
            painter.setPen(palette.placeholderText().color())
            painter.drawText(
                self.rect().adjusted(_GAP, 0, 0, 0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self.empty,
            )
            return
        for exemplar, cell in zip(self.exemplars, self._cells(), strict=True):
            painter.drawImage(cell, exemplar.image)
            current = exemplar.label == self.current
            if current:
                painter.setPen(QPen(self._ink, 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(cell.adjusted(-1, -1, 1, 1))
            caption = QRectF(
                cell.left() - _GAP / 2,
                cell.bottom() + 2,
                10_000,
                self._label_height(),
            )
            font = painter.font()
            font.setBold(current)
            painter.setFont(font)
            painter.setPen(palette.windowText().color())
            painter.drawText(
                caption,
                Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
                " " + self._caption(exemplar),
            )


def strip_area(strip: ExemplarStrip) -> QScrollArea:
    """``strip`` in an area that scrolls sideways when it is wider."""
    area = QScrollArea()
    area.setWidget(strip)
    area.setWidgetResizable(False)
    area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    bar = area.horizontalScrollBar().sizeHint().height()
    area.setFixedHeight(strip.sizeHint().height() + bar + 2)
    area.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return area
