"""Генерация скриншотов SkyDock для README.

ВАЖНО: рендер идёт на нативной платформе Windows (без QT_QPA_PLATFORM=offscreen).
В offscreen-режиме Qt не видит системные шрифты (QFontDatabase пуст), и
кириллица в подписях превращается в «квадратики». Поэтому окно дока
показывается за пределами видимой области экрана и сразу снимается.
"""

import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(
    sys.argv[1]
    if len(sys.argv) > 1
    else r"C:\Users\icherkez\AppData\Local\Temp\opencode\skydock_shots"
)
OUT.mkdir(parents=True, exist_ok=True)

WORK = Path(tempfile.mkdtemp(prefix="skydock_shots_"))
for item in list(ROOT.glob("*.py")) + [ROOT / "assets"]:
    if not item.exists():
        continue
    target = WORK / item.name
    shutil.copytree(item, target) if item.is_dir() else shutil.copy2(item, target)
sys.path.insert(0, str(WORK))

import config as cfg_mod  # noqa: E402

cfg_mod.app_dir = lambda: WORK
cfg_mod.config_path = lambda: WORK / "config.json"

from PyQt6.QtCore import QSize, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPixmap  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import dock_window as dw  # noqa: E402

app = QApplication.instance() or QApplication([])


def spin(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def make_window(theme, pinned):
    cfg = cfg_mod.Config()
    cfg.set("autoupdate", False, save=False)
    cfg.set("theme", theme, save=False)
    cfg.set("auto_collapse", False, save=False)
    cfg.pinned = [{"name": n, "path": p, "app_id": ""} for n, p in pinned]
    cfg.save()
    win = dw.DockWindow(cfg)
    win.show()
    win.reposition()
    # Уводим окно за пределы экрана: рендер (grab) от этого не страдает,
    # а пользователь не увидит мелькание панели на рабочем столе.
    win.move(-4000, -4000)
    win._collapse_timer.stop()
    spin(0.5)
    return win


def save_widget(widget, name, margin=0):
    pixmap = widget.grab()
    if margin:
        bigger = QPixmap(pixmap.width() + margin * 2, pixmap.height() + margin * 2)
        bigger.fill(Qt.GlobalColor.transparent)
        painter = QPainter(bigger)
        painter.drawPixmap(margin, margin, pixmap)
        painter.end()
        pixmap = bigger
    pixmap.save(str(OUT / name))
    print("saved", name, pixmap.width(), "x", pixmap.height())


def compose(canvas_size, panels, name, bg_top="#1e2330", bg_bottom="#0e1118"):
    """Наложить панели на фон-обои с подписью."""
    image = QImage(canvas_size, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    gradient = QLinearGradient(0, 0, 0, canvas_size.height())
    gradient.setColorAt(0, QColor(bg_top))
    gradient.setColorAt(1, QColor(bg_bottom))
    painter.fillRect(image.rect(), gradient)
    # Цвет подписи подбираем по яркости фона: на светлой теме белый текст
    # сливается с фоном и становится нечитаемым.
    top = QColor(bg_top)
    light_bg = (top.red() * 299 + top.green() * 587 + top.blue() * 114) / 1000 > 150
    caption = QColor(40, 46, 58, 235) if light_bg else QColor(255, 255, 255, 210)
    y = 0
    for label, pixmap in panels:
        y += 18
        font = QFont("Segoe UI", 10)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(caption)
        painter.drawText(24, y + 14, label)
        y += 22
        painter.drawPixmap(24, y, pixmap)
        y += pixmap.height()
    painter.end()
    image.save(str(OUT / name))
    print("saved", name, image.width(), "x", image.height())


SHORT = [
    ("Проводник", r"C:\Windows\explorer.exe"),
    ("Notepad++", r"C:\Program Files\Notepad++\notepad++.exe"),
    ("Блокнот", r"C:\Windows\System32\notepad.exe"),
    ("Калькулятор", r"C:\Windows\System32\calc.exe"),
]
LONG = SHORT + [
    ("Paint", r"C:\Windows\System32\mspaint.exe"),
    ("Командная строка", r"C:\Windows\System32\cmd.exe"),
    ("PowerShell", r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"),
    ("Диспетчер задач", r"C:\Windows\System32\Taskmgr.exe"),
    ("Панель управления", r"C:\Windows\System32\control.exe"),
    ("Параметры", r"C:\Windows\System32\SystemSettings.exe"),
]

# 1. Пустая панель (стартовое состояние) — тёмная и светлая.
win = make_window("dark", [])
save_widget(win.panel, "_empty_dark.png", margin=14)
win.close()
win = make_window("light", [])
save_widget(win.panel, "_empty_light.png", margin=14)
win.close()

# 2. Панель с приложениями: тёмная, светлая, hover.
win = make_window("dark", SHORT)
save_widget(win.panel, "_apps_dark.png", margin=14)
item = win._app_items[1]
win._hovered = item
win._update_magnification()
spin(0.6)
save_widget(win.panel, "_hover_dark.png", margin=14)
win._hovered = None
win._update_magnification()
spin(0.4)
win.close()

win = make_window("light", SHORT)
save_widget(win.panel, "_apps_light.png", margin=14)
win.close()

# 3. Переполнение и стрелки — длинный список.
win = make_window("dark", LONG)
save_widget(win.panel, "_overflow_dark.png", margin=14)
win.close()

# 4. Окно настроек.
win = make_window("dark", SHORT)
from settings_dialog import SettingsDialog  # noqa: E402

dialog = SettingsDialog(win.config)
dialog.show()
spin(0.4)
dialog.grab().save(str(OUT / "settings_dark.png"))
print("saved settings_dark.png", dialog.width(), "x", dialog.height())
dialog.close()
win.close()

# Композиции для README.
dark_apps = QPixmap(str(OUT / "_apps_dark.png"))
dark_hover = QPixmap(str(OUT / "_hover_dark.png"))
dark_empty = QPixmap(str(OUT / "_empty_dark.png"))
dark_overflow = QPixmap(str(OUT / "_overflow_dark.png"))
light_apps = QPixmap(str(OUT / "_apps_light.png"))

width = max(p.width() for p in (dark_apps, dark_hover, dark_overflow, light_apps)) + 48
compose(QSize(width, 150),
        [("Пустая панель при первом запуске — только настройки и добавление", dark_empty)],
        "dock-first-run.png")
compose(QSize(width, 230),
        [("Добавленные приложения (тёмная тема)", dark_apps),
         ("Увеличение при наведении", dark_hover)],
        "dock-dark.png")
compose(QSize(width, 160),
        [("Светлая тема", light_apps)],
        "dock-light.png", bg_top="#eef1f6", bg_bottom="#d9dee8")
compose(QSize(width, 160),
        [("Переполнение: прокрутка колёсиком и стрелки", dark_overflow)],
        "dock-overflow.png")
shutil.rmtree(WORK, ignore_errors=True)
print("DONE")
