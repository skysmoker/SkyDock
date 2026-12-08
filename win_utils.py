"""Системные функции Windows: тема, автозапуск, окна и процессы, управление окнами."""

from __future__ import annotations

import ctypes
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
def process_create_time(pid: int) -> float | None:
    """Время запуска процесса (для проверки, что pid не был переиспользован)."""
    try:
        return float(psutil.Process(pid).create_time())
    except (psutil.Error, OSError):
        return None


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


def visible_windows_of_pid(pid: int) -> list[dict]:
    """Видимые окна одного процесса — только его, без обхода окон Windows."""
    if pid <= 0:
        return []
    try:
        threads = [thread.id for thread in psutil.Process(pid).threads()]
    except (psutil.Error, OSError):
        return []
    foreground = win32gui.GetForegroundWindow()
    found: list[dict] = []

    def _enum(hwnd, _param):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        if win32gui.GetWindowTextLength(hwnd) == 0:
            return True
        if win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW:
            return True
        found.append({"hwnd": hwnd, "title": win32gui.GetWindowText(hwnd),
                      "active": hwnd == foreground})
        return True

    for thread_id in threads:
        try:
            win32gui.EnumThreadWindows(thread_id, _enum, None)
        except win32gui.error:
            continue
    return found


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
