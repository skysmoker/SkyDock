"""Генерация окна с открытым контекстным меню элемента (для скриншота README).

Рендер на нативной платформе Windows: в offscreen-режиме Qt не видит системные
шрифты, и кириллица в подписях превращается в «квадратики».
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
WORK = Path(tempfile.mkdtemp(prefix="skydock_menu_"))
for item in list(ROOT.glob("*.py")) + [ROOT / "assets"]:
    if not item.exists():
        continue
    target = WORK / item.name
    shutil.copytree(item, target) if item.is_dir() else shutil.copy2(item, target)
sys.path.insert(0, str(WORK))

import config as cfg_mod  # noqa: E402

cfg_mod.app_dir = lambda: WORK
cfg_mod.config_path = lambda: WORK / "config.json"

from PyQt6.QtCore import QSize  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMenu  # noqa: E402

import dock_window as dw  # noqa: E402

app = QApplication.instance() or QApplication([])
MENU_QSS = (
    "QMenu { background: #23272e; color: #e6e9ee; border: 1px solid #3a424b;"
    " border-radius: 8px; padding: 6px; }"
    "QMenu::item { padding: 6px 22px 6px 14px; border-radius: 6px; }"
    "QMenu::item:selected { background: #316dca; }"
    "QMenu::separator { height: 1px; background: #3a424b; margin: 4px 8px; }"
)
# Перехватываем построение меню, чтобы снять его в момент показа.
captured = {}
original_exec = QMenu.exec


def fake_exec(self, *args, **kwargs):
    self.setStyleSheet(MENU_QSS)
    self.adjustSize()
    captured["menu"] = self.grab()
    return None


QMenu.exec = fake_exec

EXES = [
    ("Проводник", r"C:\Windows\explorer.exe"),
    ("Notepad++", r"C:\Program Files\Notepad++\notepad++.exe"),
    ("Блокнот", r"C:\Windows\System32\notepad.exe"),
    ("Калькулятор", r"C:\Windows\System32\calc.exe"),
    ("Paint", r"C:\Windows\System32\mspaint.exe"),
    ("Командная строка", r"C:\Windows\System32\cmd.exe"),
]
cfg = cfg_mod.Config()
cfg.set("autoupdate", False, save=False)
cfg.set("theme", "dark", save=False)
cfg.set("auto_collapse", False, save=False)
cfg.pinned = [{"name": n, "path": p, "app_id": ""} for n, p in EXES]
cfg.save()

win = dw.DockWindow(cfg)
win.show()
win.reposition()
win.move(-4000, -4000)
win._collapse_timer.stop()
end = time.monotonic() + 0.6
while time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)

item = win._app_items[1]
win._on_item_context(item, item.mapToGlobal(item.rect().center()))
menu_pix = captured["menu"]
QMenu.exec = original_exec

panel = win.grab()
width = max(panel.width(), menu_pix.width()) + 48
height = panel.height() + menu_pix.height() + 70
image = QImage(QSize(width, height), QImage.Format.Format_ARGB32)
painter = QPainter(image)
painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
grad = QLinearGradient(0, 0, 0, height)
grad.setColorAt(0, QColor("#1e2330"))
grad.setColorAt(1, QColor("#0e1118"))
painter.fillRect(image.rect(), grad)
font = QFont("Segoe UI", 10)
font.setBold(True)
painter.setFont(font)
painter.setPen(QColor(255, 255, 255, 170))
painter.drawText(24, 32, "Контекстное меню элемента (ПКМ)")
painter.drawPixmap(24, 44, panel)
painter.drawPixmap(panel.width() // 2 - 60, 44 + panel.height() - 10, menu_pix)
painter.end()
image.save(str(OUT / "dock-menu.png"))
print("saved dock-menu.png", width, "x", height, "menu", menu_pix.width(), "x", menu_pix.height())
win.close()
shutil.rmtree(WORK, ignore_errors=True)
