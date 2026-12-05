"""Стильная всплывающая подсказка дока."""

from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget


class DockTooltip(QWidget):
    """Небольшое скруглённое окно-подсказка с названием приложения."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._text = ""
        self._colors = {"bg1": (28, 30, 36, 245), "border": (255, 255, 255, 40), "text": (240, 242, 246)}

    def show_text(self, text: str, colors: dict) -> None:
        self._text = text
        self._colors = colors
        font = QFont()
        font.setFamilies(["Segoe UI", "Inter", "system-ui"])
        font.setPointSizeF(9.5)
        self._font = font
        metrics = QFontMetrics(font)
        width = metrics.horizontalAdvance(text) + 24
        height = metrics.height() + 14
        self.resize(max(40, width), height)
        self.update()
        self.show()
        self.raise_()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 8, 8)
        painter.fillPath(path, QColor(*self._colors["bg1"]))
        painter.setPen(QPen(QColor(*self._colors["border"]), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.setPen(QColor(*self._colors["text"]))
        painter.setFont(self._font)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._text)
