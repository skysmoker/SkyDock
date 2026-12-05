"""Фоновые потоки проверки и загрузки обновлений."""

from __future__ import annotations

from PyQt6.QtCore import QThread, pyqtSignal

import updater


class CheckWorker(QThread):
    found = pyqtSignal(object)  # dict | None
    failed = pyqtSignal(str)

    def __init__(self, repo: str, current: str, token: str = "") -> None:
        super().__init__()
        self._repo = repo
        self._current = current
        self._token = token

    def run(self) -> None:
        try:
            result = updater.check_for_update(
                self._repo, self._current, self._token
            )
        except Exception as exc:  # noqa: BLE001
            updater.log_update_error(exc)
            self.failed.emit(str(exc))
        else:
            self.found.emit(result)


class DownloadWorker(QThread):
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, url: str, token: str = "") -> None:
        super().__init__()
        self._url = url
        self._token = token

    def run(self) -> None:
        try:
            path = updater.download_update(self._url, self._token)
        except Exception as exc:  # noqa: BLE001
            updater.log_update_error(exc)
            self.failed.emit(str(exc))
        else:
            self.done.emit(str(path))
