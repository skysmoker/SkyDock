"""Конфигурация SkyDock: чтение/запись config.json рядом с исполняемым файлом."""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

APP_NAME = "SkyDock"
APP_VERSION = "1.0.6"
APP_USER_MODEL_ID = "SkySmoker.SkyDock"
AUTHOR = "Иван Черкез (@SkySmoker)"
COPYRIGHT = "© Иван Черкез (@SkySmoker), 2026"
GITHUB_REPO = "skysmoker/SkyDock"

DEFAULTS: dict = {
    "layout_version": 3,
    "monitor": 0,
    "side": "bottom",          # bottom | top | left | right
    "offset": 0,               # отступ от края экрана, px
    "icon_size": 48,
    "magnification": 1.65,     # масштаб при наведении
    "theme": "system",         # dark | light | system
    "max_length": 0,           # 0 — авто (доля экрана), иначе px
    "opacity": 0.78,
    "pinned": [],              # [{name, path, app_id?, id?}]
    "launches": {},            # {ключ элемента: [{pid, started}]} — запуски из панели
    "auto_collapse": True,     # сжиматься в тонкую плашку
    "autostart": False,
    "autoupdate": True,
    "hide_fullscreen": False,
    "github_token": "",
}


def app_dir() -> Path:
    """Папка рядом с .exe (portable) или с исходниками при запуске из Python."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def config_path() -> Path:
    return app_dir() / "config.json"


def icons_cache_dir() -> Path:
    path = app_dir() / "icons_cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


class Config:
    """Небольшая обёртка над словарём с автосохранением."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config_path()
        self.data: dict = copy.deepcopy(DEFAULTS)
        self.load()
        if not self.path.exists():
            self.save()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        stored_version = int(raw.get("layout_version", 1))
        for key, default in DEFAULTS.items():
            self.data[key] = raw.get(key, default)
        for key, value in raw.items():
            if key not in self.data:
                self.data[key] = value
        # Миграция: панель теперь прижата к краю (без старого отступа).
        if stored_version < 3:
            self.data["offset"] = 0
            self.data["layout_version"] = 3
            self.save()

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)
        except OSError:
            pass

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, key: str, value, *, save: bool = True) -> None:
        self.data[key] = value
        if save:
            self.save()

    @property
    def pinned(self) -> list[dict]:
        return self.data.setdefault("pinned", [])

    @pinned.setter
    def pinned(self, value: list[dict]) -> None:
        self.data["pinned"] = value
