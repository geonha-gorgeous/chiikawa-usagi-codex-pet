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
        afinfo = patch.object(installer.subprocess, "run")
        self.check = afinfo.start()
        self.check.return_value.returncode = 0
        self.addCleanup(afinfo.stop)

    def prompts(self):
        return json.loads(self.config.read_text())["hooks"]["UserPromptSubmit"]

    def test_add_optional_cue_update_and_uninstall(self):
        installer.run(self.home, False, self.source)
        self.assertFalse(self.installed.exists())
        self.assertEqual(self.prompts()[0], self.external)
        self.assertEqual(len(self.prompts()), 2)
        self.assertIn("UserPromptSubmit", self.prompts()[1]["hooks"][0]["command"])
        stop = json.loads(self.config.read_text())["hooks"]["Stop"]
        self.assertEqual(len(stop), 1)
        self.assertIn("usagi.py", stop[0]["hooks"][0]["command"])
        self.assertTrue(stop[0]["hooks"][0]["async"])
        self.wav.write_bytes(b"birthday")
        installer.run(self.home, False, self.source)
        installer.run(self.home, False, None)
        self.wav.unlink()
        installer.run(self.home, False, self.source)
        self.assertEqual(self.installed.read_bytes(), b"birthday")
        self.assertEqual(json.loads(self.config.read_text())["hooks"]["Stop"], stop)
        self.assertEqual(len(self.prompts()), 2)
        self.assertIn("UserPromptSubmit", self.prompts()[1]["hooks"][0]["command"])
        installer.run(self.home, True, None)
        self.assertFalse(self.installed.exists())
        self.assertEqual(self.prompts(), [self.external])
        self.assertNotIn("Stop", json.loads(self.config.read_text())["hooks"])

    def test_completion_preserves_other_stop_handlers(self):
        original = {"hooks": {"Stop": [self.external]}}
        self.config.write_text(json.dumps(original))
        installer.run(self.home, False, self.source)
        installer.run(self.home, False, None)
        handlers = json.loads(self.config.read_text())["hooks"]["Stop"]
        self.assertEqual(handlers[0], self.external)
        self.assertEqual(len(handlers), 2)
        installer.run(self.home, True, None)
        self.assertEqual(json.loads(self.config.read_text()), original)

    def test_invalid_optional_cue_does_not_change_installation(self):
        self.wav.write_bytes(b"invalid")
        self.check.side_effect = lambda args, **kwargs: CompletedProcess(
            args, int(args[-1] == str(self.wav)))
        with self.assertRaisesRegex(ValueError, self.wav.name):
            installer.run(self.home, False, self.source)
        self.assertEqual(self.prompts(), [self.external])
        self.assertFalse(self.installed.exists())

    def test_uninstall_keeps_modified_birthday_file(self):
        self.wav.write_bytes(b"birthday")
        installer.run(self.home, False, self.source)
        self.installed.write_bytes(b"local edit")
        installer.run(self.home, True, None)
        self.assertEqual(self.installed.read_bytes(), b"local edit")
        self.assertEqual(self.prompts(), [self.external])

    @patch.object(installer, "build_replay", return_value=b"helper")
    def test_replay_requires_birthday_sound_and_explicit_opt_in(self, build):
        for source in (None, self.source):
            with self.assertRaisesRegex(ValueError, "birthday-spell-v2.wav"):
                installer.run(self.home, False, source, replay=True)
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
        self.assertEqual(record["replay_protocol"], 2)
        self.assertEqual(record["files"][str(installer.REPLAY)], installer.digest(helper.read_bytes()))
        self.assertEqual(len(self.prompts()), 2)
        helper.chmod(0o600)
        installer.run(self.home, False, None, replay=True)
        self.assertEqual(helper.stat().st_mode & 0o777, 0o700)
        installer.run(self.home, True, None)
        self.assertFalse(helper.exists())
        self.assertEqual(self.prompts(), [self.external])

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
        self.assertEqual(helper.read_bytes(), b"helper")
        build.assert_called_once()
        installer.run(self.home, False, None, replay=True)
        self.assertEqual(json.loads(manifest.read_text())["replay_protocol"], 2)
        self.assertEqual(helper.read_bytes(), b"new helper")
        helper.unlink()
        installer.run(self.home, False, None)
        self.assertNotIn("replay_protocol", json.loads(manifest.read_text()))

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
