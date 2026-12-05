"""Точка входа SkyDock."""

from __future__ import annotations

import ctypes
import os
import sys

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

import config as cfg_mod
from dock_window import DockWindow


def _set_app_user_model_id() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            cfg_mod.APP_USER_MODEL_ID
        )
    except Exception:  # noqa: BLE001
        pass


def _resource_path(relative: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


def main() -> int:
    _set_app_user_model_id()

    app = QApplication(sys.argv)
    app.setApplicationName(cfg_mod.APP_NAME)
    app.setApplicationVersion(cfg_mod.APP_VERSION)
    app.setQuitOnLastWindowClosed(False)

    icon_path = _resource_path("assets/app.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    config = cfg_mod.Config()
    window = DockWindow(config)
    if os.path.exists(icon_path):
        window.setWindowIcon(QIcon(icon_path))
    window.show()
    window.reposition()

    if QSystemTrayIcon.isSystemTrayAvailable():
        from tray import TrayManager

        window.tray = TrayManager(window, app, icon_path)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
