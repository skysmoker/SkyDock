"""Автотесты SkyDock: обновления, конфиг, smoke-тест UI."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

import config as cfg_mod  # noqa: E402
import updater  # noqa: E402


class FakeResponse:
    def __init__(self, status_code: int, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeStream:
    def __init__(self, status_code: int, data: bytes):
        self.status_code = status_code
        self._data = data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_bytes(self, chunk_size: int):
        yield self._data


class FakeClient:
    def __init__(self, response=None, error=None, stream_data=b"", stream_status=200):
        self._response = response
        self._error = error
        self._stream_data = stream_data
        self._stream_status = stream_status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url):
        if self._error is not None:
            raise self._error
        return self._response

    def stream(self, method, url):
        return FakeStream(self._stream_status, self._stream_data)


def patched_client(fake):
    return patch.object(updater, "_client", lambda timeout, token="": fake)


class UpdateTests(unittest.TestCase):
    def test_version_parsing(self):
        self.assertEqual(updater.version_tuple("v1.2.3"), (1, 2, 3))
        self.assertEqual(updater.version_tuple("2"), (2,))
        self.assertTrue(updater.is_newer("1.1.0", "1.0.9"))
        self.assertFalse(updater.is_newer("1.0.0", "1.0.0"))
        self.assertFalse(updater.is_newer("0.9", "1.0"))

    def test_404(self):
        with patched_client(FakeClient(response=FakeResponse(404))):
            with self.assertRaises(updater.UpdateError):
                updater.check_for_update("x/y", "1.0.0")

    def test_403(self):
        with patched_client(FakeClient(response=FakeResponse(403))):
            with self.assertRaises(updater.UpdateError):
                updater.check_for_update("x/y", "1.0.0")

    def test_network_error(self):
        error = httpx.ConnectError("boom")
        with patched_client(FakeClient(error=error)):
            with self.assertRaises(updater.UpdateError):
                updater.check_for_update("x/y", "1.0.0")

    def test_invalid_json(self):
        response = FakeResponse(200, ValueError("bad json"))
        with patched_client(FakeClient(response=response)):
            with self.assertRaises(updater.UpdateError):
                updater.check_for_update("x/y", "1.0.0")

    def test_no_update(self):
        payload = {"tag_name": "v1.0.0", "assets": []}
        with patched_client(FakeClient(response=FakeResponse(200, payload))):
            self.assertIsNone(updater.check_for_update("x/y", "1.0.0"))

    def test_empty_assets(self):
        payload = {"tag_name": "v1.1.0", "assets": []}
        with patched_client(FakeClient(response=FakeResponse(200, payload))):
            with self.assertRaises(updater.UpdateError):
                updater.check_for_update("x/y", "1.0.0")

    def test_valid_update(self):
        payload = {
            "tag_name": "v1.2.0",
            "body": "notes",
            "assets": [
                {
                    "name": "SkyDock.exe",
                    "browser_download_url": "https://example.com/SkyDock.exe",
                }
            ],
        }
        with patched_client(FakeClient(response=FakeResponse(200, payload))):
            result = updater.check_for_update("x/y", "1.0.0")
        self.assertIsNotNone(result)
        self.assertEqual(result["version"], "1.2.0")
        self.assertEqual(result["url"], "https://example.com/SkyDock.exe")

    def test_download_empty(self):
        target = Path(tempfile.gettempdir()) / "SkyDock-update.exe"
        target.unlink(missing_ok=True)
        with patched_client(FakeClient(stream_data=b"")):
            with self.assertRaises(updater.UpdateError):
                updater.download_update("https://example.com/x.exe")

    def test_download_ok(self):
        target = Path(tempfile.gettempdir()) / "SkyDock-update.exe"
        target.unlink(missing_ok=True)
        with patched_client(FakeClient(stream_data=b"MZ" + b"0" * 100)):
            path = updater.download_update("https://example.com/x.exe")
        self.assertTrue(path.exists())
        self.assertGreater(path.stat().st_size, 0)
        path.unlink(missing_ok=True)

    def test_apply_update_bat_script(self):
        context = tempfile.mkdtemp()
        new_exe = Path(context) / "new.exe"
        new_exe.write_bytes(b"MZ")
        current = Path(context) / "SkyDock.exe"
        with (
            patch.object(updater.sys, "frozen", True, create=True),
            patch.object(updater.sys, "executable", str(current)),
            patch.object(updater.tempfile, "gettempdir", return_value=context),
            patch.object(updater.subprocess, "Popen") as popen,
        ):
            started = updater.apply_update(new_exe)
        self.assertTrue(started)
        text = (Path(context) / "skydock_update.bat").read_text(encoding="utf-8")
        self.assertIn("chcp 65001", text)
        self.assertIn(f"PID eq {os.getpid()}", text)
        self.assertIn(str(current), text)
        self.assertIn("Unblock-File", text)
        popen.assert_called_once()

    def test_apply_update_requires_frozen(self):
        with self.assertRaises(RuntimeError):
            updater.apply_update(Path("x.exe"))


class ConfigTests(unittest.TestCase):
    def test_roundtrip(self):
        context = tempfile.mkdtemp()
        path = Path(context) / "config.json"
        config = cfg_mod.Config(path)
        self.assertTrue(path.exists())
        config.set("theme", "dark")
        config.set("offset", 42)
        reloaded = cfg_mod.Config(path)
        self.assertEqual(reloaded.get("theme"), "dark")
        self.assertEqual(reloaded.get("offset"), 42)
        self.assertEqual(reloaded.get("side"), "bottom")

    def test_migration_keeps_unknown(self):
        context = tempfile.mkdtemp()
        path = Path(context) / "config.json"
        path.write_text('{"theme": "light", "custom_key": 7}', encoding="utf-8")
        config = cfg_mod.Config(path)
        self.assertEqual(config.get("theme"), "light")
        self.assertEqual(config.get("custom_key"), 7)
        self.assertIn("icon_size", config.data)
        config.save()
        reloaded = cfg_mod.Config(path)
        self.assertEqual(reloaded.get("custom_key"), 7)


class SmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_dock_and_settings(self):
        import config as config_module
        import win_utils
        from dock_window import DockWindow
        from settings_dialog import SettingsDialog

        context = tempfile.mkdtemp()
        cache = Path(context) / "icons_cache"
        cache.mkdir()
        config = config_module.Config(Path(context) / "config.json")
        config.set("autoupdate", False)
        config.set("theme", "dark")
        with (
            patch.object(win_utils, "group_windows", return_value=[]),
            patch.object(config_module, "icons_cache_dir", return_value=cache),
            patch.object(win_utils, "is_autostart_enabled", return_value=False),
            patch.object(win_utils, "is_fullscreen_foreground", return_value=False),
        ):
            window = DockWindow(config)
            window.show()
            self.app.processEvents()
            self.assertTrue(window.items)
            self.assertIsNotNone(window._arrow_back)
            dialog = SettingsDialog(config)
            self.assertEqual(dialog.side_combo.count(), 4)
            self.assertTrue(dialog.update_button.isEnabled())
            dialog.close()
            window.close()


if __name__ == "__main__":
    unittest.main()
