"""Exercise installer upgrades without touching real sounds, hooks or the user's home."""

import importlib.util
import json
from pathlib import Path
from subprocess import CompletedProcess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("installer", ROOT / "install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class BirthdayInstallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home"
        self.home.mkdir()
        self.source = Path(tmp.name) / "media"
        self.source.mkdir()
        for clip in json.loads((ROOT / "tools/sound-filenames.json").read_text()).values():
            (self.source / clip).write_bytes(b"audio")
        self.wav = self.source / "birthday-spell-v2.wav"
        self.installed = self.home / "chiikawa-usagi/sounds" / self.wav.name
        self.config = self.home / "hooks.json"
        self.external = {"hooks": [{"type": "command", "command": "other-hook"}]}
        self.config.write_text(json.dumps({"hooks": {"UserPromptSubmit": [self.external]}}))
        tools = patch.object(installer, "windows_tool", side_effect=lambda name: str(self.home / name))
        tools.start()
        self.addCleanup(tools.stop)
        commands = patch.object(installer.subprocess, "run")
        self.check = commands.start()
        self.check.return_value.returncode = 0
        self.addCleanup(commands.stop)

    def prompts(self):
        return json.loads(self.config.read_bytes())["hooks"]["UserPromptSubmit"]

    def test_add_optional_cue_update_and_uninstall(self):
        installer.run(self.home, False, self.source)
        self.assertFalse(self.installed.exists())
        self.assertEqual(self.prompts()[0], self.external)
        self.assertEqual(len(self.prompts()), 2)
        self.assertIn("UserPromptSubmit", self.prompts()[1]["hooks"][0]["command"])
        stop = json.loads(self.config.read_bytes())["hooks"]["Stop"]
        self.assertEqual(len(stop), 1)
        self.assertIn("usagi.py", stop[0]["hooks"][0]["command"])
        self.assertTrue(stop[0]["hooks"][0]["async"])
        self.wav.write_bytes(b"birthday")
        installer.run(self.home, False, self.source)
        installer.run(self.home, False, None)
        self.wav.unlink()
        installer.run(self.home, False, self.source)
        self.assertEqual(self.installed.read_bytes(), b"birthday")
        self.assertEqual(json.loads(self.config.read_bytes())["hooks"]["Stop"], stop)
        self.assertEqual(len(self.prompts()), 2)
        self.assertIn("UserPromptSubmit", self.prompts()[1]["hooks"][0]["command"])
        installer.run(self.home, True, None)
        self.assertFalse(self.installed.exists())
        self.assertEqual(self.prompts(), [self.external])
        self.assertNotIn("Stop", json.loads(self.config.read_bytes())["hooks"])

    def test_completion_preserves_other_stop_handlers(self):
        original = {"hooks": {"Stop": [self.external]}}
        self.config.write_text(json.dumps(original))
        installer.run(self.home, False, self.source)
        installer.run(self.home, False, None)
        handlers = json.loads(self.config.read_bytes())["hooks"]["Stop"]
        self.assertEqual(handlers[0], self.external)
        self.assertEqual(len(handlers), 2)
        installer.run(self.home, True, None)
        self.assertEqual(json.loads(self.config.read_bytes()), original)

    def test_invalid_optional_cue_does_not_change_installation(self):
        self.wav.write_bytes(b"invalid")
        self.check.side_effect = lambda args, **kwargs: CompletedProcess(
            args, int(str(self.wav) in args))
        with self.assertRaisesRegex(ValueError, self.wav.name):
            installer.run(self.home, False, self.source)
        self.assertEqual(self.prompts(), [self.external])
        self.assertFalse(self.installed.exists())

    def test_custom_question_wav_is_optional_and_protected(self):
        source = self.source / "red-yaha.wav"
        source.write_bytes(b"custom question")
        installer.run(self.home, False, self.source)
        installed = self.installed.with_name(source.name)
        installer.run(self.home, False, None)
        self.assertEqual(installed.read_bytes(), source.read_bytes())
        installed.write_bytes(b"edited")
        installer.run(self.home, True, None)
        self.assertEqual(installed.read_bytes(), b"edited")

    def test_uninstall_keeps_modified_birthday_file(self):
        self.wav.write_bytes(b"birthday")
        installer.run(self.home, False, self.source)
        self.installed.write_bytes(b"local edit")
        installer.run(self.home, True, None)
        self.assertEqual(self.installed.read_bytes(), b"local edit")
        self.assertEqual(self.prompts(), [self.external])

    @patch.object(installer, "WINDOWS", True)
    def test_windows_install_paths_and_upgrade(self):
        home = self.home / "우사기's $HOME & Codex"
        self.wav.write_bytes(b"birthday")
        with patch.object(installer.sys, "executable", r"C:\Program Files\O'Neil\python.exe"):
            installer.run(home, False, self.source)
            installer.run(home, False, None)
        config = json.loads((home / installer.HOOKS).read_bytes())
        commands = [c.args[0] for c in self.check.call_args_list]
        checks = [cmd for cmd in commands if Path(cmd[0]).name == "ffmpeg.exe"]
        self.assertEqual(len(checks), 13)
        self.assertIn(str(self.wav), checks[-1])
        self.assertEqual(checks[-1][checks[-1].index("-f") + 1], "wav")
        record = json.loads((home / installer.MANIFEST).read_bytes())
        self.assertEqual(record["ffplay"], str(self.home / "ffplay.exe"))
        for event in ("UserPromptSubmit", "PermissionRequest", "PreToolUse", "Stop"):
            groups = config["hooks"][event]
            self.assertEqual(len(groups), 1)
            handler = groups[0]["hooks"][0]
            script = str(home / installer.PACK / "usagi.py").replace("'", "''")
            self.assertEqual(handler["command"],
                             r"& 'C:\Program Files\O''Neil\python.exe' -I -X utf8 "
                             f"'{script}' {event}")
            self.assertTrue(handler["async"])
        installer.run(home, True, None)
        self.assertFalse((home / installer.HOOKS).exists())
        self.assertFalse((home / installer.PACK).exists())

    @patch.object(installer, "WINDOWS", True)
    def test_windows_missing_player_or_mac_replay_leaves_home_untouched(self):
        def missing_player(name):
            if name == "ffplay.exe":
                raise ValueError("Missing ffplay.exe")
            return str(self.home / name)

        installer.windows_tool.side_effect = missing_player
        with self.assertRaisesRegex(ValueError, "ffplay.exe"):
            installer.run(self.home, False, self.source)
        with self.assertRaisesRegex(ValueError, "macOS"):
            installer.run(self.home, False, self.source, replay=True)
        self.assertEqual(self.prompts(), [self.external])
        self.assertFalse((self.home / installer.MANIFEST).exists())

    @unittest.skipIf(installer.WINDOWS, "macOS replay helper")
    @patch.object(installer, "build_replay", return_value=b"helper")
    def test_replay_requires_birthday_sound_and_explicit_opt_in(self, build):
        with self.assertRaisesRegex(ValueError, "birthday-spell-v2.wav"):
            installer.run(self.home, False, self.source, replay=True)
        self.assertFalse((self.home / installer.MANIFEST).exists())
        self.wav.write_bytes(b"birthday")
        installer.run(self.home, False, self.source)
        build.assert_not_called()
        helper = self.home / installer.REPLAY
        self.assertFalse(helper.exists())
        self.assertNotIn("replay_protocol", json.loads((self.home / installer.MANIFEST).read_text()))
        installer.run(self.home, False, None, replay=True)
        self.assertEqual(helper.stat().st_mode & 0o777, 0o700)
        installer.run(self.home, False, None)
        installer.run(self.home, False, self.source)
        build.assert_called_once()
        record = json.loads((self.home / installer.MANIFEST).read_text())
        self.assertEqual(record["replay_protocol"], 3)
        self.assertEqual(record["files"][str(installer.REPLAY)], installer.digest(helper.read_bytes()))
        self.assertEqual(len(self.prompts()), 2)
        helper.chmod(0o600)
        installer.run(self.home, False, None, replay=True)
        self.assertEqual(helper.stat().st_mode & 0o777, 0o700)
        installer.run(self.home, True, None)
        self.assertFalse(helper.exists())
        self.assertEqual(self.prompts(), [self.external])

    @unittest.skipIf(installer.WINDOWS, "macOS replay helper")
    @patch.object(installer, "build_replay", return_value=b"helper")
    def test_replay_protocol_does_not_change_until_the_helper_is_rebuilt(self, build):
        self.wav.write_bytes(b"birthday")
        installer.run(self.home, False, self.source, replay=True)
        manifest = self.home / installer.MANIFEST
        helper = self.home / installer.REPLAY
        record = json.loads(manifest.read_text())
        del record["replay_protocol"]  # Simulate an installation from before synchronized audio.
        manifest.write_text(json.dumps(record))
        build.return_value = b"new helper"
        installer.run(self.home, False, None)
        self.assertEqual(json.loads(manifest.read_text())["replay_protocol"], 1)
        record["replay_protocol"] = 2  # Synchronized birthday, no question support.
        manifest.write_text(json.dumps(record))
        installer.run(self.home, False, None)
        self.assertEqual(json.loads(manifest.read_text())["replay_protocol"], 2)
        self.assertEqual(helper.read_bytes(), b"helper")
        build.assert_called_once()
        installer.run(self.home, False, None, replay=True)
        self.assertEqual(json.loads(manifest.read_text())["replay_protocol"], 3)
        self.assertEqual(helper.read_bytes(), b"new helper")
        helper.unlink()
        installer.run(self.home, False, None)
        self.assertNotIn("replay_protocol", json.loads(manifest.read_text()))

    @unittest.skipIf(installer.WINDOWS, "macOS replay helper")
    @patch.object(installer, "build_replay", return_value=b"helper")
    def test_replay_install_preserves_changes_and_rolls_back_file_mode(self, build):
        self.wav.write_bytes(b"birthday")
        helper = self.home / installer.REPLAY
        installer.run(self.home, False, self.source, replay=True)
        original = installer.replace

        def fail_manifest(path, data, mode=None):
            if path == self.home / installer.MANIFEST:
                raise OSError("manifest unwritable")
            original(path, data, mode)

        helper.chmod(0o600)
        build.return_value = b"updated"
        with patch.object(installer, "replace", side_effect=fail_manifest):
            with self.assertRaisesRegex(OSError, "manifest unwritable"):
                installer.run(self.home, False, None, replay=True)
        self.assertEqual(helper.stat().st_mode & 0o777, 0o600)
        self.assertEqual(helper.read_bytes(), b"helper")
        helper.write_bytes(b"local edit")
        with self.assertRaisesRegex(ValueError, "Locally modified"):
            installer.run(self.home, False, None, replay=True)
        installer.run(self.home, True, None)
        self.assertEqual(helper.read_bytes(), b"local edit")

    @unittest.skipIf(installer.WINDOWS, "macOS replay helper")
    def test_failed_replay_build_leaves_hooks_and_assets_alone(self):
        self.wav.write_bytes(b"birthday")
        with patch.object(installer, "build_replay", side_effect=ValueError("swiftc failed")):
            with self.assertRaisesRegex(ValueError, "swiftc failed"):
                installer.run(self.home, False, self.source, replay=True)
        self.assertEqual(self.prompts(), [self.external])
        self.assertFalse(self.installed.exists())
        self.assertFalse((self.home / installer.REPLAY).exists())


if __name__ == "__main__":
    unittest.main()
