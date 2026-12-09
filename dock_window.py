"""Главное окно дока: элементы пользователя, анимации, перетаскивание, переполнение."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import psutil

from PyQt6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QRect,
    Qt,
    QTimer,
    pyqtProperty,
)
from PyQt6.QtGui import QCursor, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QFileDialog,
    QLayout,
    QMenu,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

import app_icons
import config as cfg_mod
import updater
import win_utils
from dock_items import (
    ITEM_SPACING,
    PANEL_PADDING,
    SHADOW_MARGIN,
    THEMES,
    DockItem,
    DockPanel,
)
from dock_tooltip import DockTooltip
from settings_dialog import SettingsDialog
from update_checker import CheckWorker, DownloadWorker

BAR_THICKNESS = 8


class DockWindow(QWidget):
    """Окно-док поверх всех окон, не попадающее в Alt+Tab."""

    def __init__(self, config: cfg_mod.Config) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.config = config
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("SkyDock")
        self.setAcceptDrops(True)

        self._theme_name = ""
        self.colors: dict = THEMES["dark"]
        self.items: list[DockItem] = []
        self._app_items: list[DockItem] = []
        self._overflow_hidden: set[DockItem] = set()
        self._pixmap_cache: dict[str, QPixmap] = {}
        self._apps_signature: tuple | None = None
        self._paused = False
        # Запуски только из самой панели: {ключ элемента: [{"pid", "started"}]}.
        self._launches: dict[str, list[dict]] = {}
        self._load_launches()

        self._collapse = 0.0
        self._collapse_anim: QPropertyAnimation | None = None
        self._collapse_target: float | None = None
        self._hovered: DockItem | None = None
        self._drag_item: DockItem | None = None
        self._drop_active = False
        self._scroll_start = 0
        self._reposition_pending = False
        self._tooltip = DockTooltip()
        self._settings_dialog = None

        self._build_layout()
        self.apply_theme()
        self._refresh_apps(force=True)

        self._theme_timer = QTimer(self)
        self._theme_timer.timeout.connect(self._poll_system_theme)
        self._theme_timer.start(2000)

        self._apps_timer = QTimer(self)
        self._apps_timer.timeout.connect(self._refresh_apps)
        self._apps_timer.start(1000)

        self._visibility_timer = QTimer(self)
        self._visibility_timer.timeout.connect(self._poll_visibility)
        self._visibility_timer.start(300)
        self._fs_hidden = False

        self._check_worker: CheckWorker | None = None
        self._download_worker: DownloadWorker | None = None
        self._update_thread: CheckWorker | DownloadWorker | None = None
        self._update_worker: CheckWorker | DownloadWorker | None = None
        QTimer.singleShot(3000, self.auto_check_updates)
        self._collapse_timer = QTimer(self)
        self._collapse_timer.timeout.connect(self._maybe_collapse)
        self._collapse_timer.start(150)
        self._collapse_allowed_at = time.monotonic() + 4.0

    # --- построение ------------------------------------------------------
    def _build_layout(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(
            SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN
        )
        outer.setSpacing(0)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        self.panel = DockPanel(self)
        self.panel.setAcceptDrops(True)
        outer.addWidget(self.panel)

        self._items_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._items_layout.setContentsMargins(
            PANEL_PADDING, PANEL_PADDING, PANEL_PADDING, PANEL_PADDING
        )
        self._items_layout.setSpacing(ITEM_SPACING)
        self._items_layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.panel.setMinimumSize(0, 0)
        self.panel.setLayout(self._items_layout)

    @property
    def side(self) -> str:
        return str(self.config.get("side", "bottom"))

    @property
    def magnification(self) -> float:
        return float(self.config.get("magnification", 1.65))

    def _entry_key(self, pin: dict) -> str:
        return str(
            pin.get("id")
            or pin.get("app_id")
            or pin.get("path", "").lower()
        )

    # --- приложения ------------------------------------------------------
    def _load_launches(self) -> None:
        """Восстановить привязанные pid из конфига (с защитой от переиспользования pid)."""
        stored = self.config.get("launches") or {}
        if not isinstance(stored, dict):
            return
        for key, records in stored.items():
            valid: list[dict] = []
            for record in records if isinstance(records, list) else []:
                pid, started = record.get("pid"), record.get("started")
                if not pid or started is None:
                    continue
                if psutil.pid_exists(int(pid)) and (
                    win_utils.process_create_time(int(pid)) or 0
                ) >= float(started) - 1:
                    valid.append({"pid": int(pid), "started": float(started)})
            if valid:
                self._launches[key] = valid

    def _save_launches(self) -> None:
        self.config.set("launches", self._launches, save=False)
        self.config.save()

    def _record_launch(self, key: str, pids: list[int], started: float) -> None:
        """Запомнить процессы, запущенные именно из этого элемента панели."""
        records = [
            record
            for record in self._launches.get(key, [])
            if psutil.pid_exists(record["pid"])
        ]
        known = {record["pid"] for record in records}
        records += [
            {"pid": int(pid), "started": started}
            for pid in pids
            if pid and pid not in known
        ]
        if records:
            self._launches[key] = records
        else:
            self._launches.pop(key, None)
        self._save_launches()

    def _running_records(self, key: str) -> list[dict]:
        """Живые pid, запущенные из этого элемента; мёртвые убираются."""
        records = self._launches.get(key)
        if not records:
            return []
        alive = [
            record for record in records if psutil.pid_exists(record["pid"])
        ]
        if len(alive) != len(records):
            if alive:
                self._launches[key] = alive
            else:
                self._launches.pop(key, None)
            self._save_launches()
        return alive

    def _windows_for_records(self, records: list[dict]) -> list[dict]:
        """Окна только своих процессов (сохранённые pid и их прямые потомки)."""
        windows: list[dict] = []
        seen: set[int] = set()
        for record in records:
            if not psutil.pid_exists(record["pid"]):
                continue
            pids = [record["pid"]]
            try:  # лаунчеры и редиректоры создают окно в дочернем процессе
                pids += [child.pid for child in psutil.Process(record["pid"]).children()]
            except (psutil.Error, OSError):
                pass
            for pid in pids:
                if pid in seen or not psutil.pid_exists(pid):
                    continue
                seen.add(pid)
                for window in win_utils.visible_windows_of_pid(pid):
                    window["pid"] = pid
                    windows.append(window)
        return windows

    def _collect_entries(self) -> list[dict]:
        """Только добавленные пользователем элементы; статус — по запускам из панели."""
        entries: list[dict] = []
        for pin in self.config.pinned:
            key = self._entry_key(pin)
            if not key:
                continue
            path = pin.get("path") or ""
            app_id = pin.get("app_id") or ""
            records = self._running_records(key)
            windows = self._windows_for_records(records) if records else []
            entries.append(
                {
                    "key": key,
                    "name": pin.get("name")
                    or os.path.splitext(os.path.basename(path))[0]
                    or app_id.split("!")[0].split(".")[-1]
                    or "Приложение",
                    "path": path,
                    "app_id": app_id,
                    "running": bool(records),
                    "active": any(window["active"] for window in windows),
                    "windows": windows,
                    "icon_source": pin.get("icon_source") or path,
                }
            )
        order = {k: i for i, k in enumerate(self.config.get("order") or [])}

        def _sort(entry: dict) -> tuple:
            if entry["key"] in order:
                return (0, order[entry["key"]], entry["name"].lower())
            return (1, 0, entry["name"].lower())

        entries.sort(key=_sort)
        return entries

    def _refresh_apps(self, force: bool = False) -> None:
        if (self._paused and not force) or self._drag_item is not None:
            return
        entries = self._collect_entries()
        signature = tuple(
            (e["key"], e["name"], e["running"], e["active"], len(e["windows"]))
            for e in entries
        ) + tuple(
            f"{pin.get('name', '')}|{pin.get('path', '')}|{pin.get('app_id', '')}"
            for pin in self.config.pinned
        )
        if not force and signature == self._apps_signature:
            return
        self._apps_signature = signature
        self._rebuild_items(entries)

    def _pixmap_for(self, entry: dict) -> QPixmap | None:
        source = entry.get("icon_source") or ""
        if not source:
            return None
        if source in self._pixmap_cache:
            return self._pixmap_cache[source]
        png = app_icons.icon_path(source, 256)
        pixmap = QPixmap(str(png)) if png else None
        if pixmap is not None and pixmap.isNull():
            pixmap = None
        self._pixmap_cache[source] = pixmap
        return pixmap

    def _rebuild_items(self, entries: list[dict] | None = None) -> None:
        if entries is None:
            entries = self._collect_entries()
        while self._items_layout.count():
            layout_item = self._items_layout.takeAt(0)
            widget = layout_item.widget()
            if widget is not None:
                widget.deleteLater()
        self.items = []
        self._app_items = []
        self._overflow_hidden = set()

        icon_size = int(self.config.get("icon_size", 48))
        base_item = icon_size + 16
        max_item = int(icon_size * self.magnification) + 16
        self._items_layout.setSpacing(ITEM_SPACING - (max_item - base_item))
        self._arrow_back = DockItem(self, "arrow_back", icon_size=icon_size)
        self._arrow_back.clicked.connect(lambda _: self._scroll_by(-1))
        self._items_layout.addWidget(self._arrow_back)
        self.items.append(self._arrow_back)

        for entry in entries:
            item = DockItem(
                self,
                "app",
                label=entry["name"],
                icon_size=icon_size,
                pixmap=self._pixmap_for(entry),
                payload=entry,
            )
            item.clicked.connect(self._on_item_clicked)
            item.context_menu.connect(self._on_item_context)
            item.hovered.connect(self._on_item_enter)
            item.hover_left.connect(self._on_item_leave)
            item.drag_started.connect(self._on_drag_started)
            item.drag_moved.connect(self._on_drag_moved)
            item.drag_finished.connect(self._on_drag_finished)
            self._items_layout.addWidget(item)
            self._app_items.append(item)
            self.items.append(item)

        settings_item = DockItem(self, "settings", icon_size=icon_size)
        settings_item.clicked.connect(lambda _: self.open_settings())
        settings_item.hovered.connect(self._on_item_enter)
        settings_item.hover_left.connect(self._on_item_leave)
        self._items_layout.addWidget(settings_item)
        self.items.append(settings_item)

        add_item = DockItem(self, "add", icon_size=icon_size)
        add_item.clicked.connect(self._on_add_clicked)
        add_item.hovered.connect(self._on_item_enter)
        add_item.hover_left.connect(self._on_item_leave)
        self._items_layout.addWidget(add_item)
        self.items.append(add_item)

        self._arrow_forward = DockItem(self, "arrow_forward", icon_size=icon_size)
        self._arrow_forward.clicked.connect(lambda _: self._scroll_by(1))
        self._items_layout.addWidget(self._arrow_forward)
        self.items.append(self._arrow_forward)

        self._apply_orientation()
        self._apply_scroll()

    def _apply_orientation(self) -> None:
        vertical = self.side in ("left", "right")
        self._items_layout.setDirection(
            QBoxLayout.Direction.TopToBottom
            if vertical
            else QBoxLayout.Direction.LeftToRight
        )

    # --- переполнение и прокрутка ---------------------------------------
    def _capacity(self) -> int | None:
        max_length = int(self.config.get("max_length", 0))
        if max_length <= 0:
            return None
        item = int(self.config.get("icon_size", 48)) + 16
        per = item + ITEM_SPACING
        available = max_length - 2 * PANEL_PADDING - 4 * per
        return max(1, int(available // per))

    def _apply_scroll(self) -> None:
        capacity = self._capacity()
        apps = list(self._app_items)
        hidden: set[DockItem] = set()
        if capacity is None or len(apps) <= capacity:
            self._scroll_start = 0
            hidden.update([self._arrow_back, self._arrow_forward])
        else:
            maximum = max(0, len(apps) - capacity)
            self._scroll_start = max(0, min(self._scroll_start, maximum))
            for index, item in enumerate(apps):
                if not (self._scroll_start <= index < self._scroll_start + capacity):
                    hidden.add(item)
        self._overflow_hidden = hidden
        self._sync_visibility()
        self._schedule_reposition()

    def _sync_visibility(self) -> None:
        collapsed = self._collapse > 0.5
        for item in self.items:
            item.setVisible((not collapsed) and item not in self._overflow_hidden)

    # --- сворачивание в плашку -------------------------------------------
    def get_collapse(self) -> float:
        return self._collapse

    def set_collapse(self, value: float) -> None:
        value = max(0.0, min(1.0, float(value)))
        self._collapse = value
        self._sync_visibility()
        self.panel.update()
        self._schedule_reposition()

    collapse = pyqtProperty(float, fget=get_collapse, fset=set_collapse)

    def expand(self) -> None:
        self._animate_collapse(0.0)

    def _animate_collapse(self, target: float) -> None:
        target = float(target)
        if self._collapse_target == target and self._collapse_anim is not None:
            return
        if self._collapse_anim is not None:
            self._collapse_anim.stop()
        self._collapse_target = target
        animation = QPropertyAnimation(self, b"collapse", self)
        animation.setDuration(200)
        animation.setStartValue(self._collapse)
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.start()
        self._collapse_anim = animation

    def _update_in_progress(self) -> bool:
        for worker in (self._check_worker, self._download_worker):
            if worker is not None and worker.isRunning():
                return True
        return False

    def _maybe_collapse(self) -> None:
        if not self.config.get("auto_collapse", True):
            return
        if time.monotonic() < self._collapse_allowed_at:
            return
        if (
            self._paused
            or self._drag_item is not None
            or self._drop_active
            or not self.isVisible()
        ):
            return
        if self._update_in_progress():
            return
        if self.frameGeometry().contains(QCursor.pos()):
            return
        self._tooltip.hide()
        self._animate_collapse(1.0)

    def _schedule_collapse(self, delay: int = 300) -> None:
        if self.config.get("auto_collapse", True):
            QTimer.singleShot(delay, self._maybe_collapse)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.expand()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._schedule_collapse()
        super().leaveEvent(event)

    def _scroll_by(self, delta: int) -> None:
        capacity = self._capacity() or 0
        if capacity <= 0:
            return
        maximum = max(0, len(self._app_items) - capacity)
        self._scroll_start = max(0, min(self._scroll_start + delta, maximum))
        self._apply_scroll()

    def wheelEvent(self, event) -> None:  # noqa: N802
        capacity = self._capacity()
        if capacity is None or len(self._app_items) <= capacity:
            return
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta:
            self._scroll_by(-1 if delta > 0 else 1)
            event.accept()

    # --- наведение, увеличение, подсказка --------------------------------
    def _on_item_enter(self, item: DockItem) -> None:
        if self._drag_item is not None:
            return
        self._hovered = item
        self._update_magnification()
        self._show_tooltip(item)

    def _on_item_leave(self, item: DockItem) -> None:
        QTimer.singleShot(20, self._check_hover_left)

    def _check_hover_left(self) -> None:
        hovered = self._hovered
        if hovered is None:
            return
        local = hovered.mapFromGlobal(QCursor.pos())
        if hovered.isVisible() and hovered.rect().contains(local):
            return
        self._hovered = None
        self._update_magnification()
        self._tooltip.hide()

    def _update_magnification(self) -> None:
        try:
            index = self.items.index(self._hovered)
        except ValueError:
            index = -1
        for position, item in enumerate(self.items):
            if index < 0:
                target = 0.0
            else:
                distance = abs(position - index)
                target = 1.0 if distance == 0 else (0.45 if distance == 1 else (0.15 if distance == 2 else 0.0))
            item.animate_zoom(target)

    def _show_tooltip(self, item: DockItem) -> None:
        if item.kind in ("arrow_back", "arrow_forward"):
            return
        text = item.label or {"settings": "Настройки", "add": "Добавить приложение"}.get(item.kind, "")
        if not text:
            return
        self._tooltip.show_text(text, self.colors)
        icon = item.icon_rect()
        geo = QRect(
            item.mapToGlobal(icon.topLeft().toPoint()), icon.size().toSize()
        )
        width = self._tooltip.width()
        height = self._tooltip.height()
        center_x = geo.center().x()
        center_y = geo.center().y()
        if self.side == "bottom":
            x, y = center_x - width // 2, geo.top() - height - 8
        elif self.side == "top":
            x, y = center_x - width // 2, geo.bottom() + 8
        elif self.side == "left":
            x, y = geo.right() + 8, center_y - height // 2
        else:
            x, y = geo.left() - width - 8, center_y - height // 2
        self._tooltip.move(x, y)

    # --- перетаскивание ---------------------------------------------------
    def _on_drag_started(self, item: DockItem) -> None:
        if item.kind != "app":
            return
        self._drag_item = item
        self._hovered = None
        self._tooltip.hide()
        for dock_item in self.items:
            dock_item.set_zoom_now(0.0)

    def _on_drag_moved(self, item: DockItem, global_pos) -> None:
        if self._drag_item is not item:
            return
        apps = self._app_items
        if item not in apps:
            return
        position = self.panel.mapFromGlobal(global_pos)
        horizontal = self.side in ("bottom", "top")
        coordinate = position.x() if horizontal else position.y()
        target = len(apps) - 1
        for index, candidate in enumerate(apps):
            geometry = candidate.geometry()
            center = (
                geometry.center().x() if horizontal else geometry.center().y()
            )
            target = index
            if coordinate < center:
                break
        current = apps.index(item)
        if target == current:
            return
        self._items_layout.removeWidget(item)
        self._items_layout.insertWidget(target + 1, item)
        apps.remove(item)
        apps.insert(target, item)
        self.items.remove(item)
        self.items.insert(target + 1, item)
        self._schedule_reposition()

    def _on_drag_finished(self, item: DockItem) -> None:
        if self._drag_item is not item:
            return
        self._drag_item = None
        self.config.set("order", [i.payload["key"] for i in self._app_items])
        self._apps_signature = None
        self._refresh_apps(force=True)

    # --- действия с приложениями ----------------------------------------
    def _launch(self, payload: dict) -> int | None:
        """Запустить элемент панели; вернуть pid, если он известен сразу."""
        path = payload.get("path") or ""
        app_id = payload.get("app_id") or ""
        if path:
            if path.lower().endswith(".lnk"):
                try:
                    os.startfile(path)  # noqa: S606
                except OSError:
                    return None
                return None
            try:
                return subprocess.Popen(
                    [path], cwd=os.path.dirname(path) or None
                ).pid
            except OSError:
                return None
        if app_id:
            # UWP-запись из старого конфига: запуск через shell:AppsFolder.
            try:
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])
            except OSError:
                return None
        return None

    def _tracked_exe(self, path: str) -> str:
        """Для .lnk — целевой exe, иначе сам путь."""
        if path.lower().endswith(".lnk"):
            return app_icons.resolve_shortcut(path)
        return path

    def _new_pids(
        self, exe: str, app_id: str, started: float, name_fallback: bool = False
    ) -> list[int]:
        """Pid процессов, созданных после started, т.е. только своих запусков.

        name_fallback нужен для .lnk: в Windows 11 System32-заглушки UWP-приложений
        перенаправляют в WindowsApps, где путь exe отличается от цели ярлыка.
        """
        target = os.path.normcase(exe)
        wanted_name = os.path.basename(target).lower()
        found: list[int] = []
        for process in psutil.process_iter(["pid", "name", "exe", "create_time"]):
            try:
                if (process.info["create_time"] or 0) < started - 0.5:
                    continue
                pid = int(process.info["pid"])
                path = process.info["exe"]
                if target:
                    if path and os.path.normcase(path) == target:
                        found.append(pid)
                    elif name_fallback and (process.info["name"] or "").lower() == (
                        wanted_name
                    ):
                        found.append(pid)
                elif app_id and win_utils.get_app_user_model_id(pid).lower() == (
                    app_id.lower()
                ):
                    found.append(pid)
            except (psutil.Error, OSError):
                continue
        return found

    def _launch_and_track(self, payload: dict) -> None:
        """Запуск из панели: статус «запущено» ставится только по этому процессу."""
        started = time.time()
        pid = self._launch(payload)
        self._record_launch(payload["key"], [pid] if pid else [], started)
        self._apps_signature = None
        self._refresh_apps(force=True)
        # .lnk и UWP раскрывают pid асинхронно — уточняем отложенной проверкой.
        QTimer.singleShot(600, lambda: self._track_extra_pids(payload, started))
        QTimer.singleShot(3000, lambda: self._track_extra_pids(payload, started))

    def _track_extra_pids(self, payload: dict, started: float) -> None:
        key = payload["key"]
        known = {record["pid"] for record in self._launches.get(key, [])}
        pids = self._new_pids(
            self._tracked_exe(payload.get("path") or ""),
            payload.get("app_id") or "",
            started,
            (payload.get("path") or "").lower().endswith(".lnk"),
        )
        for record in self._launches.get(key, []):
            try:  # потомки своего запуска тоже считаются запуском из панели
                pids += [child.pid for child in psutil.Process(record["pid"]).children()]
            except (psutil.Error, OSError):
                continue
        extra = [
            {"pid": pid, "started": started} for pid in pids if pid not in known
        ]
        if not extra:
            return
        self._launches[key] = self._launches.get(key, []) + extra
        self._save_launches()
        self._apps_signature = None
        self._refresh_apps(force=True)

    def _on_item_clicked(self, item: DockItem) -> None:
        payload = item.payload
        windows = payload.get("windows") or []
        if not payload.get("running"):
            self._launch_and_track(payload)
            return
        if payload.get("active"):
            for window in windows:
                win_utils.minimize_window(window["hwnd"])
            return
        if len(windows) > 1:
            self._show_windows_menu(windows, item)
            return
        if windows:
            win_utils.activate_window(windows[0]["hwnd"])

    def _show_windows_menu(self, windows: list[dict], item: DockItem) -> None:
        self._paused = True
        try:
            menu = QMenu(self)
            for window in windows:
                action = menu.addAction(window["title"][:80] or "Окно")
                action.triggered.connect(
                    lambda _=False, hwnd=window["hwnd"]: win_utils.activate_window(hwnd)
                )
            menu.exec(item.mapToGlobal(item.rect().center()))
        finally:
            self._paused = False
            self._apps_signature = None
            self._schedule_collapse()

    def _on_item_context(self, item: DockItem, position) -> None:
        payload = item.payload
        self._paused = True
        try:
            menu = QMenu(self)
            if payload.get("running"):
                show = menu.addAction("Показать окна")
                show.triggered.connect(
                    lambda: QTimer.singleShot(
                        0,
                        lambda: self._show_windows_menu(payload.get("windows") or [], item),
                    )
                )
            else:
                run = menu.addAction("Запустить")
                run.triggered.connect(lambda: self._launch_and_track(payload))
            if payload.get("running"):
                close_action = menu.addAction("Закрыть окно")
                close_action.triggered.connect(lambda: self._close_group(payload))
            menu.addSeparator()
            remove_action = menu.addAction("Убрать с панели")
            remove_action.triggered.connect(lambda: self._remove_item(payload))
            menu.exec(position)
        finally:
            self._paused = False
            self._apps_signature = None
            self._schedule_collapse()

    def _remove_item(self, payload: dict) -> None:
        key = payload["key"]
        self.config.pinned = [
            pin for pin in self.config.pinned if self._entry_key(pin) != key
        ]
        self._launches.pop(key, None)
        self._save_launches()
        self.config.save()
        self._apps_signature = None
        self._refresh_apps(force=True)

    def _close_group(self, payload: dict) -> None:
        for window in payload.get("windows") or []:
            win_utils.close_window(window["hwnd"])

    def _add_path(self, path: str) -> None:
        if not path:
            return
        key = path.lower()
        if any(self._entry_key(pin) == key for pin in self.config.pinned):
            return
        name = os.path.splitext(os.path.basename(path))[0]
        self.config.pinned.append({"name": name, "path": path, "app_id": ""})
        self.config.save()
        self._apps_signature = None
        self._refresh_apps(force=True)

    def _on_add_clicked(self, _item: DockItem) -> None:
        self._paused = True
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, "Добавить приложение", "", "Программы (*.exe *.lnk);;Все файлы (*.*)"
            )
        finally:
            self._paused = False
        if path:
            self._add_path(path)

    # --- drag & drop файлов -----------------------------------------------
    # ВАЖНО: события dragEnterEvent/dragMoveEvent/dropEvent приходят только в
    # окно DockWindow. Панель (DockPanel) и элементы (DockItem) — дочерние
    # виджеты: они перекрывают окно и сами перехватывают drag. Поэтому
    # acceptDrops включается им в _build_layout, а события передаются сюда.
    @staticmethod
    def _dragged_apps(event) -> list[str]:
        if not event.mimeData().hasUrls():
            return []
        paths = []
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path.lower().endswith((".exe", ".lnk")):
                paths.append(path)
        return paths

    def _prepare_for_drop(self) -> None:
        """Развернуть свёрнутую панель, чтобы на неё можно было бросить файл.

        Пока идёт перетаскивание, раскрываем панель мгновенно: анимация
        растянула бы приём файла на 200 мс, а курсор уже над панелью.
        """
        self._drop_active = True
        self._collapse_allowed_at = time.monotonic() + 3600
        if not self.isVisible():
            self.show_panel()
        if self._collapse_anim is not None:
            self._collapse_anim.stop()
        self._collapse_target = None
        if self._collapse > 0.0:
            self.collapse = 0.0

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._dragged_apps(event):
            self._prepare_for_drop()
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._dragged_apps(event):
            self._prepare_for_drop()
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._drop_active = False
        self._collapse_allowed_at = time.monotonic() + 1.0
        self._schedule_collapse(400)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = self._dragged_apps(event)
        self._drop_active = False
        self._collapse_allowed_at = time.monotonic() + 1.0
        if not paths:
            event.ignore()
            return
        for path in paths:
            self._add_path(path)
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self._schedule_collapse(600)

    # --- темы ------------------------------------------------------------
    def _resolve_theme(self) -> str:
        mode = str(self.config.get("theme", "system"))
        if mode == "system":
            return "light" if win_utils.system_uses_light_theme() else "dark"
        return mode if mode in THEMES else "dark"

    def apply_theme(self) -> None:
        self._theme_name = self._resolve_theme()
        self.colors = THEMES[self._theme_name]
        self.panel.update()
        for item in getattr(self, "items", []):
            item.update()

    def _poll_system_theme(self) -> None:
        if str(self.config.get("theme", "system")) != "system":
            return
        if self._resolve_theme() != self._theme_name:
            self.apply_theme()

    # --- положение и автоскрытие -----------------------------------------
    def _schedule_reposition(self) -> None:
        if self._reposition_pending:
            return
        self._reposition_pending = True
        QTimer.singleShot(0, self._do_reposition)

    def _do_reposition(self) -> None:
        self._reposition_pending = False
        self.reposition()

    def _desired_size(self) -> tuple[int, int]:
        visible = [item for item in self.items if item not in self._overflow_hidden]
        sizes = [item.width() for item in visible] or [
            int(self.config.get("icon_size", 48)) + 16
        ]
        count = len(sizes)
        along = sum(sizes) + (count - 1) * ITEM_SPACING + 2 * PANEL_PADDING
        across = max(sizes) + 2 * PANEL_PADDING
        if self.side in ("left", "right"):
            panel_w, panel_h = across, along
        else:
            panel_w, panel_h = along, across
        return panel_w + 2 * SHADOW_MARGIN, panel_h + 2 * SHADOW_MARGIN

    def _current_size(self) -> tuple[int, int]:
        full_width, full_height = self._desired_size()
        progress = self._collapse
        if progress <= 0.001:
            return full_width, full_height
        if self.side in ("bottom", "top"):
            height = full_height + (BAR_THICKNESS - full_height) * progress
            return full_width, max(BAR_THICKNESS, int(round(height)))
        width = full_width + (BAR_THICKNESS - full_width) * progress
        return max(BAR_THICKNESS, int(round(width))), full_height

    def reposition(self) -> None:
        screens = QApplication.screens()
        if not screens:
            return
        index = max(0, min(int(self.config.get("monitor", 0)), len(screens) - 1))
        geo = screens[index].availableGeometry()
        self.resize(*self._current_size())
        width, height = self.width(), self.height()
        offset = int(self.config.get("offset", 0))
        if self.side == "bottom":
            x = geo.x() + (geo.width() - width) // 2
            y = geo.y() + geo.height() - height - offset
        elif self.side == "top":
            x = geo.x() + (geo.width() - width) // 2
            y = geo.y() + offset
        elif self.side == "left":
            x = geo.x() + offset
            y = geo.y() + (geo.height() - height) // 2
        else:
            x = geo.x() + geo.width() - width - offset
            y = geo.y() + (geo.height() - height) // 2
        self.move(int(x), int(y))

    def _near_edge(self, point) -> bool:
        screens = QApplication.screens()
        if not screens:
            return False
        geo = screens[max(0, min(int(self.config.get("monitor", 0)), len(screens) - 1))].availableGeometry()
        if self.side == "bottom":
            return point.y() >= geo.bottom() - 4
        if self.side == "top":
            return point.y() <= geo.top() + 4
        if self.side == "left":
            return point.x() <= geo.left() + 4
        return point.x() >= geo.right() - 4

    def _poll_visibility(self) -> None:
        if not self.config.get("hide_fullscreen", False):
            if self._fs_hidden:
                self.show()
                self._fs_hidden = False
            return
        fullscreen = win_utils.is_fullscreen_foreground()
        if not fullscreen:
            if self._fs_hidden or not self.isVisible():
                self.show()
                self._fs_hidden = False
                self.reposition()
            return
        point = QCursor.pos()
        if self._near_edge(point):
            if not self.isVisible():
                self.show()
                self.reposition()
                self._fs_hidden = False
        elif self.isVisible() and not self.frameGeometry().contains(point):
            self.hide()
            self._fs_hidden = True

    # --- автообновление ---------------------------------------------------
    def auto_check_updates(self) -> None:
        if self.config.get("autoupdate", True):
            self._start_update_check(silent=True)

    def _start_update_check(self, silent: bool = False) -> None:
        self._paused = True
        worker = CheckWorker(
            cfg_mod.GITHUB_REPO,
            cfg_mod.APP_VERSION,
            str(self.config.get("github_token", "")),
        )
        worker.found.connect(lambda update: self._on_update_found(update, silent))
        worker.failed.connect(lambda message: self._on_update_failed(message, silent))
        worker.finished.connect(self._on_update_worker_finished)
        self._check_worker = worker
        self._update_thread = worker
        self._update_worker = worker
        worker.start()

    def _on_update_worker_finished(self) -> None:
        self._paused = False
        self._apps_signature = None

    def _on_update_found(self, update: dict | None, silent: bool) -> None:
        try:
            if not update:
                if not silent:
                    QMessageBox.information(
                        self,
                        "Обновления",
                        f"Установлена последняя версия: {cfg_mod.APP_VERSION}.",
                    )
                return
            answer = QMessageBox.question(
                self,
                "Доступно обновление",
                f"Доступна версия {update['version']}.\nСкачать и установить сейчас?",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._download_update(update)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(
                self, "Обновление", f"Ошибка обновления:\n{exc}"
            )

    def _on_update_failed(self, message: str, silent: bool) -> None:
        if not silent:
            QMessageBox.warning(
                self,
                "Обновления",
                f"Не удалось проверить обновления:\n{message}",
            )

    def _download_update(self, update: dict) -> None:
        try:
            self._paused = True
            # Скачивание идёт в фоне; окно с прогрессом покажем без ожидания.
            self._update_box = QMessageBox(self)
            self._update_box.setWindowTitle("Обновление")
            self._update_box.setIcon(QMessageBox.Icon.Information)
            self._update_box.setText(
                f"Скачивается SkyDock {update['version']}…\n"
                "После загрузки приложение перезапустится автоматически."
            )
            self._update_box.setStandardButtons(QMessageBox.StandardButton.NoButton)
            self._update_box.show()
            worker = DownloadWorker(
                update["url"], str(self.config.get("github_token", ""))
            )
            worker.done.connect(self._on_download_done)
            worker.failed.connect(self._on_download_failed)
            worker.finished.connect(self._on_update_worker_finished)
            self._download_worker = worker
            self._update_thread = worker
            self._update_worker = worker
            worker.start()
        except Exception as exc:  # noqa: BLE001
            self._paused = False
            QMessageBox.warning(
                self, "Обновление", f"Не удалось начать загрузку:\n{exc}"
            )

    def _close_update_box(self) -> None:
        box = getattr(self, "_update_box", None)
        if box is not None:
            box.close()
            self._update_box = None

    def _on_download_done(self, path: str) -> None:
        self._paused = False
        try:
            target = Path(path)
            if not target.exists() or target.stat().st_size <= 0:
                raise updater.UpdateError("Скачанный файл пуст.")
            started = updater.apply_update(target)
        except Exception as exc:  # noqa: BLE001
            self._close_update_box()
            QMessageBox.warning(
                self, "Обновление", f"Не удалось установить обновление:\n{exc}"
            )
            return
        if started:
            self._close_update_box()
            QApplication.quit()

    def _on_download_failed(self, message: str) -> None:
        self._paused = False
        self._close_update_box()
        QMessageBox.warning(self, "Обновление", f"Ошибка загрузки:\n{message}")

    # --- настройки --------------------------------------------------------
    def open_settings(self) -> None:
        self._paused = True
        try:
            dialog = SettingsDialog(self.config, self)
            self._settings_dialog = dialog
            dialog.changed.connect(self._on_settings_changed)
            dialog.check_updates.connect(
                lambda: self._start_update_check(silent=False)
            )
            dialog.adjustSize()
            dialog.position_away_from_dock()
            dialog.exec()
        finally:
            self._settings_dialog = None
            self._paused = False
            self._apps_signature = None
            self._schedule_collapse()

    def _on_settings_changed(self) -> None:
        self.apply_theme()
        self._apply_orientation()
        self._refresh_apps(force=True)
        self.reposition()
        if self._settings_dialog is not None:
            self._settings_dialog.position_away_from_dock(only_if_needed=True)
        if self.config.get("auto_collapse", True):
            self._schedule_collapse(200)
        else:
            self.expand()

    # --- управление из трея ----------------------------------------------
    def show_panel(self) -> None:
        self._collapse_allowed_at = time.monotonic() + 2.0
        self.show()
        self.reposition()
        self.expand()
        self.raise_()

    def toggle_panel(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.show_panel()

    def reload_config(self) -> None:
        self.apply_theme()
        self._apply_orientation()
        self._refresh_apps(force=True)
        self.reposition()

    def restart(self) -> None:
        if getattr(sys, "frozen", False):
            subprocess.Popen([sys.executable])
        else:
            subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve().with_name("main.py"))]
            )
        QApplication.quit()


def create_dock(config: cfg_mod.Config) -> DockWindow:
    return DockWindow(config)
