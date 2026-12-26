"""Reordering a full playlist should reuse icons without hiding crop edits."""
from dataclasses import replace
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

import media
import thumbs


def frame(color):
    image = QImage(320, 180, QImage.Format_RGB32)
    image.fill(color)
    with QPainter(image) as painter:
        painter.fillRect(101, 22, 62, 80, Qt.yellow)
    return image


def pixels(icon):
    image = icon.pixmap(QSize(114, 114), 1.0).toImage()
    assert image.size() == QSize(114, 114)
    return bytes(image.constBits())


def run():
    window = QWidget()
    strip = thumbs.Filmstrip(window)
    items = []
    for index in range(24):
        clip = media.Clip(Path("sample.mp4"), 640, 360, True, 5, b"", str(index))
        strip.put(strip.key(clip), frame(Qt.blue))
        items.append(SimpleNamespace(clip=clip, view=media.View(100 + index)))

    paint = thumbs.thumb_icon
    with patch.object(thumbs, "thumb_icon", wraps=paint) as render:
        initial = [pixels(strip.icon(item)) for item in items]
        assert render.call_count == 24
        assert [pixels(strip.icon(it)) for it in reversed(items)] == initial[::-1]
        assert render.call_count == 24

        # The requested in-point is initially represented by the source poster.
        item = items[0]
        item.clip = replace(item.clip, start=1.5)
        assert pixels(strip.icon(item)) == initial[0]
        assert render.call_count == 24
        image = frame(Qt.red)
        strip.put(strip.key(item.clip), image)
        after = pixels(strip.icon(item))
        assert after != initial[0] and after == pixels(paint(item.clip, item.view, image))
        assert render.call_count == 25

        original = replace(item.view)
        for changes in (dict(x=40), dict(angle=180), dict(zoom=130),
                        dict(fit=True), dict(y=999, angle=90)):
            item.view = replace(original, **changes)
            previous = replace(item.view)
            icon = strip.icon(item)
            assert pixels(icon) == pixels(paint(item.clip, previous, image))
            assert item.view == previous
        item.view = original
        assert pixels(strip.icon(item)) == after
        assert render.call_count == 30

        image.fill(Qt.green)
        assert pixels(strip.icon(item)) != after
        assert render.call_count == 31
        for zoom in range(101, 201):
            item.view.zoom = zoom
            strip.icon(item)
        assert len(strip.icons) == strip.LIMIT
        assert pixels(strip.icon(items[1])) == initial[1]
        assert len(strip.icons) == strip.LIMIT
        print("PASS reorder, poster replacement, crop, undo, frame changes and eviction")


if __name__ == "__main__":
    app = QApplication([])
    run()
