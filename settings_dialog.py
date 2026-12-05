"""Окно настроек дока (этап 1: положение и тема)."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRect, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

import config as cfg_mod
import win_utils

SIDES = [("Снизу по центру", "bottom"), ("Сверху по центру", "top"),
         ("Слева по центру", "left"), ("Справа по центру", "right")]
THEMES = [("Системная", "system"), ("Тёмная", "dark"), ("Светлая", "light")]

_ASSETS = Path(__file__).resolve().parent / "assets"


def _qss(dark: bool) -> str:
    if dark:
        bg, fg, field, border, btn = "#1b1f24", "#d7dce2", "#23272e", "#3a424b", "#2a3138"
        hover, suffix = "rgba(92, 152, 255, 0.30)", "dark"
    else:
        bg, fg, field, border, btn = "#f4f6fa", "#1f2328", "#ffffff", "#c9d1d9", "#e9edf3"
        hover, suffix = "rgba(49, 109, 202, 0.22)", "light"
    up = (_ASSETS / f"spin_up_{suffix}.png").as_posix()
    down = (_ASSETS / f"spin_down_{suffix}.png").as_posix()
    return f"""
    QDialog {{ background: {bg}; }}
    QLabel {{ color: {fg}; background: transparent; }}
    QComboBox {{
        background: {field}; color: {fg}; border: 1px solid {border};
        border-radius: 8px; padding: 6px 26px 6px 8px;
    }}
    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: top right;
        width: 20px;
        border: none;
        background: transparent;
    }}
    QComboBox::down-arrow {{
        image: url({down}); width: 10px; height: 10px;
    }}
    QSpinBox, QDoubleSpinBox {{
        background: {field}; color: {fg}; border: 1px solid {border};
        border-radius: 8px; padding: 6px 24px 6px 8px;
    }}
    QSpinBox::up-button, QDoubleSpinBox::up-button {{
        subcontrol-origin: border;
        subcontrol-position: top right;
        width: 18px;
        height: 15px;
        background: transparent;
        border-left: 1px solid {border};
        border-top-right-radius: 8px;
    }}
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin: border;
        subcontrol-position: bottom right;
        width: 18px;
        height: 15px;
        background: transparent;
        border-left: 1px solid {border};
        border-bottom-right-radius: 8px;
    }}
    QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
    QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
        background: {hover};
    }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
        image: url({up}); width: 10px; height: 10px;
    }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
        image: url({down}); width: 10px; height: 10px;
    }}
    QComboBox QAbstractItemView {{ background: {field}; color: {fg}; }}
    QCheckBox {{ color: {fg}; background: transparent; spacing: 8px; }}
    QCheckBox::indicator {{
        width: 16px; height: 16px; border: 1px solid {border};
        border-radius: 4px; background: {field};
    }}
    QCheckBox::indicator:checked {{
        background: #316dca; border-color: #316dca;
    }}
    QPushButton {{
        background: {btn}; color: {fg}; border: 1px solid {border};
        border-radius: 8px; padding: 7px 16px;
    }}
    QPushButton:hover {{ border-color: #5c98ff; }}
    """


class SettingsDialog(QDialog):
    """Небольшой диалог настроек с применением изменений «на лету»."""

    changed = pyqtSignal()
    check_updates = pyqtSignal()

    def __init__(self, config: cfg_mod.Config, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.backup_config = dict(config.data)
        self.setWindowTitle("Настройки SkyDock")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setMinimumWidth(420)
        self._build()
        self._load_values()
        self.position_away_from_dock()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 14)
        layout.setSpacing(14)

        form = QFormLayout()
        form.setSpacing(10)

        self.monitor_combo = QComboBox()
        self.side_combo = QComboBox()
        self.offset_spin = QSpinBox()
        self.offset_spin.setRange(0, 300)
        self.offset_spin.setSuffix(" px")
        self.icon_spin = QSpinBox()
        self.icon_spin.setRange(28, 96)
        self.icon_spin.setSuffix(" px")
        self.magnification_spin = QDoubleSpinBox()
        self.magnification_spin.setRange(1.0, 2.5)
        self.magnification_spin.setSingleStep(0.05)
        self.magnification_spin.setSuffix("×")
        self.max_length_spin = QSpinBox()
        self.max_length_spin.setRange(0, 2400)
        self.max_length_spin.setSuffix(" px")
        self.max_length_spin.setSpecialValueText("Авто")
        self.auto_collapse_check = QCheckBox("Автосворачивание в плашку")
        self.hide_fullscreen_check = QCheckBox("Скрывать в полноэкранном режиме")
        self.autostart_check = QCheckBox("Запускать вместе с Windows")
        self.autoupdate_check = QCheckBox("Проверять обновления автоматически")
        self.update_button = QPushButton("Проверить обновления сейчас")
        self.theme_combo = QComboBox()

        for label, data in SIDES:
            self.side_combo.addItem(label, data)
        for label, data in THEMES:
            self.theme_combo.addItem(label, data)

        form.addRow("Монитор", self.monitor_combo)
        form.addRow("Сторона экрана", self.side_combo)
        form.addRow("Отступ от края", self.offset_spin)
        form.addRow("Размер иконок", self.icon_spin)
        form.addRow("Увеличение при наведении", self.magnification_spin)
        form.addRow("Максимальная длина", self.max_length_spin)
        form.addRow("", self.auto_collapse_check)
        form.addRow("", self.hide_fullscreen_check)
        form.addRow("", self.autostart_check)
        form.addRow("", self.autoupdate_check)
        form.addRow("Тема", self.theme_combo)
        layout.addLayout(form)
        layout.addWidget(self.update_button)

        layout.addStretch(1)
        footer = QLabel(f"{cfg_mod.COPYRIGHT} • v{cfg_mod.APP_VERSION}")
        footer.setAlignment(Qt.AlignmentFlag.AlignRight)
        footer.setStyleSheet("font-size: 11px;")
        layout.addWidget(footer)

        buttons = QHBoxLayout()
        cancel_button = QPushButton("Отмена")
        cancel_button.clicked.connect(self.reject)
        save_button = QPushButton("Сохранить")
        save_button.setDefault(True)
        save_button.clicked.connect(self._save_and_close)
        buttons.addStretch(1)
        buttons.addWidget(cancel_button)
        buttons.addWidget(save_button)
        layout.addLayout(buttons)

        self.monitor_combo.currentIndexChanged.connect(self._apply)
        self.side_combo.currentIndexChanged.connect(self._apply)
        self.offset_spin.valueChanged.connect(self._apply)
        self.icon_spin.valueChanged.connect(self._apply)
        self.magnification_spin.valueChanged.connect(self._apply)
        self.max_length_spin.valueChanged.connect(self._apply)
        self.auto_collapse_check.stateChanged.connect(self._apply)
        self.hide_fullscreen_check.stateChanged.connect(self._apply)
        self.theme_combo.currentIndexChanged.connect(self._apply)
        self.autostart_check.stateChanged.connect(self._toggle_autostart)
        self.autoupdate_check.stateChanged.connect(self._toggle_autoupdate)
        self.update_button.clicked.connect(self._request_update_check)

    def _load_values(self) -> None:
        screens = self.screen_models()
        self.monitor_combo.blockSignals(True)
        self.monitor_combo.clear()
        for index, name in enumerate(screens):
            self.monitor_combo.addItem(name, index)
        self.monitor_combo.setCurrentIndex(
            min(int(self.config.get("monitor", 0)), max(0, len(screens) - 1))
        )
        self.monitor_combo.blockSignals(False)

        for combo, key in (
            (self.side_combo, "side"),
            (self.theme_combo, "theme"),
        ):
            combo.blockSignals(True)
            for i in range(combo.count()):
                if combo.itemData(i) == self.config.get(key):
                    combo.setCurrentIndex(i)
                    break
            combo.blockSignals(False)

        self.offset_spin.blockSignals(True)
        self.offset_spin.setValue(int(self.config.get("offset", 14)))
        self.offset_spin.blockSignals(False)
        self.icon_spin.blockSignals(True)
        self.icon_spin.setValue(int(self.config.get("icon_size", 48)))
        self.icon_spin.blockSignals(False)
        self.magnification_spin.blockSignals(True)
        self.magnification_spin.setValue(float(self.config.get("magnification", 1.65)))
        self.magnification_spin.blockSignals(False)
        self.max_length_spin.blockSignals(True)
        self.max_length_spin.setValue(int(self.config.get("max_length", 0)))
        self.max_length_spin.blockSignals(False)
        self.auto_collapse_check.blockSignals(True)
        self.auto_collapse_check.setChecked(bool(self.config.get("auto_collapse", True)))
        self.auto_collapse_check.blockSignals(False)
        self.hide_fullscreen_check.blockSignals(True)
        self.hide_fullscreen_check.setChecked(bool(self.config.get("hide_fullscreen", False)))
        self.hide_fullscreen_check.blockSignals(False)
        self.autostart_check.blockSignals(True)
        self.autostart_check.setChecked(win_utils.is_autostart_enabled())
        self.autostart_check.blockSignals(False)
        self.autoupdate_check.blockSignals(True)
        self.autoupdate_check.setChecked(bool(self.config.get("autoupdate", True)))
        self.autoupdate_check.blockSignals(False)

        self.setStyleSheet(
            _qss(self._effective_theme() == "dark")
        )

    def screen_models(self) -> list[str]:
        from PyQt6.QtWidgets import QApplication

        result = []
        for index, screen in enumerate(QApplication.screens()):
            geo = screen.geometry()
            result.append(
                f"{index + 1}: {screen.name()} ({geo.width()}×{geo.height()})"
            )
        return result or ["Основной монитор"]

    def _effective_theme(self) -> str:
        mode = str(self.config.get("theme", "system"))
        if mode == "system":
            return "light" if win_utils.system_uses_light_theme() else "dark"
        return mode

    def _toggle_autostart(self, state: int) -> None:
        enabled = bool(state)
        try:
            win_utils.set_autostart(enabled)
        except OSError:
            return
        self.config.set("autostart", enabled, save=False)

    def _toggle_autoupdate(self, state: int) -> None:
        self.config.set("autoupdate", bool(state), save=False)

    def _request_update_check(self) -> None:
        self.config.save()
        self.accept()
        self.check_updates.emit()

    def _save_and_close(self) -> None:
        self.config.save()
        self.accept()

    def reject(self) -> None:
        self._rollback()
        super().reject()

    def _rollback(self) -> None:
        autostart_backup = bool(self.backup_config.get("autostart", False))
        self.config.data = dict(self.backup_config)
        if autostart_backup != win_utils.is_autostart_enabled():
            try:
                win_utils.set_autostart(autostart_backup)
            except OSError:
                pass
        self.changed.emit()

    def position_away_from_dock(self, only_if_needed: bool = False) -> None:
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        self.adjustSize()
        width, height = self.width(), self.height()
        x = available.x() + (available.width() - width) // 2
        y = available.y() + (available.height() - height) // 2
        dock = self.parent()
        if dock is not None and hasattr(dock, "geometry"):
            dock_rect = dock.geometry()
            gap = 24
            candidate = QRect(x, y, width, height)
            blocked = dock_rect.adjusted(-gap, -gap, gap, gap)
            if blocked.intersects(candidate):
                side = getattr(dock, "side", "bottom")
                if side == "bottom":
                    y = dock_rect.top() - height - gap
                elif side == "top":
                    y = dock_rect.bottom() + gap
                elif side == "left":
                    x = dock_rect.right() + gap
                else:
                    x = dock_rect.left() - width - gap
                x = max(available.left(), min(x, available.right() - width))
                y = max(available.top(), min(y, available.bottom() - height))
            elif only_if_needed:
                return
        self.move(int(x), int(y))

    def _apply(self) -> None:
        self.config.set("monitor", int(self.monitor_combo.currentData() or 0), save=False)
        self.config.set("side", self.side_combo.currentData() or "bottom", save=False)
        self.config.set("offset", int(self.offset_spin.value()), save=False)
        self.config.set("icon_size", int(self.icon_spin.value()), save=False)
        self.config.set("magnification", float(self.magnification_spin.value()), save=False)
        self.config.set("max_length", int(self.max_length_spin.value()), save=False)
        self.config.set("auto_collapse", bool(self.auto_collapse_check.isChecked()), save=False)
        self.config.set("hide_fullscreen", bool(self.hide_fullscreen_check.isChecked()), save=False)
        self.config.set("theme", self.theme_combo.currentData() or "system", save=False)
        self.setStyleSheet(_qss(self._effective_theme() == "dark"))
        self.changed.emit()
