"""Exercise the shipped pack in a disposable Codex home without playing audio."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "sounds"
CLIPS = json.loads((BUNDLE / "sha256.json").read_bytes())


class BundledInstallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "우사기's Codex"
        self.home.mkdir()
        self.pack = self.home / "chiikawa-usagi"
        self.record = self.pack / "install.json"
        self.config = self.home / "hooks.json"
        self.other = {"hooks": [{"type": "command", "command": "other-hook"}]}
        self.original = {"hooks": {"Stop": [self.other]}}
        self.config.write_bytes(json.dumps(self.original).encode())

    def cli(self, *args, script=ROOT / "install.py", fail=False):
        # Force the no-FFmpeg path even on runners that have ffplay.exe.
        env = dict(os.environ, CODEX_HOME=str(self.home), PATH="", SDL_AUDIODRIVER="dummy")
        result = subprocess.run([sys.executable, "-IB", script, *args], cwd=script.parent,
                                env=env, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 1 if fail else 0, result.stderr)
        return result

    def snapshot(self):
        return {p.relative_to(self.home): p.read_bytes()
                for p in self.home.rglob("*") if p.is_file()}

    def test_default_install_list_reinstall_and_remove(self):
        self.cli()
        record = json.loads(self.record.read_bytes())
        self.assertTrue(record["bundled"] and record["birthday"] and record["audio"])
        if sys.platform == "win32":
            self.assertEqual(record["windows_player"], "wpf")
        for name in ("pet.json", "spritesheet.webp"):
            self.assertEqual((self.home / "pets/usagi" / name).read_bytes(),
                             (ROOT / "pet/usagi" / name).read_bytes())
        self.assertEqual(len(CLIPS), 14)
        self.assertIn("red-yaha.wav", CLIPS)
        listed = self.cli("--list", script=self.pack / "usagi.py")
        self.assertCountEqual(listed.stdout.decode().splitlines(), CLIPS.keys())
        for name in CLIPS:
            self.assertEqual((self.pack / "sounds" / name).read_bytes(), (BUNDLE / name).read_bytes())
        hooks = json.loads(self.config.read_bytes())["hooks"]
        self.assertEqual(set(hooks), {"UserPromptSubmit", "Stop", "PreToolUse", "PermissionRequest"})
        for event, groups in hooks.items():
            self.assertEqual(groups[:-1], self.original["hooks"].get(event, []))
            handler, = groups[-1]["hooks"]
            self.assertTrue(handler["async"])
            self.assertIn("usagi.py", handler["command"])
            self.assertTrue(handler["command"].endswith(" " + event))
        installed = self.snapshot()
        self.cli()
        self.assertEqual(self.snapshot(), installed)
        self.cli("--pet-only", fail=True)
        self.assertEqual(self.snapshot(), installed)
        self.cli("--uninstall")
        self.assertEqual(json.loads(self.config.read_bytes()), self.original)
        self.assertEqual(set(self.snapshot()), {Path("hooks.json")})

    def test_upgrade_adds_red_question_voice_without_duplicating_hooks(self):
        self.cli()
        cue = self.pack / "sounds/red-yaha.wav"
        record = json.loads(self.record.read_bytes())
        record["files"].pop(str(cue.relative_to(self.home)))
        cue.unlink()
        self.record.write_bytes(json.dumps(record).encode())
        hooks = self.config.read_bytes()
        self.cli()
        self.assertEqual(cue.read_bytes(), (BUNDLE / cue.name).read_bytes())
        self.assertEqual(self.config.read_bytes(), hooks)
        self.cli("--uninstall")
        self.assertFalse(cue.exists())

    def test_pet_only_then_enable_sounds(self):
        original = self.config.read_bytes()
        self.cli("--pet-only")
        self.assertTrue((self.home / "pets/usagi/spritesheet.webp").is_file())
        self.assertFalse((self.pack / "sounds").exists())
        self.assertFalse((self.pack / "usagi.py").exists())
        self.assertEqual(self.config.read_bytes(), original)
        self.cli()
        self.assertTrue(json.loads(self.record.read_bytes())["bundled"])

    def test_legacy_custom_pack_survives_until_explicit_switch(self):
        custom = self.tmp / "custom"
        custom.mkdir()
        for name in CLIPS:
            if name.endswith(".mp3"):
                (custom / name).write_bytes(b"custom " + name.encode())
        spec = importlib.util.spec_from_file_location("installer", ROOT / "install.py")
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        # Only fake the decoder/player checks for this synthetic custom pack.
        with patch.dict(os.environ, CODEX_HOME=str(self.home)), \
                patch.object(installer, "windows_tool", side_effect=lambda name: str(custom / name)), \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)), \
                patch.object(sys, "argv", ["install.py", "--sounds", str(custom)]):
            installer.main()
            record = json.loads(self.record.read_bytes())
            self.assertFalse(record.pop("bundled"))
            self.record.write_bytes(json.dumps(record).encode())  # Pre-bundle installer.
            with patch.object(sys, "argv", ["install.py"]):
                installer.main()
        for path in custom.iterdir():
            self.assertEqual((self.pack / "sounds" / path.name).read_bytes(), path.read_bytes())
        self.assertFalse((self.pack / "sounds/birthday-spell-v2.wav").exists())
        self.cli("--sounds", "./sounds")
        self.assertTrue(json.loads(self.record.read_bytes())["bundled"])
        for name in CLIPS:
            self.assertEqual((self.pack / "sounds" / name).read_bytes(), (BUNDLE / name).read_bytes())

    def test_invalid_bundle_leaves_existing_install_untouched(self):
        self.cli()
        before = self.snapshot()
        script = self.tmp / "install.py"
        shutil.copyfile(ROOT / "install.py", script)
        shutil.copytree(ROOT / "hooks", self.tmp / "hooks")
        shutil.copytree(ROOT / "pet", self.tmp / "pet")
        folder = shutil.copytree(BUNDLE, self.tmp / "sounds")
        for name, data in (("birthday-spell-v2.wav", None), ("puriyaha.mp3", b"damaged"),
                           ("red-yaha.wav", None), ("red-yaha.wav", b"damaged")):
            with self.subTest(clip=name):
                path = folder / name
                if data is None:
                    path.unlink()
                else:
                    path.write_bytes(data)
                self.assertIn(name.encode(), self.cli(script=script, fail=True).stderr)
                self.assertEqual(self.snapshot(), before)
                shutil.copyfile(BUNDLE / name, path)


if __name__ == "__main__":
    unittest.main()
