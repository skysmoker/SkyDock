"""Системные функции Windows: тема, автозапуск, окна, процессы, управление."""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

import psutil
import win32api
import win32con
import win32gui
import win32process
import winreg

AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "SkyDock"
PERSONALIZE_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
)

_EXCLUDED_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "DV2ControlHost",
}
_EXE_CACHE: dict[int, str] = {}
_DWMWA_CLOAKED = 14


# --- тема и автозапуск -----------------------------------------------------
def system_uses_light_theme() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PERSONALIZE_KEY) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return bool(value)
    except OSError:
        return False


def launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    main_py = str(__import__("pathlib").Path(__file__).resolve().with_name("main.py"))
    return f'"{sys.executable}" "{main_py}"'


def is_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY) as key:
            winreg.QueryValueEx(key, AUTOSTART_NAME)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool) -> None:
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE
    ) as key:
        if enabled:
            winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(key, AUTOSTART_NAME)
            except FileNotFoundError:
                pass


# --- процессы и окна -------------------------------------------------------
def _is_cloaked(hwnd: int) -> bool:
    value = wintypes.DWORD(0)
    result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), _DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value)
    )
    return result == 0 and value.value != 0


def process_exe(pid: int) -> str:
    if pid in _EXE_CACHE:
        return _EXE_CACHE[pid]
    try:
        exe = psutil.Process(pid).exe()
    except (psutil.Error, OSError):
        exe = ""
    _EXE_CACHE[pid] = exe
    return exe


def get_app_user_model_id(pid: int) -> str:
    try:
        handle = win32api.OpenProcess(
            win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
    except win32api.error:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(512)
        length = wintypes.UINT(512)
        result = ctypes.windll.kernel32.GetApplicationUserModelIdW(
            int(handle), ctypes.byref(length), buffer
        )
        return buffer.value if result == 0 else ""
    finally:
        win32api.CloseHandle(handle)


def _display_name(exe: str, app_id: str, title: str) -> str:
    base = os.path.basename(exe).lower()
    if exe and base not in ("applicationframehost.exe", "explorer.exe"):
        stem = os.path.splitext(os.path.basename(exe))[0]
        return stem[:1].upper() + stem[1:]
    if app_id:
        core = app_id.split("!")[0].split(".")[-1]
        if core:
            return core
    return (title.split(" - ")[0] or title)[:40]


def collect_windows(own_pid: int | None = None) -> list[dict]:
    """Видимые окна верхнего уровня, сгруппированные по приложению."""
    windows: list[dict] = []
    foreground = win32gui.GetForegroundWindow()

    def _enum(hwnd, _param):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        if win32gui.GetWindowTextLength(hwnd) == 0:
            return True
        ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        if ex_style & win32con.WS_EX_TOOLWINDOW:
            return True
        if win32gui.GetClassName(hwnd) in _EXCLUDED_CLASSES:
            return True
        if _is_cloaked(hwnd):
            return True
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
        except win32gui.error:
            return True
        if not pid or pid == own_pid:
            return True
        exe = process_exe(pid)
        app_id = ""
        if os.path.basename(exe).lower() == "applicationframehost.exe":
            app_id = get_app_user_model_id(pid)
        key = app_id or exe.lower() or f"pid:{pid}"
        if not exe and not app_id:
            return True
        title = win32gui.GetWindowText(hwnd)
        windows.append(
            {
                "hwnd": hwnd,
                "title": title,
                "pid": pid,
                "exe": exe,
                "app_id": app_id,
                "key": key,
                "name": _display_name(exe, app_id, title),
                "active": hwnd == foreground,
            }
        )
        return True

    win32gui.EnumWindows(_enum, None)
    return windows


def group_windows(own_pid: int | None = None) -> list[dict]:
    """Сгруппировать окна по ключу приложения, сохраняя порядок появления."""
    groups: dict[str, dict] = {}
    for window in collect_windows(own_pid):
        group = groups.get(window["key"])
        if group is None:
            group = {
                "key": window["key"],
                "name": window["name"],
                "exe": window["exe"],
                "app_id": window["app_id"],
                "windows": [],
                "active": False,
            }
            groups[window["key"]] = group
        group["windows"].append(window)
        group["active"] = group["active"] or window["active"]
        if window["active"]:
            group["name"] = window["name"]
    return list(groups.values())


def foreground_hwnd() -> int:
    return win32gui.GetForegroundWindow()


def _force_foreground(hwnd: int) -> None:
    target_thread = win32process.GetWindowThreadProcessId(hwnd)[0]
    current = win32gui.GetForegroundWindow()
    current_thread = (
        win32process.GetWindowThreadProcessId(current)[0] if current else 0
    )
    attached = False
    if current_thread and current_thread != target_thread:
        attached = bool(
            ctypes.windll.user32.AttachThreadInput(
                current_thread, target_thread, True
            )
        )
    try:
        win32gui.SetForegroundWindow(hwnd)
    except win32gui.error:
        win32gui.BringWindowToTop(hwnd)
    finally:
        if attached:
            ctypes.windll.user32.AttachThreadInput(
                current_thread, target_thread, False
            )


def activate_window(hwnd: int) -> None:
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        _force_foreground(hwnd)
    except win32gui.error:
        pass


def minimize_window(hwnd: int) -> None:
    try:
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
    except win32gui.error:
        pass


def close_window(hwnd: int) -> None:
    try:
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    except win32gui.error:
        pass


def is_fullscreen_foreground() -> bool:
    """Активное окно занимает весь монитор (игры, видео)."""
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        return False
    try:
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        monitor = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
        info = win32api.GetMonitorInfo(monitor)["Monitor"]
    except win32gui.error:
        return False
    return (
        left <= info[0] and top <= info[1] and right >= info[2] and bottom >= info[3]
    )
