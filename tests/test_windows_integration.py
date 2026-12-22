"""Exercise the installed Windows hooks in PowerShell with silent, generated audio."""

from contextlib import closing
import ctypes
import json
import os
from pathlib import Path
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which("powershell.exe") or shutil.which("pwsh.exe")


@unittest.skipUnless(sys.platform == "win32", "Requires Windows PowerShell and WPF")
class WindowsBundledTest(unittest.TestCase):
    def test_without_ffmpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "우사기's $HOME & Codex"
            env = dict(os.environ, CODEX_HOME=str(home), PATH=os.environ["SystemRoot"])
            install = (sys.executable, ROOT / "install.py")
            subprocess.run(install, cwd=tmp, env=env, check=True, capture_output=True, timeout=30)
            pack = home / "chiikawa-usagi"
            self.assertEqual(json.loads((pack / "install.json").read_bytes())["windows_player"], "wpf")
            hook = runpy.run_path(str(pack / "usagi.py"))
            devices = ctypes.windll.winmm.waveOutGetNumDevs()
            # Exercise both bundled formats with no audible output. SDL's dummy
            # driver applies to ffplay only, not the native Windows media player.
            self.assertEqual(hook["QUESTION"], "red-yaha.wav")
            for name in (hook["BIRTHDAY"], hook["QUESTION"], hook["COMPLETION"]):
                self.assertTrue((pack / "sounds" / name).is_file(), name)
                command = hook["playback_command"](name, "0")
                self.assertEqual(Path(command[0]).name.lower(), "powershell.exe")
                result = subprocess.run(command, cwd=tmp, env=env, capture_output=True, timeout=8)
                # Server VMs can have no audio output. Require a specific device
                # failure there; a bad URI, format or script must still fail CI.
                if devices == 0 and result.returncode == 1 and result.stderr.strip() == b"WPF HRESULT 0xC00D11BA":
                    print(f"{name}: WPF reported no sound device (0xC00D11BA)")
                else:
                    self.assertEqual(result.returncode, 0, (name, devices, result.stderr))
                    print(f"{name}: WPF MediaEnded")
            subprocess.run([*install, "--uninstall"], cwd=tmp, env=env, check=True, capture_output=True)
            self.assertFalse(pack.exists())


@unittest.skipUnless(sys.platform == "win32" and POWERSHELL and shutil.which("ffmpeg.exe")
                     and shutil.which("ffplay.exe"), "Requires Windows, PowerShell and FFmpeg with ffplay")
class WindowsIntegrationTest(unittest.TestCase):
    def test_bundled_previews(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "우사기's Codex"
            env = dict(os.environ, CODEX_HOME=str(home), SDL_AUDIODRIVER="dummy")
            script = home / "chiikawa-usagi/usagi.py"
            subprocess.run([sys.executable, ROOT / "install.py"], env=env, check=True, capture_output=True)
            self.assertIn("ffplay", json.loads((script.parent / "install.json").read_bytes()))
            listing = subprocess.check_output([sys.executable, script, "--list"], env=env).splitlines()
            self.assertEqual(len(listing), 14)
            self.assertIn(b"red-yaha.wav", listing)
            for clip in listing:
                subprocess.run([sys.executable, script, "--preview", clip.decode("ascii")],
                               env=env, capture_output=True, check=True, timeout=15)

            # A bundled question must use its own cue and leave the permission rotation alone.
            hooks = json.loads((home / "hooks.json").read_bytes())["hooks"]
            command = hooks["PreToolUse"][-1]["hooks"][0]["command"]
            payload = {"session_id": "s", "turn_id": "t", "tool_name": "message_user.request_user_input_async",
                       "tool_use_id": "q"}
            def question():
                result = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", command],
                                        cwd=tmp, env=env, input=json.dumps(payload).encode(), check=True,
                                        capture_output=True, timeout=45)
                return result.stderr.strip()

            # Fail after process creation, then repair the installed test copy.
            # The same ID must reach ffplay once after recovery and only once.
            clip = script.parent / "sounds/red-yaha.wav"
            original = clip.read_bytes()
            clip.write_bytes(b"invalid WAV")
            self.assertIn(b"Usagi sound: ffplay", question())
            with closing(sqlite3.connect(script.parent / "state/cues.sqlite3")) as db:
                self.assertCountEqual(db.execute("SELECT kind FROM cues WHERE session='s'").fetchall(),
                                      [("PreToolUse",), ("windows-question-retry",)])
            clip.write_bytes(original)
            self.assertEqual(question(), b"")
            clip.write_bytes(b"invalid WAV")
            self.assertEqual(question(), b"")
            clip.write_bytes(original)
            with closing(sqlite3.connect(script.parent / "state/cues.sqlite3")) as db:
                self.assertEqual(db.execute("SELECT kind FROM cues WHERE session='s'").fetchall(), [("PreToolUse",)])
                self.assertEqual(db.execute("SELECT COUNT(*) FROM rotation").fetchone()[0], 0)

    def test_install_powershell_hooks_preview_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "우사기's Codex"
            sounds = Path(tmp) / "원본 음성"
            home.mkdir()
            sounds.mkdir()
            env = dict(os.environ, CODEX_HOME=str(home), SDL_AUDIODRIVER="dummy")

            def run(*args, payload=None, expect_playback_error=False):
                result = subprocess.run(args, cwd=tmp, env=env, input=payload or b"",
                                        capture_output=True, timeout=45)
                self.assertEqual(result.returncode, 0, result.stderr)
                if expect_playback_error:
                    self.assertIn(b"Usagi sound: ffplay", result.stderr)
                    self.assertIn(b"puriyaha.mp3", result.stderr)
                else:
                    self.assertEqual(result.stderr.strip(), b"")

            wav = sounds / "birthday-spell-v2.wav"
            mp3 = Path(tmp) / "silent.mp3"
            run("ffmpeg.exe", "-v", "error", "-f", "lavfi", "-i",
                "anullsrc=r=44100:cl=mono:d=0.12", wav, mp3)
            aliases = json.loads((ROOT / "tools/sound-filenames.json").read_bytes())
            for original in aliases:
                shutil.copyfile(mp3, sounds / original)

            config = home / "hooks.json"
            other = {"hooks": [{"type": "command", "command": "other-hook"}]}
            original_config = {"hooks": {"Stop": [other]}}
            config.write_bytes(json.dumps(original_config).encode())
            install = (sys.executable, ROOT / "install.py")
            run(*install, "--sounds", sounds)
            registered = json.loads(config.read_bytes())
            run(*install)
            self.assertEqual(json.loads(config.read_bytes()), registered)
            hooks = registered["hooks"]
            self.assertEqual(hooks["Stop"][0], other)
            pack = home / "chiikawa-usagi"

            def check_event(event, pending, alerts, *, expect_playback_error=False):
                handler = hooks[event][-1]["hooks"][0]
                self.assertTrue(handler["async"])
                data = {"session_id": "세션", "turn_id": "turn", "hook_event_name": event,
                        "tool_name": "request_user_input", "tool_use_id": event}
                run(POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", handler["command"],
                    payload=json.dumps(data, ensure_ascii=False).encode("utf-8"),
                    expect_playback_error=expect_playback_error)
                with closing(sqlite3.connect(pack / "state/cues.sqlite3")) as db:
                    count = db.execute("SELECT COUNT(*) FROM cues WHERE session=? "
                                       "AND kind='pending-completion'", ("세션",)).fetchone()[0]
                    self.assertEqual(count, pending)
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM rotation").fetchone()[0], alerts)

            check_event("UserPromptSubmit", 1, 0)
            check_event("PermissionRequest", 1, 1)
            # The legacy custom pack only supplies the birthday WAV. Questions still rotate.
            self.assertFalse((pack / "sounds" / "red-yaha.wav").exists())
            check_event("PreToolUse", 1, 2)
            # Keep the file present so the failure happens in ffplay after launch.
            completion = pack / "sounds" / "puriyaha.mp3"
            completion.write_bytes(b"invalid mp3")
            check_event("Stop", 1, 2, expect_playback_error=True)
            shutil.copyfile(mp3, completion)
            check_event("Stop", 0, 2)
            # A duplicate must not invoke ffplay even when the clip breaks again.
            completion.write_bytes(b"invalid mp3")
            check_event("Stop", 0, 2)
            shutil.copyfile(mp3, completion)

            for clip in (wav.name, "puriyaha.mp3"):
                run(sys.executable, pack / "usagi.py", "--preview", clip)
            run(*install, "--uninstall")
            self.assertEqual(json.loads(config.read_bytes()), original_config)
            self.assertFalse(pack.exists())


if __name__ == "__main__":
    unittest.main()
