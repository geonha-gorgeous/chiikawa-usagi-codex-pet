"""Exercise Windows question replay without showing a window or using speakers."""
from contextlib import closing
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


def installed_hook(path):
    spec = importlib.util.spec_from_file_location("question_hook", path)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


class WindowsQuestionPlaybackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.hook = h = installed_hook(ROOT / "hooks/usagi.py")
        h.WINDOWS = True
        h.SOUNDS = ROOT / "sounds"
        h.DATABASE = Path(tmp.name) / "cues.sqlite3"
        h.windows_question_command = Mock(return_value=["panel"])
        h.playback_command = lambda name, gain: [name]
        self.player = Mock(args=["ffplay.exe"], returncode=0)
        self.player.poll.return_value = 0
        self.player.communicate.return_value = (b"", b"")
        h.launch = Mock(return_value=self.player)
        self.panel = Mock(stdout=io.BytesIO(b"cue 0\ncue 0\ncue 1\ncue 1\n"))
        self.panel.poll.return_value = 0
        h.subprocess = SimpleNamespace(Popen=Mock(return_value=self.panel), CREATE_NO_WINDOW=0,
                                       DEVNULL=subprocess.DEVNULL, PIPE=subprocess.PIPE)
        # Advance this hook's clock deterministically, independent of the reader thread.
        h.time = SimpleNamespace(time=lambda: 10, monotonic=iter(range(50)).__next__)
        self.request = dict(session_id="test", turn_id="one", tool_use_id="question",
                            tool_name="functions.request_user_input_async")

    def test_same_card_and_repeated_markers_play_only_twice(self):
        for _ in range(2):
            self.hook.dispatch("PreToolUse", self.request)
        self.hook.subprocess.Popen.assert_called_once()
        self.assertEqual([c.args[0] for c in self.hook.launch.call_args_list],
                         [["red-yaha.wav"], ["red-yaha.wav"]])

    def test_hidden_or_unavailable_panel_keeps_one_sound(self):
        self.panel.stdout = io.BytesIO(b"")
        self.hook.dispatch("PreToolUse", self.request)
        self.hook.launch.assert_called_once_with(["red-yaha.wav"])
        self.hook.launch.reset_mock()
        self.hook.subprocess.Popen.side_effect = OSError("no panel")
        self.hook.dispatch("PreToolUse", dict(self.request, tool_use_id="next"))
        self.hook.launch.assert_called_once_with(["red-yaha.wav"])

    def test_stalled_window_discovery_leaves_time_for_audio(self):
        self.hook.time.monotonic = iter([0.0, 2.6]).__next__
        self.panel.poll.return_value = None
        self.hook.dispatch("PreToolUse", self.request)
        self.panel.kill.assert_called_once()
        self.hook.launch.assert_called_once_with(["red-yaha.wav"])

    def test_pet_moved_after_first_cue_never_restarts(self):
        self.panel.stdout = io.BytesIO(b"cue 0\ncancel\ncue 1\n")
        self.player.poll.return_value = None
        self.hook.dispatch("PreToolUse", self.request)
        self.hook.launch.assert_called_once_with(["red-yaha.wav"])
        self.player.kill.assert_called_once()

    def test_prompt_can_cancel_while_first_sound_is_playing(self):
        h = self.hook
        self.panel.poll.return_value = None
        self.player.poll.return_value = None
        def submit_during_playback(command):
            if command == [h.QUESTION]:
                # Dispatch through a second connection while the question is active.
                h.dispatch(h.PROMPT_EVENT, dict(session_id="test", turn_id="two"))
            return self.player
        h.launch.side_effect = submit_during_playback
        h.dispatch("PreToolUse", self.request)
        self.assertEqual([c.args[0] for c in h.launch.call_args_list], [[h.QUESTION], [h.BIRTHDAY]])
        self.panel.kill.assert_called_once()
        self.player.kill.assert_called_once()
        with closing(sqlite3.connect(h.DATABASE)) as db:
            self.assertEqual(db.execute("SELECT turn FROM cues WHERE kind='windows-question'").fetchall(), [])

    def test_no_replay_for_unrelated_events(self):
        h = self.hook
        h.dispatch("PreToolUse", dict(self.request, tool_name="shell"))
        h.dispatch("PermissionRequest", self.request)
        h.windows_question_command.assert_not_called()
        h.launch.assert_called_once()
        self.assertIn(h.launch.call_args.args[0][0], h.ATTENTION)


@unittest.skipUnless(sys.platform == "win32", "Windows WPF renderer required")
class WindowsQuestionRenderTest(unittest.TestCase):
    def test_offscreen_question_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "우사기's $HOME"
            env = dict(os.environ, CODEX_HOME=str(home), PATH=os.environ["SystemRoot"])
            install = [sys.executable, "-IB", ROOT / "install.py"]
            subprocess.run([*install, "--replay"], env=env, check=True, capture_output=True, timeout=30)
            pack = home / "chiikawa-usagi"
            hook = installed_hook(pack / "usagi.py")
            self.assertTrue(json.loads((pack / "install.json").read_bytes())["windows_question_replay"])
            command = hook.windows_question_command(offscreen=True)
            self.assertTrue(command)
            # Test creation and native input styles without ever calling Show().
            # Keep this probe outside the installed renderer.
            setup, run = command[-1].rsplit("exit ([UsagiQuestion]", 1)
            command[-1] = setup + """
$factory = [UsagiQuestion].GetMethod('CreateHiddenPanel', [Reflection.BindingFlags]'NonPublic,Static')
$area = [System.Windows.Rect]::new(-192, 12, 192, 208)
$window = $factory.Invoke($null, [object[]]@($area, [System.Windows.Controls.Border]::new()))
try {
    if ($window.IsVisible -or $window.IsActive -or $window.ShowActivated -or
        $window.ShowInTaskbar -or $window.Focusable -or $window.IsHitTestVisible) {
        throw 'Panel must stay hidden and not take input'
    }
} finally { $window.Close() }
exit ([UsagiQuestion]""" + run
            result = subprocess.run(command, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr[:1200])
            lines = result.stdout.decode("ascii").splitlines()
            frames = [tuple(map(int, line.split()[1:])) for line in lines if line.startswith("frame ")]
            self.assertEqual([i for i, _ in frames], list(range(36)), lines)
            self.assertEqual([x for x in lines if x.startswith("cue ")], ["cue 0", "cue 1"])
            self.assertTrue(3000 <= frames[18][1] < 3150, frames)
            self.assertTrue(6000 <= int(lines[-1].split()[-1]) < 6300, lines)
            print("Windows WPF: hidden panel, 36 frames, second cue at", frames[18][1], "ms,", lines[-1], "ms")
            (pack / "UsagiQuestion.cs").write_text("// changed")
            self.assertIsNone(hook.windows_question_command())
            subprocess.run([*install, "--uninstall"], env=env, check=True, capture_output=True, timeout=30)
            self.assertFalse((pack / "waiting.png").exists())
            self.assertTrue((pack / "UsagiQuestion.cs").exists())


if __name__ == "__main__":
    unittest.main()
