"""Test Windows replay installation in a private home without opening a window."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("installer", ROOT / "install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class WindowsReplayInstallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home = root / "우사기's $HOME"
        self.home.mkdir()
        self.pack = self.home / "chiikawa-usagi"
        self.hooks = self.home / "hooks.json"
        self.record = self.pack / "install.json"
        self.source = root / "source"
        for name in ("hooks/usagi.py", "pet/usagi/pet.json", "pet/usagi/spritesheet.webp",
                     "tools/sound-filenames.json"):
            dest = self.source / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        self.helper = self.source / "hooks/UsagiQuestion.cs"
        self.frames = self.source / "pet/usagi/waiting.png"
        self.helper.write_bytes(b"test code")
        self.frames.write_bytes(b"test frames")
        for mock in (patch.multiple(installer, WINDOWS=True, ROOT=self.source),
                     patch.dict(os.environ, PATH="")):
            mock.start()
            self.addCleanup(mock.stop)

    def snapshot(self):
        return {p.relative_to(self.home): p.read_bytes()
                for p in self.home.rglob("*") if p.is_file()}

    def assert_replay(self):
        record = json.loads(self.record.read_bytes())
        self.assertIs(record["windows_question_replay"], True)
        self.assertNotIn("replay_protocol", record)
        for source in (self.helper, self.frames):
            installed = self.pack / source.name
            self.assertEqual(installed.read_bytes(), source.read_bytes())
            key = str(installed.relative_to(self.home))
            self.assertEqual(record["files"][key], hashlib.sha256(source.read_bytes()).hexdigest())

    def test_opt_in_upgrade_and_remove_without_ffmpeg(self):
        installer.run(self.home, False, None)
        hooks = self.hooks.read_bytes()
        self.assertNotIn("windows_question_replay", json.loads(self.record.read_bytes()))
        for source in (self.helper, self.frames):
            self.assertFalse((self.pack / source.name).exists())
        installer.run(self.home, False, None, replay=True)
        self.assert_replay()
        self.assertEqual(json.loads(self.record.read_bytes())["windows_player"], "wpf")
        self.assertTrue((self.pack / "sounds/red-yaha.wav").is_file())
        self.helper.write_bytes(b"updated helper")
        installer.run(self.home, False, None)
        self.assert_replay()
        self.frames.write_bytes(b"updated frames")
        installer.run(self.home, False, None, replay=True)
        self.assert_replay()
        self.assertEqual(self.hooks.read_bytes(), hooks)
        installer.run(self.home, True, None)
        self.assertEqual(self.snapshot(), {})

    def test_custom_pack_without_either_wav(self):
        custom = self.source / "custom"
        custom.mkdir()
        for name in json.loads((ROOT / "tools/sound-filenames.json").read_bytes()).values():
            (custom / name).write_bytes(b"audio")
        with patch.object(installer, "windows_tool", side_effect=lambda name: str(self.source / name)), \
                patch.object(installer.subprocess, "run") as run:
            run.return_value.returncode = 0
            installer.run(self.home, False, custom, replay=True)
        self.assert_replay()
        self.assertEqual(list((self.pack / "sounds").glob("*.wav")), [])

    def test_modified_assets_are_kept_on_update_and_uninstall(self):
        installer.run(self.home, False, None, replay=True)
        for source in (self.helper, self.frames):
            (self.pack / source.name).write_bytes(b"local edit")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Locally modified"):
            installer.run(self.home, False, None)
        self.assertEqual(self.snapshot(), before)
        installer.run(self.home, True, None)
        for source in (self.helper, self.frames):
            self.assertEqual((self.pack / source.name).read_bytes(), b"local edit")

    def test_failed_install_does_not_change_the_home(self):
        with self.assertRaisesRegex(ValueError, "pet-only"):
            installer.run(self.home, False, None, replay=True, pet_only=True)
        with self.assertRaisesRegex(ValueError, "uninstall"):
            installer.run(self.home, True, None, replay=True)
        self.assertEqual(self.snapshot(), {})
        installer.run(self.home, False, None)
        before = self.snapshot()
        self.frames.unlink()
        with self.assertRaises(FileNotFoundError):
            installer.run(self.home, False, None, replay=True)
        self.assertEqual(self.snapshot(), before)

    def test_existing_helper_is_not_adopted_or_removed(self):
        self.pack.mkdir()
        shutil.copyfile(self.helper, self.pack / self.helper.name)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Existing helper"):
            installer.run(self.home, False, None, replay=True)
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
