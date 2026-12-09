"""The browser window, driven without a display."""

import dataclasses
import os
import time

import numpy as np
import pytest
from conftest import bext_chunk, ramp

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("yaml")
pytest.importorskip("ruamel.yaml")

from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtMultimedia import QMediaDevices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QTreeWidgetItemIterator

from sound import open_sound
from soundexplorer.browser import (
    _MIN_SPAN,
    BrowserWindow,
    Selection,
    ViewSettings,
    _clock,
    _duration,
    _round_duration,
    colormap_colors,
    take_options,
)
from soundexplorer.explorer import _BROWSER_TAB, _INFO_TAB, ExplorerWindow


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def wav(make_wav):
    t = np.arange(96000) / 48000
    left = 16000 * np.sin(2 * np.pi * 3000 * t)
    right = 16000 * np.sin(2 * np.pi * 12000 * t)
    return make_wav(
        "rec.wav",
        np.stack([left, right], axis=1),
        extra=bext_chunk("2025-05-03", "04:12:10"),
    )


@pytest.fixture
def window(app, wav):
    window = BrowserWindow(wav)
    window.show()
    app.processEvents()
    assert window.panel.view.finish()
    yield window
    window.close()


def brightest_row(view):
    """The image row that is brightest, as a fraction of the height from 0 Hz."""
    pixels = view._picture.pixels
    return 1 - (pixels & 0xFF00).sum(axis=1).argmax() / (pixels.shape[0] - 1)


def test_starts_empty_with_a_hint(app):
    window = BrowserWindow()
    assert window.windowTitle() == "Sound Browser"
    assert "drop one here" in window.panel.message.text()
    assert window.panel.currentIndex() == 0
    assert not window._view_actions[0].isEnabled()


def test_shows_a_file_from_beginning_to_end(window):
    view = window.panel.view
    assert window.windowTitle() == "rec.wav — Sound Browser"
    assert (view.start, view.stop) == (0.0, 96000.0)
    assert view.scan.done and view.scan.exact
    picture = view._picture
    assert picture.image.width() == view.scan.width == view.width() - 62
    assert picture.image.height() == 513
    assert brightest_row(view) == pytest.approx(3000 / 24000, abs=0.01)
    assert picture.amplitude == pytest.approx(0.49, abs=0.01)
    assert window.panel.status.text().startswith(
        "0:00:02.000 shown · 1.78 ms per pixel · all of it read"
    )
    assert not window.grab().isNull()


def test_channel_and_window_change_the_picture(window):
    panel, view = window.panel, window.panel.view
    assert [a.text() for a in panel._channel_actions] == ["ch0", "ch1"]
    assert panel.channel.text() == "ch0"
    panel.show_channels([1])
    assert panel.channel.text() == "ch1"
    assert view.finish()
    assert brightest_row(view) == pytest.approx(0.5, abs=0.01)
    panel.nfft.setCurrentIndex(0)
    assert view.finish()
    assert view._picture.image.height() == 129
    panel.statistic.setCurrentIndex(1)
    assert view.settings.statistic == "max"
    assert brightest_row(view) == pytest.approx(0.5, abs=0.01)


def test_settings_are_in_a_panel_that_is_hidden_at_first(window, app):
    panel, view = window.panel, window.panel.view
    assert panel.settings_panel.isHidden()
    width = view.width()
    panel.settings_action.trigger()
    app.processEvents()
    assert panel.settings_panel.isVisible()
    assert view.width() < width
    assert panel.settings_panel.width() == panel._settings_width
    assert view.finish()
    assert view._picture.image.width() == view.width() - 62
    panel.db_range.setValue(40)
    assert view.settings.db_range == 40
    panel.settings_action.trigger()
    app.processEvents()
    assert panel.settings_panel.isHidden()
    assert view.width() == width


def test_settings_last_between_sessions(app, wav, tmp_path):
    def store():
        return QSettings(str(tmp_path / "browser.ini"), QSettings.Format.IniFormat)

    first = BrowserWindow(wav)
    first.panel.restore(store())
    assert first.panel.view.settings == ViewSettings()
    assert not first.panel.settings_action.isChecked()
    first.panel.nfft.setCurrentIndex(0)
    first.panel.statistic.setCurrentIndex(1)
    first.panel.db_range.setValue(45)
    first.panel.settings_action.trigger()
    first.close()

    second = BrowserWindow(wav)
    second.panel.restore(store())
    second.show()
    app.processEvents()
    assert second.panel.view.settings == ViewSettings(
        nfft=256, statistic="max", db_range=45
    )
    assert second.panel.nfft.currentData() == 256
    assert second.panel.settings_panel.isVisible()
    assert second.panel.view.finish()
    assert second.panel.view._picture.image.height() == 129
    second.close()


def test_settings_that_make_no_sense_are_not_taken(app, tmp_path):
    store = QSettings(str(tmp_path / "browser.ini"), QSettings.Format.IniFormat)
    store.setValue("nfft", 1000)
    store.setValue("statistic", "median")
    store.setValue("db_range", 100000)
    window = BrowserWindow()
    window.panel.restore(store)
    assert window.panel.view.settings == ViewSettings(db_range=140)


def test_zero_padding_gives_more_bins(window):
    panel, view = window.panel, window.panel.view
    panel.padding.setCurrentIndex(2)
    assert view.settings.padding == 4
    assert view.finish()
    assert view._picture.image.height() == 2049
    assert brightest_row(view) == pytest.approx(3000 / 24000, abs=0.005)


def test_colormaps_and_fixed_levels(window):
    panel, view = window.panel, window.panel.view
    form = panel._levels_form
    assert form.isRowVisible(panel.db_range) and not form.isRowVisible(panel.db_high)
    following = view._picture.pixels.copy()

    panel.colormap.setCurrentIndex(panel.colormap.findData("grey"))
    assert view.settings.colormap == "grey"
    grey = view._picture.pixels
    assert (grey != following).any()
    assert ((grey >> 16 & 0xFF) == (grey & 0xFF)).all()
    # White is the lowest level: the tone is the darkest row.
    loudest = (following & 0xFF00).sum(axis=1).argmax()
    assert (grey & 0xFF).sum(axis=1).argmin() == loudest

    panel.auto_levels.setCurrentIndex(1)
    assert view.settings.auto_levels is False
    assert not form.isRowVisible(panel.db_range) and form.isRowVisible(panel.db_low)
    # The tone is 6 dB below full scale: between these levels it is all white,
    panel.db_high.setValue(20)
    panel.db_low.setValue(15)
    assert (view._picture.pixels == 0xFFFFFFFF).all()
    # and with the highest colour below it, it is black.
    panel.db_high.setValue(-10)
    assert panel.db_low.value() == -15  # stays under the highest
    assert (view._picture.pixels == 0xFF000000).any()


def test_scale_bar_is_a_round_part_of_the_view(window, app):
    panel, view = window.panel, window.panel.view
    assert view.settings.scale_bar
    duration, length = view._scale_bar()  # 2 s are shown
    assert duration == 0.2
    assert length == pytest.approx((view.width() - 62) / 10)
    with_bar = window.grab().toImage()
    panel.scale_bar.setChecked(False)
    app.processEvents()
    assert not view.settings.scale_bar
    assert window.grab().toImage() != with_bar


def test_round_durations():
    assert [_round_duration(s) for s in (0.00037, 0.0031, 0.9, 7, 4000, 400000)] == [
        pytest.approx(0.0002),
        0.002,
        0.5,
        5,
        3600,
        4 * 86400,
    ]
    assert [_duration(s) for s in (0.0002, 0.5, 5, 120, 7200, 4 * 86400)] == [
        "0.2 ms",
        "500 ms",
        "5 s",
        "2 min",
        "2 h",
        "4 d",
    ]


def shift_drag(view, begin, end):
    shift = Qt.KeyboardModifier.ShiftModifier
    QTest.mousePress(view, Qt.MouseButton.LeftButton, shift, QPoint(*begin))
    QTest.mouseMove(view, QPoint(*end))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, shift, QPoint(*end))


def test_shift_drag_selects_time_and_frequencies(window, app):
    view = window.panel.view
    plot = view._plot_rect()
    left, width = int(plot.left()), int(plot.width())
    middle = int(plot.center().y())
    bare = window.grab().toImage()
    # From right to left and from the middle to the top.
    shift_drag(view, (left + width // 2, middle), (left + width // 4, int(plot.top())))
    selection = view.selection
    assert selection.start == pytest.approx(24000, abs=200)
    assert selection.stop == pytest.approx(48000, abs=200)
    assert selection.low == pytest.approx(12000, abs=100)
    assert selection.high == 24000
    # Said at the selection itself, and in the status line only if not there.
    assert "selected" not in window.panel.status.text()
    window.panel.selection_labels.setChecked(False)
    assert "selected 0:00:00.5" in window.panel.status.text()
    assert "–24.00 kHz" in window.panel.status.text()
    assert window.grab().toImage() != bare

    view.zoom_to_selection()
    margin = 0.05 * (selection.stop - selection.start)
    assert view.start == pytest.approx(selection.start - margin)
    assert view.stop == pytest.approx(selection.stop + margin)
    assert view.selection == selection  # zooming keeps it
    view.show_all()

    # In the oscillogram only time is selected, and not beyond the sound.
    wave = int(view._wave_rect().center().y())
    shift_drag(view, (left + width // 2, wave), (left + 2 * width, wave))
    assert (view.selection.low, view.selection.high) == (0, 24000)
    assert view.selection.stop == 96000
    parts = window.panel.status.text().split(" · ")
    assert [p for p in parts if p.startswith("selected")] == ["selected 0:00:01.000"]

    shift_drag(view, (left + 50, middle), (left + 50, middle))  # a Shift-click
    assert view.selection is None


def drag(view, begin, end, modifier=Qt.KeyboardModifier.NoModifier):
    QTest.mousePress(view, Qt.MouseButton.LeftButton, modifier, QPoint(*begin))
    QTest.mouseMove(view, QPoint(*end))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, modifier, QPoint(*end))


def test_ctrl_drag_selects_time_alone(window):
    view = window.panel.view
    plot = view._plot_rect()
    left, width = int(plot.left()), int(plot.width())
    middle = int(plot.center().y())
    ctrl = Qt.KeyboardModifier.ControlModifier
    drag(view, (left + width // 4, middle), (left + width // 2, middle + 40), ctrl)
    selection = view.selection
    assert selection.start == pytest.approx(24000, abs=200)
    assert selection.stop == pytest.approx(48000, abs=200)
    assert (selection.low, selection.high) == (0, 24000)
    drag(view, (left + 50, middle), (left + 50, middle), ctrl)  # a Ctrl-click
    assert view.selection is None


def test_sides_and_corners_of_the_selection_can_be_dragged(window):
    view = window.panel.view
    view.select(24000, 48000, 6000, 12000)
    QApplication.processEvents()  # the selection is described: less room
    x0, x1, y0, y1 = (round(v) for v in view._selection_rect())
    x, y = (x0 + x1) // 2, (y0 + y1) // 2
    cursors = Qt.CursorShape

    # The pointer shows what can be taken hold of.
    for place, cursor in (
        ((x0 + 2, y), cursors.SizeHorCursor),
        ((x1 - 2, y), cursors.SizeHorCursor),
        ((x, y0 - 3), cursors.SizeVerCursor),
        ((x0, y0), cursors.SizeFDiagCursor),
        ((x1, y0), cursors.SizeBDiagCursor),
        ((x, y), cursors.ArrowCursor),
        ((x0 - 20, y), cursors.ArrowCursor),
        ((x, y1 + 20), cursors.ArrowCursor),
    ):
        QTest.mouseMove(view, QPoint(*place))
        assert view.cursor().shape() == cursor, place

    # A side moves alone, and by as much as the pointer does.
    drag(view, (x1 - 2, y), (x1 + 98, y + 30))
    moved = view.selection
    assert (moved.start, moved.low, moved.high) == (24000, 6000, 12000)
    assert view._x_of(moved.stop) == pytest.approx(x1 + 100, abs=1)
    assert (view.start, view.stop) == (0, 96000)  # the view stayed

    drag(view, (x, y0 + 2), (x, y0 - 28))
    assert view.selection.high > 12000
    assert view.selection.low == 6000 and view.selection.stop == moved.stop

    # A corner moves two sides; past the sides across they change places.
    view.select(24000, 48000, 6000, 12000)
    drag(view, (x0, y1), (x1 + 50, y0 - 50))
    turned = view.selection
    assert (turned.start, turned.low) == (48000, 12000)
    assert turned.stop > 48000 and turned.high > 12000

    # Dragged out of the picture it ends at the end, and is never let go of.
    view.select(24000, 48000, 6000, 12000)
    drag(view, (x1, y), (view.width() + 500, y))
    assert (view.selection.start, view.selection.stop) == (24000, 96000)
    view.select(24000, 48000, 6000, 12000)
    drag(view, (x1, y), (x0, y))
    assert view.selection is not None

    # In the oscillogram the sides of time can be dragged as well.
    view.select(24000, 48000, 6000, 12000)
    wave = int(view._wave_rect().center().y())
    drag(view, (x0, wave), (x0 - 40, wave))
    assert view.selection.start < 24000 and view.selection.stop == 48000
    assert (view.selection.low, view.selection.high) == (6000, 12000)

    # Of all frequencies, it becomes a band when its top is dragged down.
    view.select(24000, 48000)
    plot = view._plot_rect()  # smaller, now that the selection is described
    drag(view, (x, int(plot.top()) + 1), (x, int(plot.center().y())))
    assert view.selection.low == 0
    assert view.selection.high == pytest.approx(12000, abs=200)

    # Elsewhere a drag still moves the view.
    view.zoom(0.5)
    start, selection = view.start, view.selection
    away = int(plot.right()) - 200
    drag(view, (away, y), (away + 100, y))
    assert view.start < start and view.selection == selection


def test_plain_drag_still_moves_and_keys_handle_the_selection(window):
    view = window.panel.view
    view.zoom(0.5)
    start = view.start
    plot = view._plot_rect()
    x, y = int(plot.center().x()), int(plot.center().y())
    none = Qt.KeyboardModifier.NoModifier
    QTest.mousePress(view, Qt.MouseButton.LeftButton, none, QPoint(x, y))
    QTest.mouseMove(view, QPoint(x + 100, y))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, none, QPoint(x + 100, y))
    assert view.start < start and view.selection is None

    view.select(50000, 40000, 5000, 1e9)  # in any order, cut to what there is
    assert view.selection == Selection(40000, 50000, 5000, 24000)
    QTest.keyClick(view, Qt.Key.Key_Return)
    assert (view.start, view.stop) == (39500, 50500)
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert view.selection is None
    view.select(100, 100)
    assert view.selection is None


def test_frequencies_are_zoomed_and_moved(window, app):
    view = window.panel.view
    plot = view._plot_rect()
    x, middle = int(plot.center().x()), plot.center().y()
    assert view.band is None and (view.low, view.high) == (0, 24000)
    whole = window.grab().toImage()

    # With Ctrl, the wheel zooms frequencies at the pointer, and not time.
    def wheel(x, y, turned, modifiers=Qt.KeyboardModifier.NoModifier):
        place = QPointF(x, y)
        event = QWheelEvent(
            place,
            view.mapToGlobal(place),
            QPoint(),
            QPoint(0, turned),
            Qt.MouseButton.NoButton,
            modifiers,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(view, event)

    wheel(x, middle, 120, Qt.KeyboardModifier.ControlModifier)
    assert (view.low, view.high) == pytest.approx((3000, 21000))
    assert (view.start, view.stop) == (0, 96000)
    assert view._frequency_at(middle) == pytest.approx(12000)
    assert view._y_of(12000) == pytest.approx(middle)
    assert window.grab().toImage() != whole
    # So does the wheel on the frequency axis; there a drag moves them.
    wheel(10, plot.bottom(), 120)
    assert (view.low, view.high) == pytest.approx((3000, 16500))
    drag(view, (10, int(middle)), (10, int(middle + plot.height() / 3)))
    assert (view.low, view.high) == pytest.approx((7500, 21000), abs=30)
    drag(view, (10, int(middle)), (10, 0))  # not beyond 0 Hz
    assert (view.low, view.high) == pytest.approx((0, 13500))
    # The 3 kHz of channel 0 is where it belongs, and what is selected too.
    assert brightest_row(view) == pytest.approx(0.125, abs=0.01)
    view.select(24000, 72000, 2700, 5400)
    app.processEvents()  # the selection is described: less room
    plot = view._plot_rect()
    _, _, top, bottom = view._selection_rect()
    assert top == pytest.approx(plot.bottom() - 0.4 * plot.height())
    assert bottom == pytest.approx(plot.bottom() - 0.2 * plot.height())
    QTest.keyClick(view, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert (view.low, view.high) == pytest.approx((2565, 5535))
    assert (view.start, view.stop) == (21600, 74400)
    QTest.keyClick(view, Qt.Key.Key_PageUp)
    assert view.low == pytest.approx(2565 + 594)
    QTest.keyClick(view, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
    assert view.high - view.low == pytest.approx(5940)
    assert not window.grab().isNull()
    # Not closer than is of use; and all again with a double click there.
    view.zoom_band(1e-9)
    assert view.high - view.low == pytest.approx(120)
    QTest.mouseDClick(view, Qt.MouseButton.LeftButton, pos=QPoint(10, int(middle)))
    assert view.band is None and (view.low, view.high) == (0, 24000)

    # The highest colour is the highest level of what is shown: of the soft
    # there is more to see without the loud.
    view.clear_selection()
    view.show_all()
    assert view.finish()
    dark = (view._picture.pixels == view._picture.pixels.min()).mean()
    view.set_band(6000, 9000)
    assert (view._picture.pixels == view._picture.pixels.min()).mean() < dark


def test_times_and_frequencies_are_written_at_the_selection(window, app):
    panel, view = window.panel, window.panel.view
    plot = view._plot_rect()

    def check(*texts):
        labels = view._selection_labels()
        assert [text for _, text in labels] == list(texts)
        boxes = [box for box, _ in labels]
        assert all(plot.contains(box) for box in boxes)
        for i, box in enumerate(boxes):
            assert not any(box.intersects(other) for other in boxes[i + 1 :])
        return boxes

    # The recording began at 4:12:10. Outside what is selected, by its sides.
    view.select(24000, 72000, 6000, 18000)
    begin, end, high, low, length = check(
        "4:12:10.500", "4:12:11.500", "18.00 kHz", "6.00 kHz", "1.000 s"
    )
    x0, x1, y0, y1 = view._selection_rect()
    assert begin.right() <= x0 and begin.top() >= y1
    assert end.left() >= x1 and end.top() >= y1
    assert high.right() <= x0 and high.top() >= y0 and low.bottom() <= y1
    assert length.bottom() <= y0
    assert length.center().x() == pytest.approx((x0 + x1) / 2, abs=1)
    assert not window.grab().isNull()
    # Of all frequencies there are none to say, and no room below.
    view.select(24000, 72000)
    begin, end, length = check("4:12:10.500", "4:12:11.500", "1.000 s")
    assert begin.right() <= x0 and end.left() >= x1 and length.top() >= plot.top()
    # Flat, at the edges, or partly out of view: each still has a place, or
    # is left out.
    view.select(0, 96000, 0, 300)
    check("4:12:10.000", "4:12:12.000", "0.00 – 0.30 kHz", "2.000 s")
    view.select(40000, 40400, 23000, 24000)
    check("4:12:10.833", "4:12:10.842", "23.00 – 24.00 kHz", "8.3 ms")
    view.select(24000, 72000, 6000, 18000)
    view.set_view(48000, 96000)
    check("4:12:11.500", "18.00 kHz", "6.00 kHz", "1.000 s")
    view.set_view(80000, 96000)
    assert view._selection_labels() == []

    panel.selection_labels.setChecked(False)
    assert not view.settings.selection_labels
    assert not window.grab().isNull()


def test_what_is_selected_is_described_and_measured(window, app):
    panel, view, info = window.panel, window.panel.view, window.panel.info
    assert info.isHidden()
    view.select(24000, 72000, 2000, 4000)
    assert info.isVisible()
    where, measuring = info.text().split("\n")
    # The recording began at 04:12:10.
    assert where == (
        "Selected 4:12:10.500 – 4:12:11.500 · 0:00:01.000 · "
        "frames 24000–72000 · 2.00 – 4.00 kHz"
    )
    assert measuring == "Measuring…"
    assert info.finish()
    # Channel 0 is a tone of 3 kHz at half the full scale.
    assert info.text().split("\n")[1] == (
        "Peak frequency 3.00 kHz · level -6.2 dB · largest sample -6.2 dB"
    )
    panel.show_channels([1])  # 12 kHz: little of it in this band
    assert info.finish()
    level = float(info.text().split("level ")[1].split(" dB")[0])
    assert level < -60

    panel.selection_info.setChecked(False)
    assert info.isHidden()
    panel.selection_info.setChecked(True)
    assert info.isVisible() and info.finish()
    view.clear_selection()
    assert info.isHidden()


def test_channels_are_shown_one_below_the_other(window, app):
    panel, view = window.panel, window.panel.view
    alone = view._plot_rect()
    everything, _, left, right = panel.channel.menu().actions()
    everything.trigger()
    assert view.channels == (0, 1) and view.channel == 0
    assert panel.channel.text() == "All channels"
    assert left.isChecked() and right.isChecked()
    assert view.finish()
    upper, lower = view._plot_rect(0), view._plot_rect(1)
    assert upper.top() < alone.top() and lower.bottom() == alone.bottom()
    assert view._wave_rect(1).top() > upper.bottom()
    assert upper.height() == pytest.approx(lower.height(), abs=1)
    # 3 kHz above, 12 kHz below, and as bright: they are to one scale.
    rows = {}
    for channel, picture in view._pictures.items():
        strength = picture.pixels.astype(np.int64).sum(axis=1)
        rows[channel] = 1 - strength.argmax() / (len(strength) - 1)
    assert rows[0] == pytest.approx(0.125, abs=0.01)
    assert rows[1] == pytest.approx(0.5, abs=0.01)
    assert view._pictures[0].pixels.max() == view._pictures[1].pixels.max()
    assert not window.grab().isNull()

    # What is selected in one is selected in all, by the scale of that one;
    # and the channel clicked in is the one that is played.
    heard = []
    view.listened.connect(lambda: heard.append(view.channel))
    x = int(lower.left()) + 100
    shift_drag(view, (x, int(lower.center().y())), (x + 200, int(lower.top())))
    assert view.channel == 1 and heard == [1]
    assert view.selection.low == pytest.approx(12000, abs=200)
    assert view.selection.high == 24000
    for lane in (0, 1):
        _, _, top, bottom = view._selection_rect(lane)
        plot = view._plot_rect(lane)
        assert top == plot.top()
        assert bottom == pytest.approx(plot.center().y(), abs=2)
    # A side of it can be dragged in the other.
    app.processEvents()  # the selection is described: less room
    x0, x1, y0, y1 = (round(v) for v in view._selection_rect(0))
    drag(view, ((x0 + x1) // 2, y1), ((x0 + x1) // 2, y1 + 30))
    assert view.selection.low < 11000 and view.channel == 0

    view.select(24000, 72000, 2000, 4000)
    assert panel.info.finish()
    where, first, second = panel.info.text().split("\n")
    assert first.startswith("ch0: Peak frequency 3.00 kHz · level -6.2 dB")
    assert second.startswith("ch1: Peak frequency ")
    assert float(second.split("level ")[1].split(" dB")[0]) < -60

    # The ticks say what is shown; the last one stays.
    left.trigger()
    assert view.channels == (1,) and view.channel == 1
    assert panel.channel.text() == "ch1" and not left.isChecked()
    right.trigger()
    assert view.channels == (1,) and right.isChecked()
    assert view.finish()
    assert view._plot_rect().height() > upper.height()
    assert brightest_row(view) == pytest.approx(0.5, abs=0.01)


def test_two_channels_are_played_in_stereo(window, app):
    panel, view, player = window.panel, window.panel.view, window.panel.player
    player.volume = 0.0
    heard = []
    view.listened.connect(lambda: heard.append(view.played))
    panel.play_stereo.setChecked(True)
    assert view.played == (0,) and heard == []  # one is shown: no pair
    panel.show_channels([0, 1])
    assert view.played == (0, 1) and heard == [(0, 1)]
    view.listen(1)  # the lowest: with the one above it, which stays left
    assert view.channel == 1 and view.played == (0, 1) and len(heard) == 1
    assert not window.grab().isNull()

    view.select(24000, 36000)
    panel.toggle_play()
    assert player.active, player.error
    feed = player.feed
    assert feed.channels == (0, 1)
    # While it plays: one channel again, the pair, and what is shown.
    panel.play_stereo.setChecked(False)
    assert feed.channels == (1,)
    panel.play_stereo.setChecked(True)
    assert feed.channels == (0, 1)
    panel.show_channels([0])
    assert feed.channels == (0,)
    player.stop()
    assert heard == [(0, 1), (1,), (0, 1), (0,)]


def test_playing_what_is_selected(window, app):
    if QMediaDevices.defaultAudioOutput().isNull():
        pytest.skip("no audio output")
    panel, view, player = window.panel, window.panel.view, window.panel.player
    player.volume = 0.0  # nobody needs to hear the tests
    assert panel.play_action.text() == "Play" and panel.play_action.isEnabled()
    assert not panel.stop_action.isEnabled()
    view.select(24000, 36000)  # a quarter of a second
    panel.play_action.trigger()
    assert player.active, player.error
    assert player.feed.pieces == [(24000, 36000)]
    assert panel.play_action.text() == "Pause" and panel.stop_action.isEnabled()

    panel.play_action.trigger()
    assert player.paused and panel.play_action.text() == "Play"
    panel.play_action.trigger()
    assert not player.paused

    seen = []
    deadline = time.monotonic() + 10
    while player.active and time.monotonic() < deadline:
        app.processEvents()
        seen.append(view.playhead)
        time.sleep(0.005)
    assert not player.active
    places = [frame for frame in seen if frame is not None]
    assert places == sorted(places)
    assert 24000 <= places[0] and places[-1] <= 36000 and places[-1] > 30000
    assert view.playhead is None
    assert panel.play_action.text() == "Play" and not panel.stop_action.isEnabled()

    # Selected frequencies are what is heard, louder and slower if so set.
    view.select(24000, 36000, 2000, 4000)
    panel.play_gain.setValue(20)
    panel.play_speed.setCurrentIndex(panel.play_speed.findData(0.5))
    panel.toggle_play()
    feed = player.feed
    assert feed.band == (2000, 4000) and feed.gain == 20
    assert feed.length * feed.ratio == pytest.approx(12000, abs=3)
    assert player._rate * feed.ratio == pytest.approx(24000)  # frames a second
    panel.play_filtered.setChecked(False)
    panel.play_gain.setValue(0)
    assert feed.band is None and feed.gain == 0  # while it plays
    panel.play_filtered.setChecked(True)
    assert feed.band == (2000, 4000)
    player.stop()
    view.select(24000, 36000)  # of all frequencies: nothing to filter
    panel.toggle_play()
    assert player.feed.band is None
    player.stop()
    panel.play_speed.setCurrentIndex(panel.play_speed.findData(1.0))

    # Without a selection it is from the view on, and the view goes along.
    view.clear_selection()
    view.set_view(24000, 36000)
    panel.toggle_play()
    assert player.feed.pieces == [(24000, 96000)]
    deadline = time.monotonic() + 10
    while view.start < 48000 and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert (view.start, view.stop) == (48000, 60000)  # two pages on
    assert view.start <= view.playhead < view.stop
    # Not for who looks elsewhere; and Stop ends it.
    view.set_view(0, 12000)
    deadline = time.monotonic() + 0.4
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert player.active and (view.start, view.stop) == (0, 12000)
    panel.stop_action.trigger()
    assert not player.active and view.playhead is None
    window.panel.show_message("")
    assert not panel.play_action.isEnabled()


def test_zooming_and_moving_stay_within_the_recording(window):
    view = window.panel.view
    view.zoom(0.5, at=0.0)
    assert (view.start, view.stop) == (0.0, 48000.0)
    view.pan(0.5)
    assert (view.start, view.stop) == (24000.0, 72000.0)
    view.pan(5)
    assert (view.start, view.stop) == (48000.0, 96000.0)
    view.zoom(1e-9)
    assert view.stop - view.start == _MIN_SPAN * view.scan.width
    assert view.finish()
    assert view._picture.start == view.start
    view.zoom(1e12)
    assert (view.start, view.stop) == (0.0, 96000.0)
    view.show_all()
    assert view.finish()


def test_a_file_that_cannot_be_opened_is_explained(app, tmp_path):
    broken = tmp_path / "broken.wav"
    broken.write_bytes(b"not audio at all")
    window = BrowserWindow(broken)
    assert window.panel.currentIndex() == 0
    assert "Could not open" in window.panel.message.text()
    assert window.panel.sound is None


def test_clock_labels():
    assert _clock(3723.5, 3600) == "1:02"
    assert _clock(3723.5, 5) == "1:02:03"
    assert _clock(3723.5, 0.1) == "1:02:03.500"


def test_what_is_selected_is_saved_to_a_new_file(window, app, wav, tmp_path):
    panel, view = window.panel, window.panel.view
    assert not panel.save_action.isEnabled()  # nothing is selected
    assert not panel.save_selection(tmp_path / "none.wav")
    view.select(24000.4, 35999.2, 2000, 4000)
    assert panel.save_action.isEnabled()
    heard = []
    panel.saved.connect(heard.append)
    target = tmp_path / "part.wav"
    assert panel.save_selection(target)
    assert not panel.save_action.isEnabled()  # one at a time
    assert panel.finish_saving()
    assert heard == [target] and panel.save_action.isEnabled()
    # The whole frames that the selection touches, of all channels and all
    # frequencies; and when it began.
    with open_sound(target) as part, open_sound(wav) as whole:
        assert (part.nframes, part.nchannels) == (12000, 2)
        assert (part.read_frames() == whole.read_frames(24000, 12000)).all()
        assert part.start_datetime == whole.datetime_at(24000)
    assert panel.status.text().startswith("Saved 0:00:00.250 to part.wav · ")
    view.select(0, 100)  # said of what was selected then
    assert "Saved" not in panel.status.text()

    # What goes wrong is said, and leaves nothing.
    said = []
    warn = QMessageBox.warning
    QMessageBox.warning = lambda *args: said.append(args[2])
    try:
        assert panel.save_selection(target)  # it exists
        assert not panel.finish_saving()
    finally:
        QMessageBox.warning = warn
    assert len(said) == 1 and "already exists" in said[0]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["part.wav", "rec.wav"]
    assert panel.save_selection(target, overwrite=True) and panel.finish_saving()
    with open_sound(target) as part:
        assert part.nframes == 100


def test_explorer_lists_what_the_browser_saves(app, wav):
    window = ExplorerWindow(wav)
    browser = window.browser
    assert browser.view.finish()
    browser.view.select(1000, 2000)
    assert browser.save_selection(wav.with_name("part.wav"))
    assert browser.finish_saving()
    names = []
    iterator = QTreeWidgetItemIterator(window.tree)
    while (item := iterator.value()) is not None:
        names.append(item.text(0))
        iterator += 1
    assert "part.wav" in names
    # And goes on showing what it showed.
    assert browser.path == wav and browser.view.selection is not None
    assert [p.name for p in window.selected_paths()] == ["rec.wav"]
    window.close()


def test_explorer_browses_what_is_selected_when_looked_at(app, wav):
    window = ExplorerWindow(wav)
    assert window.tabs.currentIndex() == _BROWSER_TAB == 0  # it is in front
    assert window.browser.path == wav
    assert window.info.info is None  # and the others wait
    window.tabs.setCurrentIndex(_INFO_TAB)
    window.tree.clearSelection()
    window.select_path(wav)
    assert window.browser.sound is None
    window.tabs.setCurrentIndex(_BROWSER_TAB)
    assert window.browser.path == wav
    assert window.browser.view.finish()
    assert window.browser.view._picture is not None
    window.tree.clearSelection()
    assert window.browser.sound is None
    assert "Select an audio file" in window.browser.message.text()
    window.close()


# --- a Sound that is given, and browse() ----------------------------------


class _CountsClosing:
    """Wraps the ``close`` of a Sound to tell whether it was called."""

    def __init__(self, sound):
        self.closed = 0
        self._close = sound.close
        sound.close = self._closed

    def _closed(self):
        self.closed += 1
        self._close()


def test_a_sound_that_is_given_is_shown_and_left_open(app, wav):
    with open_sound(wav) as sound:
        closing = _CountsClosing(sound)
        window = BrowserWindow(sound)
        panel = window.panel
        assert panel.sound is sound and panel.path is None
        assert window.windowTitle().startswith("rec.wav")
        assert panel.view.finish()
        assert panel.view._picture is not None
        # What measures and what saves read from it too.
        panel.view.select(1000, 2000)
        assert panel.info.finish()
        assert "Peak frequency" in panel.info.text()
        target = wav.with_name("part.wav")
        assert panel.save_selection(target)
        assert panel.finish_saving()
        with open_sound(target) as part:
            assert part.nframes == 1000
            assert (part.read_frames(0, 1000) == sound.read_frames(1000, 1000)).all()
        window.close()
        assert closing.closed == 0
        assert sound.read_frames(0, 10).shape[0] == 10  # still open


def test_a_sound_of_several_files_is_browsed(app, make_wav):
    from sound import AudioFile, SegmentedSound

    a = make_wav("a.wav", ramp(48000, 1))
    b = make_wav("b.wav", ramp(48000, 1))
    sound = SegmentedSound([AudioFile(a), AudioFile(b)])
    window = BrowserWindow(sound, title="two files")
    assert window.windowTitle().startswith("two files")
    assert window.panel.view.finish()
    assert window.panel.view.stop == sound.nframes
    assert window.panel.source.save_stem.name == "sound"  # it has no file
    window.close()
    sound.close()


def test_browse_returns_the_window_or_waits_for_it(app, wav):
    from PySide6.QtCore import QTimer

    import soundexplorer
    from soundexplorer import browser

    with open_sound(wav) as sound:
        window = soundexplorer.browse(sound, block=False)
        assert window in browser._open_windows and window.isVisible()
        assert sound.browse(block=False).panel.sound is sound  # the method too
        for other in list(browser._open_windows):
            other.close()
        assert not browser._open_windows

        # Waiting ends when the window is closed.
        QTimer.singleShot(50, lambda: next(iter(browser._open_windows)).close())
        assert soundexplorer.browse(wav, block=True) is None
        assert not browser._open_windows

    with pytest.raises(FileNotFoundError):
        soundexplorer.browse(wav.with_name("absent.wav"), block=False)


def test_browse_says_so_without_a_display(wav, monkeypatch):
    from soundexplorer import browser

    monkeypatch.setattr(browser.QApplication, "instance", lambda: None)
    monkeypatch.setattr(browser.sys, "platform", "linux")
    for name in ("QT_QPA_PLATFORM", "DISPLAY", "WAYLAND_DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="no display"):
        browser.browse(wav)


def test_a_sound_that_is_given_is_played_and_left_open(app, wav):
    if QMediaDevices.defaultAudioOutput().isNull():
        pytest.skip("no audio output")
    with open_sound(wav) as sound:
        closing = _CountsClosing(sound)
        window = BrowserWindow(sound)
        panel, view, player = window.panel, window.panel.view, window.panel.player
        player.volume = 0.0  # nobody needs to hear the tests
        assert panel.play_action.isEnabled()
        view.select(24000, 36000)  # a quarter of a second
        panel.toggle_play()
        assert player.active, player.error
        # It is read from the sound itself, not from one opened for playing.
        assert player.feed.sound is sound and panel._play_sound is sound
        assert player.feed.pieces == [(24000, 36000)]

        seen = []
        deadline = time.monotonic() + 10
        while player.active and time.monotonic() < deadline:
            app.processEvents()
            seen.append(view.playhead)
            time.sleep(0.005)
        assert not player.active and not player.error
        places = [frame for frame in seen if frame is not None]
        assert places and 24000 <= places[0] and places[-1] > 30000

        # Stopped halfway by closing the window: the sound is still not closed.
        panel.toggle_play()
        assert player.active, player.error
        window.close()
        assert not player.active and panel._play_sound is None
        assert closing.closed == 0
        assert sound.read_frames(0, 10).shape[0] == 10


# --- guides at the pointer --------------------------------------------------


def move_pointer(view, x, y):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent

    view.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(x, y),
            view.mapToGlobal(QPointF(x, y)),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )


def test_guides_say_frequency_and_level_at_the_pointer(window, app):
    panel, view = window.panel, window.panel.view
    plot = view._plot_rect()
    x, y = plot.center().x(), view._y_of(3000)
    assert not view.settings.guides
    move_pointer(view, x, y)
    assert view._guides() is None
    without = window.grab().toImage()

    panel.guides.setChecked(True)
    assert view.settings.guides
    # The left channel is a sine of 3 kHz at 16000 of 32768.
    tone = 20 * np.log10(16000 / 32768)
    at_x, at_y, lane, box, text = view._guides()
    assert (at_x, at_y, lane) == (x, y, 0)
    assert text == f"3.00 kHz · {tone:.1f} dB" == "3.00 kHz · -6.2 dB"
    assert plot.contains(box)
    assert view.level_at(48000, 3000, 0) == pytest.approx(tone, abs=0.05)
    assert view.level_at(48000, 12000, 0) < -60  # where there is no sound
    assert view.level_at(48000, 12000, 1) is None  # a channel that is not shown
    assert view.level_at(96001, 3000, 0) is None  # after the end
    app.processEvents()
    assert window.grab().toImage() != without

    # Near the right and the top there is still room for what is written.
    move_pointer(view, plot.right() - 2, plot.top() + 2)
    assert plot.contains(view._guides()[3])
    # Not in the oscillogram, and not when the pointer is gone.
    move_pointer(view, x, view._wave_rect().center().y())
    assert view._guides() is None
    move_pointer(view, x, y)
    view.leaveEvent(None)
    assert view._guides() is None


def test_guides_go_through_all_channels_and_measure_the_one_pointed_in(window, app):
    panel, view = window.panel, window.panel.view
    panel.show_channels([0, 1])
    assert view.finish()
    panel.guides.setChecked(True)
    x = view._plot_rect(1).center().x()
    move_pointer(view, x, view._y_of(12000, 1))  # the right channel: 12 kHz
    _, _, lane, _, text = view._guides()
    assert lane == 1 and text == "12.00 kHz · -6.2 dB"
    move_pointer(view, x, view._y_of(12000, 0))
    assert float(view._guides()[4].split(" · ")[1].removesuffix(" dB")) < -60


def test_guides_give_a_calibrated_level_for_a_channel_with_scale_and_unit(app, wav):
    from sound import Channel, write_sidecar

    # A full-scale sample is 2 Pa on the left; the right says nothing.
    sidecar = write_sidecar(wav, channels=[Channel("mic", 2.0, "Pa"), "other"])
    window = BrowserWindow(sidecar)
    panel, view = window.panel, window.panel.view
    window.show()
    panel.show_channels([0, 1])
    assert view.finish()
    panel.guides.setChecked(True)

    # A sine of 16000/32768 of 2 Pa: 0.977 Pa, 0.691 Pa RMS, 90.8 dB SPL.
    spl = 20 * np.log10(16000 / 32768 * 2 / np.sqrt(2) / 20e-6)
    calibration = view.calibration(0)
    assert calibration.reference == "20 µPa"
    assert view.level_at(48000, 3000, 0) + calibration.offset == pytest.approx(
        spl, abs=0.05
    )
    x = view._plot_rect(0).center().x()
    move_pointer(view, x, view._y_of(3000, 0))
    assert view._guides()[4] == f"3.00 kHz · {spl:.1f} dB re 20 µPa"
    assert view._guides()[4] == "3.00 kHz · 90.8 dB re 20 µPa"
    # The channel that says nothing is relative to full scale, as before.
    assert view.calibration(1) is None
    move_pointer(view, x, view._y_of(12000, 1))
    assert view._guides()[4] == "12.00 kHz · -6.2 dB"
    window.close()


def test_calibration_is_relative_to_one_of_any_other_unit(app, wav):
    from sound import Channel, write_sidecar

    sidecar = write_sidecar(
        wav, channels=[Channel("hydrophone", 2e6, "µPa"), Channel("x", 3.0, None)]
    )
    window = BrowserWindow(sidecar)
    view = window.panel.view
    calibration = view.calibration(0)
    assert calibration.reference == "1 µPa"
    assert calibration.offset == pytest.approx(20 * np.log10(2e6 / np.sqrt(2)))
    assert view.calibration(1) is None  # a scale of nothing that is named
    assert view.calibration(7) is None
    window.close()


def top_colour(view, channel):
    """Which of the 256 colours is the highest in the picture of ``channel``."""
    from soundexplorer.browser import _COLORMAPS

    colors = _COLORMAPS[view.settings.colormap].colors
    index = {int(c): i for i, c in enumerate(colors)}
    return max(index[int(c)] for c in np.unique(view._pictures[channel].pixels))


@pytest.fixture
def calibrated(app, wav):
    """Both channels hold a sine as large; the second mic is 20 dB less sensitive."""
    from sound import Channel, write_sidecar

    sidecar = write_sidecar(
        wav, channels=[Channel("near", 0.2, "Pa"), Channel("far", 2.0, "Pa")]
    )
    window = BrowserWindow(sidecar)
    window.show()
    window.panel.show_channels([0, 1])
    assert window.panel.view.finish()
    yield window
    window.close()


def test_colours_and_oscillograms_are_to_the_scale_of_what_was_measured(calibrated):
    panel, view = calibrated.panel, calibrated.panel.view
    # Following the view: the highest colour is the highest level measured,
    # which is in the second channel; the first is 20 dB of 70 below it.
    assert top_colour(view, 1) == 255
    assert top_colour(view, 0) == pytest.approx(255 * 50 / 70, abs=2)
    # The oscillograms too: the first is drawn a tenth as high.
    assert view._pictures[1].amplitude == pytest.approx(16000 / 32768, rel=1e-3)
    assert view._pictures[0].amplitude == pytest.approx(160000 / 32768, rel=1e-3)
    assert view._wave_label(0) == view._wave_label(1) == "0.98 Pa"

    # Fixed: from 0 to 100 dB re 20 µPa; the sines are 70.8 and 90.8 dB.
    panel.auto_levels.setCurrentIndex(panel.auto_levels.findData(False))
    assert view.settings.db_high_calibrated == 100
    assert top_colour(view, 0) == pytest.approx(255 * 0.708, abs=2)
    assert top_colour(view, 1) == pytest.approx(255 * 0.908, abs=2)
    form = panel._levels_form
    assert form.isRowVisible(panel.db_high_calibrated)
    assert not form.isRowVisible(panel.db_high)  # no channel is without
    panel.db_high_calibrated.setValue(70)
    assert top_colour(view, 0) == top_colour(view, 1) == 255
    assert panel.db_low_calibrated.maximum() == 65


def test_a_channel_without_calibration_keeps_its_own_scale(app, wav):
    from sound import Channel, write_sidecar

    sidecar = write_sidecar(wav, channels=[Channel("mic", 2.0, "Pa"), "other"])
    window = BrowserWindow(sidecar)
    window.show()
    panel, view = window.panel, window.panel.view
    panel.show_channels([0, 1])
    assert view.finish()
    assert top_colour(view, 0) == top_colour(view, 1) == 255  # each its own
    assert (view._wave_label(0), view._wave_label(1)) == ("0.98 Pa", "-6 dB")
    panel.auto_levels.setCurrentIndex(panel.auto_levels.findData(False))
    form = panel._levels_form
    assert form.isRowVisible(panel.db_high) and form.isRowVisible(
        panel.db_high_calibrated
    )
    window.close()
    # A recording that says nothing is shown as it always was.
    sidecar.unlink()  # or the file would be opened with what it says
    window = BrowserWindow(wav)
    panel, form = window.panel, window.panel._levels_form
    panel.auto_levels.setCurrentIndex(panel.auto_levels.findData(False))
    assert form.isRowVisible(panel.db_high)
    assert not form.isRowVisible(panel.db_high_calibrated)
    window.close()


def test_selection_measurements_are_of_what_was_measured(calibrated):
    panel, view = calibrated.panel, calibrated.panel.view
    view.select(0, 96000)
    assert panel.info.finish()
    near, far = panel.info.text().splitlines()[1:]
    assert near.startswith("near: Peak frequency 3.00 kHz · level 70.8 dB re 20 µPa")
    assert near.endswith("largest sample 0.0977 Pa")
    assert "level 90.8 dB re 20 µPa" in far and far.endswith("largest sample 0.977 Pa")


def test_a_long_calibrated_amount_is_not_cut_off_beside_the_oscillogram(app, wav):
    from sound import Channel, write_sidecar

    sidecar = write_sidecar(wav, channels=[Channel("hydrophone", 2e6, "µPa"), "x"])
    window = BrowserWindow(sidecar)
    window.show()
    view = window.panel.view
    assert view.finish()
    label, picture = view._wave_label(0), view._pictures[0]
    assert label == "9.8e+05 µPa"
    room = 52 - 8
    assert view.fontMetrics().horizontalAdvance(label) > room
    # On two lines where the strip is high enough, or else in decibels.
    assert view._fitted_wave_label(label, picture, 60) == "9.8e+05\nµPa"
    assert view._fitted_wave_label(label, picture, 16) == "-6 dB"
    assert view._fitted_wave_label("0.98 Pa", picture, 16) == "0.98 Pa"
    window.close()


# --- annotations -------------------------------------------------------------


def test_a_selection_is_kept_as_an_annotation_beside_the_recording(window, wav, app):
    from sound import Annotation, read_annotations

    panel, view = window.panel, window.panel.view
    file = wav.with_name("rec.annot.json")
    assert panel.annotations_file == file and not file.exists()
    assert not panel.annotate_action.isEnabled()  # nothing is selected
    before = window.grab().toImage()

    view.select(24000.4, 35999.2, 2000, 4000)
    assert panel.annotate_action.isEnabled()
    assert panel.annotate(" song ", "a note")
    view.select(1000, 2000)  # of all frequencies, and earlier
    assert panel.annotate("tick")
    assert (
        read_annotations(file)
        == panel.annotations
        == [
            Annotation(1000, 2000, label="tick"),
            Annotation(
                24000, 36000, 2000 / 48000, 4000 / 48000, None, "song", "a note"
            ),
        ]
    )
    assert view.annotations == tuple(panel.annotations)

    # They are drawn, unless the settings say not to.
    view.clear_selection()
    app.processEvents()
    drawn = window.grab().toImage()
    assert drawn != before
    panel.annotations_shown.setChecked(False)
    app.processEvents()
    assert not view.settings.annotations and window.grab().toImage() == before
    assert view.annotation_at(view._x_of(30000), view._y_of(3000)) is None
    panel.annotations_shown.setChecked(True)

    # Pointed at: the song between its frequencies, the tick at any.
    assert view.annotation_at(view._x_of(30000), view._y_of(3000)) == 1
    assert view.annotation_at(view._x_of(30000), view._y_of(10000)) is None
    assert view.annotation_at(view._x_of(1500), view._y_of(10000)) == 0
    panel.select_annotation(1)
    assert view.selection == Selection(24000, 36000, 2000, 4000)
    panel.select_annotation(0)
    assert view.selection == Selection(1000, 2000, 0, 24000)
    assert panel.remove_annotation(0) and not panel.remove_annotation(5)
    assert [a.label for a in read_annotations(file)] == ["song"]


def test_annotations_are_shown_when_a_recording_is_opened(app, wav):
    from sound import Annotation, write_annotations

    file = wav.with_name("rec.annot.json")
    write_annotations(file, [Annotation(100, 200, label="a", channel=1)])
    window = BrowserWindow(wav)
    window.show()
    panel, view = window.panel, window.panel.view
    assert [a.label for a in panel.annotations] == ["a"]
    # Of the second channel only: not drawn in the first.
    assert view.annotation_at(view._x_of(150), view._y_of(5000)) is None
    panel.show_channels([0, 1])
    assert view.annotation_at(view._x_of(150), view._y_of(5000, 1)) == 0
    assert view.annotation_at(view._x_of(150), view._y_of(5000, 0)) is None
    panel.show_message("gone")
    assert panel.annotations == [] and panel.annotations_file is None
    window.close()


def test_annotations_that_cannot_be_read_are_not_written_over(app, wav):
    file = wav.with_name("rec.annot.json")
    broken = (
        '{"format": "sound-annotations", "version": 1,\n'
        ' "annotations": [{"start_frame": 5, "stop_frame": 2}]}\n'
    )
    file.write_text(broken, encoding="utf-8")
    window = BrowserWindow(wav)
    window.show()
    panel = window.panel
    assert panel.view.finish()
    assert "Annotations cannot be read" in panel.status.text()
    assert "annotation 1" in panel.status.text()
    panel.view.select(1000, 2000)
    assert not panel.annotate_action.isEnabled() and not panel.annotate("x")
    assert file.read_text(encoding="utf-8") == broken
    window.close()


def test_the_dialog_offers_the_labels_used_before(window, app, monkeypatch):
    from soundexplorer import browser

    panel, view = window.panel, window.panel.view
    view.select(1000, 2000)
    panel.annotate("song")
    panel.annotate("call")
    seen = {}

    def accept(dialog):
        label = dialog.findChild(browser.QComboBox)
        seen["offered"] = [label.itemText(i) for i in range(label.count())]
        label.setCurrentText("alarm")
        return browser.QDialog.DialogCode.Accepted

    monkeypatch.setattr(browser.QDialog, "exec", accept)
    view.select(3000, 4000)
    panel.annotate_action.trigger()
    assert set(seen["offered"]) == {"song", "call"}
    assert [a.label for a in panel.annotations] == ["song", "call", "alarm"]


def test_label_and_note_of_an_annotation_are_edited(app, wav, monkeypatch):
    from sound import Annotation, read_annotations, write_annotations
    from soundexplorer import browser

    file = wav.with_name("rec.annot.json")
    write_annotations(
        file,
        [
            Annotation(
                100, 200, 0.1, 0.2, 1, "song", "first", {"species": "Parus major"}
            ),
            Annotation(300, 400, label="call"),
        ],
    )
    window = BrowserWindow(wav)
    panel = window.panel
    assert panel.edit_annotation(0, " alarm ", "second") and not panel.edit_annotation(
        9, "x", ""
    )
    edited, other = read_annotations(file)
    assert edited == Annotation(100, 200, 0.1, 0.2, 1, "alarm", "second")
    assert edited.extra == {"species": "Parus major"} and other.label == "call"

    # The dialog starts from what it is, and offers the other labels.
    seen = {}

    def accept(dialog):
        label = dialog.findChild(browser.QComboBox)
        seen.update(title=dialog.windowTitle(), label=label.currentText())
        seen["offered"] = {label.itemText(i) for i in range(label.count())}
        label.setCurrentText("song")
        return seen.get("answer", browser.QDialog.DialogCode.Accepted)

    monkeypatch.setattr(browser.QDialog, "exec", accept)
    panel.choose_edit(0)
    assert seen["title"] == "Edit annotation" and seen["label"] == "alarm"
    assert seen["offered"] == {"alarm", "call"}
    assert [a.label for a in read_annotations(file)] == ["song", "call"]
    assert read_annotations(file)[0].note == "second"
    # Cancelled: nothing is written.
    seen["answer"] = browser.QDialog.DialogCode.Rejected
    write_annotations(file, panel.annotations)
    stamp = file.stat().st_mtime_ns
    panel.choose_edit(1)
    assert file.stat().st_mtime_ns == stamp and panel.annotations[1].label == "call"
    window.close()


def test_annotations_are_exported_for_raven(window, wav, monkeypatch):
    from soundexplorer import browser

    panel, view = window.panel, window.panel.view
    assert not panel.raven_action.isEnabled()  # there are none yet
    view.select(24000, 36000, 3000, 6000)
    panel.annotate("song", "a note")
    assert panel.raven_action.isEnabled()
    asked = {}

    def where(parent, title, suggestion, *rest):
        asked["suggestion"] = suggestion
        return suggestion, ""

    monkeypatch.setattr(browser.QFileDialog, "getSaveFileName", where)
    panel.raven_action.trigger()
    target = wav.with_name("rec.Table.1.selections.txt")
    assert asked["suggestion"] == str(target)
    header, row = (line.split("\t") for line in target.read_text("utf-8").splitlines())
    assert header[:3] == ["Selection", "View", "Channel"]
    assert row[:9] == [
        "1",
        "Spectrogram 1",
        "1",
        "0.500000000",
        "0.750000000",
        "3000.000",
        "6000.000",
        "song",
        "a note",
    ]
    assert "Exported 1 annotation to rec.Table.1.selections.txt" in panel.status.text()


# --- annotations made elsewhere, and what tools get of the panel -------------


def _structured(wav):
    """A song with two syllables, as a program that knows levels writes them."""
    from sound import Annotation, write_annotations

    settings = {"threshold_db": 9.0, "hop": 32}
    annotations = [
        Annotation(10000, 30000, 0.04, 0.1, id="s1", level="song", label="1"),
        Annotation(
            12000,
            15000,
            0.05,
            0.08,
            id="y1",
            level="syllable",
            parent="s1",
            label="A",
            flags="shifted overlapped",
            edges="snap",
            snap=settings,
            note="clear",
        ),
        Annotation(20000, 23000, 0.05, 0.08, id="y2", level="syllable", parent="s1"),
        Annotation(40000, 42000, id="n1", level="noise"),
    ]
    file = wav.with_name("rec.annot.json")
    write_annotations(file, annotations, snap=settings, extra={"made_by": "lab"})
    return file, annotations, settings


def test_levels_and_parts_are_shown_as_the_annotations_say(app, wav):
    file, annotations, _ = _structured(wav)
    window = BrowserWindow(wav)
    window.show()
    view = window.panel.view
    # What others are parts of is a span, whatever its level is called.
    assert [view._is_span(a) for a in view.annotations] == [True, False, False, False]
    assert view.describe_annotation(0) == "song “1” · 2 parts"
    assert view.describe_annotation(1) == (
        "syllable “A” · part of song “1” · overlapped, shifted · clear"
    )
    assert view.describe_annotation(2) == "syllable · part of song “1”"
    assert view.describe_annotation(3) == "noise"
    assert view.describe_annotation(9) == ""
    # One whose whole has been taken away says so, and is drawn as before.
    window.panel.remove_annotation(0)
    assert "part of one that is gone" in view.describe_annotation(0)
    assert not any(view._is_span(a) for a in view.annotations)
    # Pointing at one says what it is.
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QToolTip

    at = QPoint(round(view._x_of(21000)), round(view._y_of(3000)))
    help_event = QHelpEvent(QEvent.Type.ToolTip, at, view.mapToGlobal(at))
    assert view.event(help_event) and help_event.isAccepted()
    assert QToolTip.text() == view.describe_annotation(1)
    nowhere = QPoint(round(view._x_of(46000)), round(view._y_of(3000)))
    help_event = QHelpEvent(QEvent.Type.ToolTip, nowhere, view.mapToGlobal(nowhere))
    assert view.event(help_event) and not help_event.isAccepted()
    # A program that knows the levels can say how they are drawn.
    assert window.panel.undo()
    view.set_levels(span={"noise"})
    assert [view._is_span(a) for a in view.annotations] == [True, False, False, True]
    window.close()


def test_what_another_program_keeps_in_the_file_stays_there(app, wav):
    """Annotating in the browser leaves settings and structure as they were."""
    import json

    from sound import read_annotation_file

    file, annotations, settings = _structured(wav)
    window = BrowserWindow(wav)
    panel = window.panel
    assert panel.annotation_settings == settings
    panel.view.select(1000, 2000)
    assert panel.annotate("tick")
    assert panel.edit_annotation(2, "B", "relabelled")
    read = read_annotation_file(file)
    assert read.snap == settings and read.extra == {"made_by": "lab"}
    assert json.loads(file.read_text())["snap"] == settings
    kept = {a.id: a for a in read.annotations}
    assert kept["y1"] == dataclasses.replace(
        annotations[1], label="B", note="relabelled"
    )
    assert kept["y1"].snap == settings and kept["y1"].parent == "s1"
    assert kept["s1"] == annotations[0] and kept[""].label == "tick"
    window.close()


def test_settings_of_a_tool_are_kept_in_the_annotations_file(app, wav, monkeypatch):
    from sound import Annotation, read_annotation_file, write_annotations

    file = wav.with_name("rec.annot.json")
    window = BrowserWindow(wav)
    panel = window.panel
    told = []
    panel.annotation_settings_changed.connect(lambda: told.append(1))
    assert panel.annotation_settings is None
    given = {"hop": 32}
    assert panel.set_annotation_settings(given)
    given["hop"] = 64  # what was given is not what is kept
    assert panel.annotation_settings == {"hop": 32} and told == [1]
    assert read_annotation_file(file).snap == {"hop": 32}
    # Not a change that is undone; written back with the annotations.
    assert not panel.undo()
    assert panel.store_annotations([Annotation(0, 10)])
    assert read_annotation_file(file).snap == {"hop": 32}
    assert panel.set_annotation_settings(None)
    assert read_annotation_file(file).snap is None
    # What JSON does not hold is not written, and not kept.
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warned.append(a[2]))
    assert not panel.set_annotation_settings({"hop": {1, 2}})
    assert warned and panel.annotation_settings is None
    window.close()

    # A tool that cannot work with a file has it left alone.
    write_annotations(file, [Annotation(0, 10)], snap={"loud": 3})
    text = file.read_text()
    window = BrowserWindow(wav)
    panel = window.panel
    assert len(panel.annotations) == 1 and not panel.annotations_error
    panel.refuse_annotations("not mine")
    assert panel.annotations == [] and panel.view.annotations == ()
    assert "Annotations cannot be read: not mine" in panel.status.text()
    assert not panel.store_annotations([Annotation(0, 5)])
    assert not panel.set_annotation_settings({"hop": 32})
    panel.view.select(1000, 2000)
    assert not panel.annotate_action.isEnabled()
    assert file.read_text() == text
    window.close()


def test_a_tool_has_room_in_the_panel(app, wav, tmp_path):
    from PySide6.QtWidgets import QGroupBox, QLabel

    window = BrowserWindow(wav)
    window.show()
    panel = window.panel
    said = ["marking"]
    panel.add_status(lambda: said[0])
    assert panel.status.text().startswith("marking · ")
    said[0] = ""
    panel.refresh_status()
    assert not panel.status.text().startswith("marking") and "·  ·" not in (
        panel.status.text()
    )
    strip, box = QLabel("exemplars"), QGroupBox("A tool with a rather long name")
    box.setMinimumWidth(panel.settings_panel.minimumWidth() + 80)
    panel.add_below_view(strip)
    panel.add_settings(box)
    panel.settings_action.setChecked(True)
    app.processEvents()
    assert strip.isVisible() and box.isVisible()
    assert panel.splitter.geometry().bottom() < strip.geometry().top()
    assert strip.geometry().bottom() <= panel.status.geometry().top()
    assert panel.settings_panel.minimumWidth() >= box.minimumWidth()
    # What lasts between sessions is the tool's to use, and it is told when.
    told = []
    panel.restored.connect(lambda: told.append(panel.store))
    panel.settings_changed.connect(lambda: told.append("settings"))
    assert panel.store is None
    store = QSettings(str(tmp_path / "browser.ini"), QSettings.Format.IniFormat)
    panel.restore(store)
    assert told[-1] is store and panel.store is store
    panel.db_range.setValue(panel.db_range.value() + 5)
    assert told[-1] == "settings"
    assert colormap_colors(panel.view.settings.colormap).shape == (256,)
    window.close()


def test_options_are_taken_out_of_the_command(app):
    assert take_options(["b", "--variant", "hanna", "rec.wav"]) == (
        ["b", "rec.wav"],
        {"variant": "hanna"},
    )
    assert take_options(["b", "--variant=x", "--other", "y"]) == (
        ["b", "--other", "y"],
        {"variant": "x"},
    )
    assert take_options(["b", "--variant"]) == (["b", "--variant"], {})
    # The browser alone has no annotation mode: that is the lab's.
    window = BrowserWindow()
    assert not hasattr(window.panel, "annotator")
    assert [a.text() for a in window.annotate_menu.actions() if a.text()] == [
        "&Annotate selection…",
        "Export annotations for &Raven…",
        "&Undo",
        "&Redo",
    ]
    window.close()
