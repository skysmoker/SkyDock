"""Автотесты SkyDock: обновления, конфиг, smoke-тест UI."""

from __future__ import annotations

import os
import sys
import tempfile
import time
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
        self.assertEqual(result["exe_url"], "https://example.com/SkyDock.exe")

    def test_prefers_zip_but_exposes_exe(self):
        payload = {
            "tag_name": "v1.1.0",
            "assets": [
                {"name": "SkyDock.exe", "browser_download_url": "https://e/SkyDock.exe"},
                {"name": "SkyDock-1.1.0-win64.zip",
                 "browser_download_url": "https://e/SkyDock.zip"},
            ],
        }
        with patched_client(FakeClient(response=FakeResponse(200, payload))):
            result = updater.check_for_update("x/y", "1.0.0")
        self.assertTrue(result["url"].endswith(".zip"))
        self.assertTrue(result["exe_url"].endswith(".exe"))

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
        # Запуск без окна консоли: иначе пользователь видит «чёрное» окно.
        kwargs = popen.call_args.kwargs
        self.assertTrue(kwargs["creationflags"] & updater.subprocess.CREATE_NO_WINDOW)
        self.assertIs(kwargs["stdin"], updater.subprocess.DEVNULL)
        self.assertIs(kwargs["stdout"], updater.subprocess.DEVNULL)
        self.assertIs(kwargs["stderr"], updater.subprocess.DEVNULL)

    def test_apply_zip_update_script(self):
        context = tempfile.mkdtemp()
        archive = Path(context) / "SkyDock-update.zip"
        archive.write_bytes(b"PK")
        current = Path(context) / "SkyDock" / "SkyDock.exe"
        current.parent.mkdir()
        current.write_bytes(b"MZ")
        with (
            patch.object(updater.sys, "frozen", True, create=True),
            patch.object(updater.sys, "executable", str(current)),
            patch.object(updater.tempfile, "gettempdir", return_value=context),
            patch.object(updater.subprocess, "Popen") as popen,
        ):
            started = updater.apply_update(archive)
        self.assertTrue(started)
        text = (Path(context) / "skydock_update.bat").read_text(encoding="utf-8")
        self.assertIn("Expand-Archive", text)
        self.assertIn("xcopy /y /e", text)
        self.assertIn("SkyDock\\SkyDock.exe", text)
        self.assertIn(f"PID eq {os.getpid()}", text)
        # Ожидание выхода — отдельный cmd /c в латинице (иначе find.exe
        # зависает в UTF-8-консоли), ограниченное 600 итерациями.
        self.assertIn('cmd /c "for /l %i in (1,1,600)', text)
        self.assertNotIn(":wait", text)
        kwargs = popen.call_args.kwargs
        self.assertTrue(kwargs["creationflags"] & updater.subprocess.CREATE_NO_WINDOW)
        self.assertIs(kwargs["stdout"], updater.subprocess.DEVNULL)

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


class FakeDropEvent:
    """Минимальное событие drag & drop с URL-ами файлов для тестов."""

    def __init__(self, paths):
        from PyQt6.QtCore import QMimeData, QUrl

        self._mime = QMimeData()
        self._mime.setUrls([QUrl.fromLocalFile(path) for path in paths])
        self.accepted = False
        self.ignored = False
        self.action = None

    def mimeData(self):  # noqa: N802
        return self._mime

    def accept(self):
        self.accepted = True

    def ignore(self):
        self.ignored = True

    def acceptProposedAction(self):  # noqa: N802
        self.accepted = True

    def setDropAction(self, action):  # noqa: N802
        self.action = action


def make_drop_event(paths):
    return FakeDropEvent(paths)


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
            patch.object(config_module, "icons_cache_dir", return_value=cache),
            patch.object(win_utils, "is_autostart_enabled", return_value=False),
            patch.object(win_utils, "is_fullscreen_foreground", return_value=False),
        ):
            window = DockWindow(config)
            window.show()
            self.app.processEvents()
            kinds = [item.kind for item in window.items]
            # Стартовое состояние: только служебные кнопки, без приложений.
            self.assertNotIn("app", kinds)
            self.assertIn("settings", kinds)
            self.assertIn("add", kinds)
            self.assertIsNotNone(window._arrow_back)
            dialog = SettingsDialog(config)
            self.assertEqual(dialog.side_combo.count(), 4)
            self.assertTrue(dialog.update_button.isEnabled())
            dialog.close()
            window.close()

    def test_panel_starts_empty_with_add_and_settings(self):
        import config as config_module
        import win_utils
        from dock_window import DockWindow

        context = tempfile.mkdtemp()
        cache = Path(context) / "icons_cache"
        cache.mkdir()
        config = config_module.Config(Path(context) / "config.json")
        config.set("autoupdate", False)
        with (
            patch.object(config_module, "icons_cache_dir", return_value=cache),
            patch.object(win_utils, "is_fullscreen_foreground", return_value=False),
        ):
            window = DockWindow(config)
            self.assertEqual(window._collect_entries(), [])
            window.close()

    def test_added_items_persist_and_are_not_running(self):
        import config as config_module
        from dock_window import DockWindow

        context = tempfile.mkdtemp()
        cache = Path(context) / "icons_cache"
        cache.mkdir()
        path = config_module.Config(Path(context) / "config.json")
        with patch.object(config_module, "icons_cache_dir", return_value=cache):
            window = DockWindow(path)
            window._add_path(r"C:\Windows\System32\notepad.exe")
            self.assertTrue(any("notepad" in pin["path"].lower()
                                for pin in path.pinned))
            entries = window._collect_entries()
            self.assertEqual(len(entries), 1)
            self.assertFalse(entries[0]["running"])  # без запуска из панели
            window.close()

        reloaded = config_module.Config(Path(context) / "config.json")
        self.assertEqual(len(reloaded.pinned), 1)

    def test_status_running_only_for_panel_launches(self):
        import config as config_module
        import win_utils
        from dock_window import DockWindow

        context = tempfile.mkdtemp()
        cache = Path(context) / "icons_cache"
        cache.mkdir()
        config = config_module.Config(Path(context) / "config.json")
        config.set("autoupdate", False)
        with (
            patch.object(config_module, "icons_cache_dir", return_value=cache),
            patch.object(win_utils, "is_fullscreen_foreground", return_value=False),
            patch.object(win_utils, "visible_windows_of_pid", return_value=[]),
            patch("psutil.pid_exists", return_value=True),
            patch("psutil.Process", create=True) as process_cls,
            patch.object(DockWindow, "_launch", return_value=4242),
        ):
            process_cls.return_value.create_time.return_value = time.time()
            window = DockWindow(config)
            window._add_path(r"C:\fake\app.exe")
            entry = window._collect_entries()[0]
            self.assertFalse(entry["running"])

            # Запуск из SkyDock: элемент становится «запущено».
            item = window._app_items[0]
            window._on_item_clicked(item)
            entry = window._collect_entries()[0]
            self.assertTrue(entry["running"])

            # Процесс завершился: статус снимается.
            with patch("psutil.pid_exists", return_value=False):
                entry = window._collect_entries()[0]
                self.assertFalse(entry["running"])

            # Чужие запуски (не из панели) статус не ставят.
            window._record_launch("c:\\other\\app.exe", [123], time.time())
            entry = window._collect_entries()[0]
            self.assertFalse(entry["running"])
            window.close()

    def test_remove_item_clears_state(self):
        import config as config_module
        import win_utils
        from dock_window import DockWindow

        context = tempfile.mkdtemp()
        cache = Path(context) / "icons_cache"
        cache.mkdir()
        config = config_module.Config(Path(context) / "config.json")
        config.set("autoupdate", False)
        with (
            patch.object(config_module, "icons_cache_dir", return_value=cache),
            patch.object(win_utils, "is_fullscreen_foreground", return_value=False),
            patch("psutil.pid_exists", return_value=True),
            patch.object(DockWindow, "_launch", return_value=777),
        ):
            window = DockWindow(config)
            window._add_path(r"C:\fake\app.exe")
            window._on_item_clicked(window._app_items[0])
            payload = window._collect_entries()[0]
            window._remove_item(payload)
            self.assertEqual(config.pinned, [])
            self.assertEqual(window._launches, {})
            window.close()

    def test_drop_expands_collapsed_panel_and_adds_app(self):
        import config as config_module
        import win_utils
        from dock_window import DockWindow

        context = tempfile.mkdtemp()
        cache = Path(context) / "icons_cache"
        cache.mkdir()
        config = config_module.Config(Path(context) / "config.json")
        config.set("autoupdate", False)
        config.set("auto_collapse", True)
        with (
            patch.object(config_module, "icons_cache_dir", return_value=cache),
            patch.object(win_utils, "is_fullscreen_foreground", return_value=False),
        ):
            window = DockWindow(config)
            window.show()
            # Свёрнутая панель: дочерние виджеты скрыты, иначе бросить файл некуда.
            window.set_collapse(1.0)
            self.assertFalse(any(item.isVisible() for item in window._app_items))
            event = make_drop_event([r"C:\Windows\System32\notepad.exe"])
            window.dragEnterEvent(event)
            window.dropEvent(event)
            self.assertTrue(event.accepted)
            self.assertEqual(window.collapse, 0.0)  # панель раскрыта
            self.assertEqual(len(config.pinned), 1)
            self.assertTrue(config.pinned[0]["path"].endswith("notepad.exe"))
            self.assertEqual(len(window._app_items), 1)
            self.assertFalse(window._drop_active)
            window.close()

    def test_panel_forwards_file_drop_to_window(self):
        import config as config_module
        import win_utils
        from dock_window import DockWindow

        context = tempfile.mkdtemp()
        cache = Path(context) / "icons_cache"
        cache.mkdir()
        config = config_module.Config(Path(context) / "config.json")
        config.set("autoupdate", False)
        with (
            patch.object(config_module, "icons_cache_dir", return_value=cache),
            patch.object(win_utils, "is_fullscreen_foreground", return_value=False),
        ):
            window = DockWindow(config)
            self.assertTrue(window.panel.acceptDrops())
            event = make_drop_event([r"C:\Windows\System32\calc.exe"])
            window.panel.dropEvent(event)
            self.assertTrue(event.accepted)
            self.assertTrue(config.pinned[0]["path"].endswith("calc.exe"))
            window.close()


if __name__ == "__main__":
    unittest.main()
