"""Извлечение и кэширование иконок приложений (WinAPI + Pillow)."""

from __future__ import annotations

import ctypes
import hashlib
from ctypes import wintypes
from pathlib import Path

import win32gui
import win32ui
from PIL import Image

import config as cfg_mod


def resolve_shortcut(path: str) -> str:
    """Вернуть путь к цели ярлыка .lnk (или исходный путь)."""
    if not path.lower().endswith(".lnk"):
        return path
    try:
        import win32com.client

        shell = win32com.client.Dispatch("WScript.Shell")
        target = shell.CreateShortcut(path).TargetPath
        return target or path
    except Exception:  # noqa: BLE001
        return path


def _hicon_to_image(hicon_value: int) -> Image.Image | None:
    info = win32gui.GetIconInfo(hicon_value)
    hbm_color = info[4]
    if not hbm_color:
        return None
    bitmap = win32ui.CreateBitmapFromHandle(hbm_color)
    info_bmp = bitmap.GetInfo()
    bits = bitmap.GetBitmapBits(True)
    image = Image.frombuffer(
        "RGBA",
        (info_bmp["bmWidth"], info_bmp["bmHeight"]),
        bits,
        "raw",
        "BGRA",
        0,
        1,
    ).copy()
    if image.getchannel("A").getextrema()[1] == 0:
        image.putalpha(255)
    return image


def extract_icon_image(path: str, size: int = 256) -> Image.Image | None:
    """Извлечь иконку максимального размера из .exe/.lnk через WinAPI."""
    hicon = wintypes.HICON()
    icon_id = wintypes.UINT()
    count = ctypes.windll.user32.PrivateExtractIconsW(
        path, 0, size, size, ctypes.byref(hicon), ctypes.byref(icon_id), 1, 0
    )
    if count <= 0 or not hicon.value:
        return None
    try:
        return _hicon_to_image(hicon.value)
    except Exception:  # noqa: BLE001
        return None
    finally:
        ctypes.windll.user32.DestroyIcon(hicon)


def icon_path(path: str, size: int = 256) -> Path | None:
    """Путь к PNG-иконке в icons_cache/ (извлекается один раз)."""
    if not path:
        return None
    resolved = resolve_shortcut(path)
    cache_dir = cfg_mod.icons_cache_dir()
    digest = hashlib.sha1(f"{path.lower()}|{size}".encode("utf-8")).hexdigest()[:20]
    target = cache_dir / f"{digest}.png"
    if target.exists():
        return target

    image = None
    for candidate in (path, resolved):
        if not candidate:
            continue
        image = extract_icon_image(candidate, size)
        if image is not None:
            break
    if image is None:
        return None
    try:
        image.save(target, "PNG")
    except OSError:
        return None
    return target
