"""Элементы дока: иконка с zoom-анимацией, перетаскиванием и подложка."""

from __future__ import annotations

from PyQt6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QRectF,
    Qt,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import QWidget

THEMES: dict[str, dict] = {
    "dark": {
        "bg1": (34, 37, 44, 212),
        "bg2": (22, 24, 30, 202),
        "border": (255, 255, 255, 38),
        "text": (236, 239, 244),
        "muted": (150, 158, 170),
        "hover": (255, 255, 255, 26),
        "accent": (92, 152, 255),
    },
    "light": {
        "bg1": (255, 255, 255, 228),
        "bg2": (243, 245, 250, 216),
        "border": (0, 0, 0, 30),
        "text": (28, 31, 38),
        "muted": (110, 118, 130),
        "hover": (0, 0, 0, 18),
        "accent": (40, 110, 220),
    },
}

SHADOW_MARGIN = 0
PANEL_RADIUS = 20
PANEL_PADDING = 10
ITEM_SPACING = 4
BASE_PADDING = 16


class DockItem(QWidget):
    """Иконка на доке с плавным увеличением и перетаскиванием."""

    clicked = pyqtSignal(object)
    context_menu = pyqtSignal(object, object)
    hovered = pyqtSignal(object)
    hover_left = pyqtSignal(object)
    drag_started = pyqtSignal(object)
    drag_moved = pyqtSignal(object, object)
    drag_finished = pyqtSignal(object)

    def __init__(
        self,
        window,
        kind: str,
        *,
        label: str = "",
        icon_size: int = 48,
        pixmap: QPixmap | None = None,
        payload: dict | None = None,
    ) -> None:
        super().__init__(window.panel)
        self._window = window
        self.kind = kind
        self.label = label
        self.payload = payload or {}
        self._icon_size = icon_size
        self._pixmap = pixmap
        self._hover = False
        self._zoom = 0.0
        self._anim: QPropertyAnimation | None = None
        self._press_pos: QPoint | None = None
        self._dragging = False
        self.setFixedSize(icon_size + BASE_PADDING, icon_size + BASE_PADDING)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    # --- zoom -------------------------------------------------------------
    def get_zoom(self) -> float:
        return self._zoom

    def set_zoom(self, value: float) -> None:
        value = max(0.0, min(1.0, float(value)))
        if abs(value - self._zoom) < 0.002:
            return
        self._zoom = value
        base = self._icon_size + BASE_PADDING
        magnification = float(self._window.config.get("magnification", 1.65))
        maximum = int(self._icon_size * magnification) + BASE_PADDING
        size = int(round(base + (maximum - base) * value))
        self.setFixedSize(size, size)
        self.update()
        self._window._schedule_reposition()

    zoom = pyqtProperty(float, fget=get_zoom, fset=set_zoom)

    def animate_zoom(self, target: float) -> None:
        if self._anim is not None:
            self._anim.stop()
        animation = QPropertyAnimation(self, b"zoom", self)
        animation.setDuration(150)
        animation.setStartValue(self._zoom)
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.start()
        self._anim = animation

    def set_zoom_now(self, value: float) -> None:
        if self._anim is not None:
            self._anim.stop()
            self._anim = None
        self._zoom = -1.0
        self.set_zoom(value)

    def set_pixmap(self, pixmap: QPixmap | None) -> None:
        self._pixmap = pixmap
        self.update()

    # --- события ----------------------------------------------------------
    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        self.hovered.emit(self)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        self.hover_left.emit(self)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._dragging = False
        elif event.button() == Qt.MouseButton.RightButton:
            self.context_menu.emit(self, event.globalPosition().toPoint())
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press_pos is None:
            return
        position = event.globalPosition().toPoint()
        if not self._dragging and (
            position - self._press_pos
        ).manhattanLength() > 8:
            self._dragging = True
            self.grabMouse()
            self.drag_started.emit(self)
        if self._dragging:
            self.drag_moved.emit(self, position)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            if self._dragging:
                self.releaseMouse()
                self.drag_finished.emit(self)
            else:
                self.clicked.emit(self)
        self._press_pos = None
        self._dragging = False
        event.accept()

    # --- отрисовка --------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colors = self._window.colors
        side = self._window.side
        rect = QRectF(self.rect()).adjusted(6, 6, -6, -6)

        if self.payload.get("running"):
            highlight = QColor(*colors["accent"])
            highlight.setAlpha(24 if not self._hover else 0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(highlight)
            painter.drawRoundedRect(rect, 13, 13)

        if self._hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(*colors["hover"]))
            painter.drawRoundedRect(rect, 13, 13)

        inner = rect.adjusted(4, 4, -4, -4)
        if self._pixmap is not None and not self._pixmap.isNull():
            painter.drawPixmap(
                inner.toRect(),
                self._pixmap.scaled(
                    inner.size().toSize(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ),
            )
        else:
            self._draw_glyph(
                painter, inner, QColor(*colors["text"]), QColor(*colors["accent"])
            )

        self._draw_indicator(painter, rect, side, colors)

    def _draw_glyph(self, painter: QPainter, rect: QRectF, text: QColor, accent: QColor) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.kind == "settings":
            pen = QPen(text, max(1.6, rect.height() * 0.045))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            for ratio, knob in ((0.32, 0.36), (0.52, 0.66), (0.72, 0.46)):
                y = rect.top() + rect.height() * ratio
                painter.drawLine(
                    int(rect.left() + rect.width() * 0.16), int(y),
                    int(rect.right() - rect.width() * 0.16), int(y),
                )
                painter.setBrush(accent)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(
                    QRectF(rect.left() + rect.width() * knob - 3.2, y - 3.2, 6.4, 6.4)
                )
                painter.setPen(pen)
        elif self.kind == "add":
            pen = QPen(text, max(1.8, rect.height() * 0.05))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            cx, cy = rect.center().x(), rect.center().y()
            half = rect.width() * 0.22
            painter.drawLine(int(cx - half), int(cy), int(cx + half), int(cy))
            painter.drawLine(int(cx), int(cy - half), int(cx), int(cy + half))
        elif self.kind.startswith("arrow"):
            pen = QPen(text, max(1.8, rect.height() * 0.06))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            cx, cy = rect.center().x(), rect.center().y()
            size = rect.width() * 0.16
            horizontal = self._window.side in ("bottom", "top")
            back = self.kind == "arrow_back"
            if horizontal:
                sign = -1 if back else 1
                painter.drawLine(int(cx + sign * size), int(cy - size), int(cx - sign * size), int(cy))
                painter.drawLine(int(cx - sign * size), int(cy), int(cx + sign * size), int(cy + size))
            else:
                sign = 1 if back else -1
                painter.drawLine(int(cx - size), int(cy - sign * size), int(cx), int(cy + sign * size))
                painter.drawLine(int(cx), int(cy + sign * size), int(cx + size), int(cy - sign * size))
        else:
            painter.setPen(QColor(*self._window.colors["text"]))
            font = QFont()
            font.setPointSize(max(9, int(rect.height() * 0.30)))
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, (self.label or "?")[:1])
        painter.restore()

    def _draw_indicator(self, painter: QPainter, rect: QRectF, side: str, colors: dict) -> None:
        if not self.payload.get("running"):
            return
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(*colors["accent"]))
        dot = 4.0 if self.payload.get("active") else 3.0
        if side == "bottom":
            cx, cy = rect.center().x(), rect.bottom() + 1
        elif side == "top":
            cx, cy = rect.center().x(), rect.top() - 1
        elif side == "left":
            cx, cy = rect.right() + 1, rect.center().y()
        else:
            cx, cy = rect.left() - 1, rect.center().y()
        painter.drawEllipse(QRectF(cx - dot / 2, cy - dot / 2, dot, dot))
        painter.restore()


class DockPanel(QWidget):
    """Подложка дока с эффектом стекла."""

    def __init__(self, window) -> None:
        super().__init__(window)
        self._window = window
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colors = self._window.colors
        progress = float(getattr(self._window, "collapse", 0.0))
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, PANEL_RADIUS, PANEL_RADIUS)

        bg1 = QColor(*colors["bg1"])
        bg2 = QColor(*colors["bg2"])
        if progress > 0.01:
            factor = 1.0 - 0.45 * progress
            bg1.setAlpha(max(15, int(bg1.alpha() * factor)))
            bg2.setAlpha(max(15, int(bg2.alpha() * factor)))
        gradient = QLinearGradient(0, rect.top(), 0, rect.bottom())
        gradient.setColorAt(0.0, bg1)
        gradient.setColorAt(1.0, bg2)
        painter.fillPath(path, gradient)
        painter.setPen(QPen(QColor(*colors["border"]), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        if progress > 0.5:
            bar_color = QColor(*colors["text"])
            bar_color.setAlpha(int(150 * progress))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bar_color)
            if self._window.side in ("bottom", "top"):
                width = min(rect.width() * 0.5, 160.0)
                bar = QRectF(
                    rect.center().x() - width / 2,
                    rect.center().y() - 1.5,
                    width,
                    3.0,
                )
            else:
                height = min(rect.height() * 0.5, 160.0)
                bar = QRectF(
                    rect.center().x() - 1.5,
                    rect.center().y() - height / 2,
                    3.0,
                    height,
                )
            painter.drawRoundedRect(bar, 1.5, 1.5)
