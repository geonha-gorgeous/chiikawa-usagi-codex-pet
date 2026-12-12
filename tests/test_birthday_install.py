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
        self.assertEqual(self.prompts(), [self.external])
        self.wav.write_bytes(b"birthday")
        installer.run(self.home, False, self.source)
        installer.run(self.home, False, None)
        self.wav.unlink()
        installer.run(self.home, False, self.source)
        self.assertEqual(self.installed.read_bytes(), b"birthday")
        self.assertEqual(len(self.prompts()), 2)
        self.assertIn("UserPromptSubmit", self.prompts()[1]["hooks"][0]["command"])
        installer.run(self.home, True, None)
        self.assertFalse(self.installed.exists())
        self.assertEqual(self.prompts(), [self.external])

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


if __name__ == "__main__":
    unittest.main()
