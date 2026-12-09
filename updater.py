"""Проверка и установка обновлений с GitHub Releases."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

import httpx

_API = "https://api.github.com/repos/{repo}/releases/latest"


def log_update_error(error: BaseException) -> None:
    """Записать трассировку ошибки обновления в update.log рядом с .exe."""
    base = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent
    )
    try:
        with open(base / "update.log", "a", encoding="utf-8") as fh:
            fh.write(traceback.format_exc())
            fh.write(f"\n{type(error).__name__}: {error}\n\n")
    except OSError:
        pass


class UpdateError(Exception):
    """Понятная ошибка проверки/загрузки/установки обновления."""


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


def _client(timeout: float, token: str = "") -> httpx.Client:
    return httpx.Client(
        timeout=timeout, headers=_headers(token), follow_redirects=True
    )


def check_for_update(repo: str, current: str, token: str = "") -> dict | None:
    """Вернуть сведения об обновлении или None, если обновлений нет.

    :raises UpdateError: при ошибке сети, HTTP-коде или отсутствии ассетов.
    """
    try:
        with _client(15, token) as client:
            response = client.get(_API.format(repo=repo))
    except httpx.HTTPError as exc:
        raise UpdateError(f"Сетевая ошибка: {exc}") from exc

    if response.status_code == 404:
        raise UpdateError("Релизы не найдены (404): репозиторий или релиз отсутствует.")
    if response.status_code == 403:
        raise UpdateError("GitHub ограничил запросы (403). Попробуйте позже.")
    if response.status_code >= 400:
        raise UpdateError(f"GitHub вернул ошибку {response.status_code}.")

    try:
        data = response.json()
    except ValueError as exc:
        raise UpdateError("GitHub вернул некорректный ответ.") from exc
    if not isinstance(data, dict):
        raise UpdateError("GitHub вернул некорректный ответ.")

    latest = str(data.get("tag_name", "")).strip()
    if not latest:
        raise UpdateError("В релизе не указана версия.")
    if not is_newer(latest, current):
        return None

    assets = data.get("assets") or []
    if not assets:
        raise UpdateError("В последнем релизе нет файлов для скачивания.")

    asset = None
    for candidate in assets:
        if str(candidate.get("name", "")).lower().endswith(".zip"):
            asset = candidate
            break
    if asset is None:
        for candidate in assets:
            if str(candidate.get("name", "")).lower().endswith(".exe"):
                asset = candidate
                break
    if asset is None:
        for candidate in assets:
            if candidate.get("browser_download_url"):
                asset = candidate
                break
    if asset is None or not asset.get("browser_download_url"):
        raise UpdateError("В релизе не найден файл обновления .exe.")

    return {
        "version": latest.lstrip("vV"),
        "url": asset["browser_download_url"],
        "name": asset.get("name") or "SkyDock-update.exe",
        "exe_url": _asset_url(assets, ".exe"),
        "notes": data.get("body") or "",
    }


def _asset_url(assets: list, suffix: str) -> str:
    for candidate in assets:
        if str(candidate.get("name", "")).lower().endswith(suffix):
            return str(candidate.get("browser_download_url") or "")
    return ""


def remove_zone_identifier(path: Path) -> None:
    """Удалить метку «Получено из интернета» (ADS Zone.Identifier)."""
    for suffix in (":Zone.Identifier", ":Zone.Identifier:$DATA"):
        try:
            os.remove(f"{path}{suffix}")
        except (FileNotFoundError, OSError):
            continue


def download_update(url: str, token: str = "") -> Path:
    """Скачать обновление во временный файл и вернуть путь.

    :raises UpdateError: если файл не скачан или пуст.
    """
    suffix = ".zip" if url.split("?")[0].lower().endswith(".zip") else ".exe"
    target = Path(tempfile.gettempdir()) / f"SkyDock-update{suffix}"
    try:
        with _client(120, token) as client:
            with client.stream("GET", url) as response:
                if response.status_code >= 400:
                    raise UpdateError(
                        f"Не удалось скачать обновление: HTTP {response.status_code}."
                    )
                with target.open("wb") as fh:
                    for chunk in response.iter_bytes(65536):
                        fh.write(chunk)
    except httpx.HTTPError as exc:
        raise UpdateError(f"Ошибка загрузки: {exc}") from exc
    except OSError as exc:
        raise UpdateError(f"Не удалось сохранить файл: {exc}") from exc

    if not target.exists() or target.stat().st_size <= 0:
        raise UpdateError("Скачанный файл пуст.")
    remove_zone_identifier(target)
    return target


def _apply_zip_update(archive: Path) -> bool:
    """Распаковать ZIP-обновление (onedir) поверх папки приложения."""
    current = Path(sys.executable)
    destination = current.parent
    pid = os.getpid()
    bat = Path(tempfile.gettempdir()) / "skydock_update.bat"
    # Архив может содержать файлы и в корне, и во вложенной папке SkyDock/.
    # Ожидание выхода приложения. find.exe в UTF-8-консоли (chcp 65001) иногда
    # оставляет незавершённый поток и cmd зависает, поэтому ожидание вынесено
    # в отдельный cmd /c в латинице (ANSI-кодовая страница — код выхода
    # find.exe ошибочно принимается за код cmd) и ограничено по времени.
    wait = (
        "for /l %i in (1,1,600) do ("
        f'tasklist /FI ""PID eq {pid}"" /NH 2>nul | find ""{pid}"" >nul '
        "&& (ping -n 2 127.0.0.1 >nul) || exit /b 0"
        ")"
    )
    script = (
        "@echo off\r\n"
        f'set "ZIP={archive}"\r\n'
        f'set "DEST={destination}"\r\n'
        f'set "EXE={current}"\r\n'
        f'set "UNPACK={archive.parent / "skydock_unpack"}"\r\n'
        f'cmd /c "{wait}"\r\n'
        ":unpack\r\n"
        'if exist "%UNPACK%" rmdir /s /q "%UNPACK%"\r\n'
        "powershell -NoProfile -ExecutionPolicy Bypass "
        "-Command \"Expand-Archive -LiteralPath '%ZIP%' "
        "-DestinationPath '%UNPACK%' -Force\" >nul 2>&1\r\n"
        "if errorlevel 1 (\r\n"
        "  timeout /t 2 /nobreak >nul\r\n"
        "  goto unpack\r\n"
        ")\r\n"
        'set "SRC=%UNPACK%"\r\n'
        'if exist "%UNPACK%\\SkyDock\\SkyDock.exe" set "SRC=%UNPACK%\\SkyDock"\r\n'
        "xcopy /y /e /i /q /h \"%SRC%\\*\" \"%DEST%\\\" >nul 2>&1\r\n"
        'rmdir /s /q "%UNPACK%" >nul 2>&1\r\n'
        'powershell -NoProfile -ExecutionPolicy Bypass '
        "-Command \"Unblock-File -LiteralPath '%EXE%'\" >nul 2>&1\r\n"
        'start "" "%EXE%"\r\n'
        'del "%~f0"\r\n'
    )
    try:
        bat.write_text(script, encoding="utf-8")
    except OSError as exc:
        raise UpdateError(f"Не удалось создать скрипт обновления: {exc}") from exc
    _spawn_installer(bat)
    return True


def _spawn_installer(bat: Path) -> None:
    """Запустить скрипт-установщик скрыто, без окна консоли.

    DETACHED_PROCESS уводит процесс из дерева приложения — его не завершит
    закрытие SkyDock, и он переживёт выход программы; CREATE_NO_WINDOW
    не показывает консоль вообще, поэтому «чёрное» окно не появляется.
    """
    creationflags = (
        getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    try:
        subprocess.Popen(
            ["cmd", "/c", str(bat)],
            creationflags=creationflags,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    except OSError as exc:
        raise UpdateError(f"Не удалось запустить обновление: {exc}") from exc


def apply_update(new_exe: Path) -> bool:
    """Подменить работающий .exe после выхода и перезапустить приложение.

    Возвращает True, если скрипт-установщик успешно запущен.
    """
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Обновление доступно только в собранном .exe")

    new_exe = Path(new_exe)
    if not new_exe.exists() or new_exe.stat().st_size <= 0:
        raise UpdateError("Файл обновления не найден или пуст.")
    if new_exe.suffix.lower() == ".zip":
        return _apply_zip_update(new_exe)

    current = Path(sys.executable)
    pid = os.getpid()
    bat = Path(tempfile.gettempdir()) / "skydock_update.bat"
    script = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        f'set "NEW={new_exe}"\r\n'
        f'set "OLD={current}"\r\n'
        ":wait\r\n"
        f'tasklist /FI "PID eq {pid}" /NH 2>nul | find "{pid}" >nul\r\n'
        "if not errorlevel 1 (\r\n"
        "  timeout /t 1 /nobreak >nul\r\n"
        "  goto wait\r\n"
        ")\r\n"
        ":copy\r\n"
        'copy /y "%NEW%" "%OLD%" >nul 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        "  timeout /t 1 /nobreak >nul\r\n"
        "  goto copy\r\n"
        ")\r\n"
        'powershell -NoProfile -ExecutionPolicy Bypass '
        "-Command \"Unblock-File -LiteralPath '%OLD%'\" >nul 2>&1\r\n"
        # Не ждём дочерний процесс: при закрытом стандартном вводе cmd без
        # /c завершается сразу, а exe продолжает работать сам.
        'start "" /b "%OLD%" >nul 2>&1\r\n'
        'del "%~f0"\r\n'
    )
    try:
        bat.write_text(script, encoding="utf-8")
    except OSError as exc:
        raise UpdateError(f"Не удалось создать скрипт обновления: {exc}") from exc

    _spawn_installer(bat)
    return True
