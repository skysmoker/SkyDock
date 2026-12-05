"""Проверка и установка обновлений с GitHub Releases."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

import httpx

_API = "https://api.github.com/repos/{repo}/releases/latest"


def version_tuple(version: str) -> tuple[int, ...]:
    """'1.2.3' -> (1, 2, 3)."""
    parts = []
    for chunk in version.strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def is_newer(latest: str, current: str) -> bool:
    return version_tuple(latest) > version_tuple(current)


def _headers(token: str = "") -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "SkyDock",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def check_for_update(repo: str, current: str, token: str = "") -> dict | None:
    """Вернуть сведения об обновлении или None, если обновлений нет.

    :raises httpx.HTTPError: при сетевой ошибке.
    """
    with httpx.Client(
        timeout=15, headers=_headers(token), follow_redirects=True
    ) as client:
        response = client.get(_API.format(repo=repo))
        response.raise_for_status()
        data = response.json()

    latest = str(data.get("tag_name", "")).strip()
    if not latest or not is_newer(latest, current):
        return None

    asset = None
    for candidate in data.get("assets", []):
        if str(candidate.get("name", "")).lower().endswith(".exe"):
            asset = candidate
            break
    if asset is None:
        for candidate in data.get("assets", []):
            if candidate.get("browser_download_url"):
                asset = candidate
                break
    if asset is None:
        return None

    return {
        "version": latest.lstrip("vV"),
        "url": asset["browser_download_url"],
        "name": asset.get("name") or "SkyDock-update.exe",
        "notes": data.get("body") or "",
    }


def download_update(url: str, token: str = "") -> Path:
    """Скачать обновление во временный файл и вернуть путь."""
    target = Path(tempfile.gettempdir()) / "SkyDock-update.exe"
    with httpx.Client(
        timeout=120, headers=_headers(token), follow_redirects=True
    ) as client:
        with client.stream("GET", url) as response:
            response.raise_for_status()
            with target.open("wb") as fh:
                for chunk in response.iter_bytes(65536):
                    fh.write(chunk)
    return target


def apply_update(new_exe: Path) -> None:
    """Подменить работающий .exe после выхода и перезапустить приложение."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Обновление доступно только в собранном .exe")

    current = Path(sys.executable)
    bat = Path(tempfile.gettempdir()) / "skydock_update.bat"
    script = (
        "@echo off\r\n"
        ":wait\r\n"
        "timeout /t 1 /nobreak >nul\r\n"
        f'copy /y "{new_exe}" "{current}" >nul 2>&1\r\n'
        "if errorlevel 1 goto wait\r\n"
        f'start "" "{current}"\r\n'
        'del "%~f0"\r\n'
    )
    bat.write_text(script, encoding="ascii")
    subprocess.Popen(
        ["cmd", "/c", str(bat)],
        creationflags=0x08000000,  # CREATE_NO_WINDOW
        close_fds=True,
    )
