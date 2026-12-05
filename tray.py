"""Системный трей SkyDock: меню управления панелью."""

from __future__ import annotations

from PyQt6.QtCore import QObject
from PyQt6.QtGui import QActionGroup, QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

import config as cfg_mod
import win_utils

SIDES = (("Снизу", "bottom"), ("Сверху", "top"), ("Слева", "left"), ("Справа", "right"))
THEMES = (("Системная", "system"), ("Тёмная", "dark"), ("Светлая", "light"))


class TrayManager(QObject):
    """Иконка в трее и синхронизированное меню."""

    def __init__(self, window, app: QApplication, icon_path: str) -> None:
        super().__init__(window)
        self.window = window
        self.app = app
        self.tray = QSystemTrayIcon(QIcon(icon_path), self)
        self.tray.setToolTip(f"{cfg_mod.APP_NAME} {cfg_mod.APP_VERSION}")
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self._rebuild)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._on_activated)
        self.tray.show()

    def _on_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.window.show_panel()

    def _rebuild(self) -> None:
        menu = self.menu
        menu.clear()
        config = self.window.config

        toggle = menu.addAction(
            "Скрыть панель" if self.window.isVisible() else "Показать панель"
        )
        toggle.triggered.connect(self.window.toggle_panel)
        menu.addSeparator()

        monitor_menu = menu.addMenu("Монитор")
        monitor_group = QActionGroup(monitor_menu)
        monitor_group.setExclusive(True)
        for index, screen in enumerate(QApplication.screens()):
            action = monitor_menu.addAction(f"{index + 1}: {screen.name()}")
            action.setCheckable(True)
            action.setChecked(int(config.get("monitor", 0)) == index)
            monitor_group.addAction(action)
            action.triggered.connect(
                lambda _=False, idx=index: self._set("monitor", idx)
            )

        side_menu = menu.addMenu("Положение на экране")
        side_group = QActionGroup(side_menu)
        side_group.setExclusive(True)
        for label, value in SIDES:
            action = side_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(str(config.get("side")) == value)
            side_group.addAction(action)
            action.triggered.connect(
                lambda _=False, v=value: self._set("side", v)
            )

        theme_menu = menu.addMenu("Тема оформления")
        theme_group = QActionGroup(theme_menu)
        theme_group.setExclusive(True)
        for label, value in THEMES:
            action = theme_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(str(config.get("theme")) == value)
            theme_group.addAction(action)
            action.triggered.connect(
                lambda _=False, v=value: self._set("theme", v)
            )

        modes_menu = menu.addMenu("Режимы")
        for label, key, default in (
            ("Автосворачивание в плашку", "auto_collapse", True),
            ("Скрывать в полноэкранном режиме", "hide_fullscreen", False),
            ("Запуск вместе с Windows", "autostart", False),
        ):
            action = modes_menu.addAction(label)
            action.setCheckable(True)
            if key == "autostart":
                action.setChecked(win_utils.is_autostart_enabled())
            else:
                action.setChecked(bool(config.get(key, default)))
            action.triggered.connect(
                lambda checked, k=key: self._toggle_mode(k, checked)
            )

        menu.addSeparator()
        menu.addAction("Настройки…").triggered.connect(self.window.open_settings)
        menu.addAction("Проверить обновления").triggered.connect(
            lambda: self.window._start_update_check(silent=False)
        )
        menu.addSeparator()
        menu.addAction("Перезапустить").triggered.connect(self.window.restart)
        menu.addAction("Выход").triggered.connect(self._quit)

    def _set(self, key: str, value) -> None:
        self.window.config.set(key, value)
        if key == "theme":
            self.window.apply_theme()
        else:
            self.window.reload_config()

    def _toggle_mode(self, key: str, checked: bool) -> None:
        if key == "autostart":
            try:
                win_utils.set_autostart(checked)
            except OSError:
                return
            self.window.config.set("autostart", checked)
            return
        self.window.config.set(key, checked)
        if key == "auto_collapse":
            if checked:
                self.window._schedule_collapse(100)
            else:
                self.window.expand()

    def _quit(self) -> None:
        self.tray.hide()
        self.app.quit()
