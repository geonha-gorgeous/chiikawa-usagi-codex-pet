import importlib.util
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch


HOOK = Path(__file__).resolve().parents[1] / "hooks" / "usagi.py"
spec = importlib.util.spec_from_file_location("usagi", HOOK)
usagi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usagi)


class SoundHooksTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for name in usagi.ATTENTION:
            (root / name).touch()
        settings = patch.multiple(usagi, SOUNDS=root, DATABASE=root / "state" / "cues.sqlite3")
        settings.start()
        self.addCleanup(settings.stop)
        player = patch.object(usagi.subprocess, "Popen")
        self.play = player.start()
        self.addCleanup(player.stop)

    def test_routine_activity_and_retryable_errors_are_silent(self):
        for event in ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse",
                      "PostModelRequest", "SubagentStop", "Stop", "SessionEnd"):
            usagi.dispatch(event, {"tool_name": "Bash", "status": "failed",
                                   "tool_response": {"exit_code": 1}})
        self.play.assert_not_called()

    def test_prompt_plays_only_the_birthday_file_once_per_turn(self):
        (usagi.SOUNDS / usagi.BIRTHDAY).touch()
        prompt = {"session_id": "s", "turn_id": "t", "prompt": "example"}
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: usagi.dispatch("UserPromptSubmit", prompt), range(8)))
        self.play.assert_called_once()
        usagi.dispatch("UserPromptSubmit", dict(prompt, prompt="duplicate"))
        usagi.dispatch("UserPromptSubmit", dict(prompt, turn_id="t2"))
        usagi.dispatch("UserPromptSubmit", dict(prompt, session_id="other"))
        for event in ("SessionStart", "PreModelRequest", "SubagentStart", "Stop"):
            usagi.dispatch(event, prompt)
        self.assertEqual(self.play.call_count, 3)
        for call in self.play.call_args_list:
            self.assertEqual(call.args[0], [usagi.PLAYER, "-v", "0.45",
                                           str(usagi.SOUNDS / "birthday-spell-v2.wav")])
        with sqlite3.connect(usagi.DATABASE) as db:
            self.assertFalse(db.execute("SELECT * FROM rotation").fetchall())
        db.close()

    def test_prompt_without_turn_id_hashes_text_for_short_deduplication(self):
        (usagi.SOUNDS / usagi.BIRTHDAY).touch()
        payload = {"session_id": "s", "prompt": "private-text-test"}
        with patch.object(usagi.time, "time", side_effect=[1000, 1001, 1002, 1004]):
            usagi.dispatch("UserPromptSubmit", payload)
            usagi.dispatch("UserPromptSubmit", payload)
            usagi.dispatch("UserPromptSubmit", dict(payload, prompt="different-text-test"))
            usagi.dispatch("UserPromptSubmit", payload)
        self.assertEqual(self.play.call_count, 3)
        self.assertNotIn(b"private-text-test", usagi.DATABASE.read_bytes())

    def test_duplicate_approval_and_distinct_questions(self):
        approval = {"session_id": "session", "turn_id": "turn", "tool_name": "Bash",
                    "tool_input": {"command": "example"}}
        usagi.dispatch("PermissionRequest", approval)
        usagi.dispatch("PermissionRequest", approval.copy())
        self.assertEqual(self.play.call_count, 1)
        for i, tool in enumerate(("request_user_input", "functions.request_user_input_async")):
            question = {"session_id": "session", "turn_id": "turn",
                        "tool_name": tool, "tool_use_id": str(i)}
            usagi.dispatch("PreToolUse", question)
            usagi.dispatch("PreToolUse", question.copy())
        self.assertEqual(self.play.call_count, 3)

    def test_both_events_share_rounds_and_ura_takes_alternate(self):
        for i in range(24):
            event = "PreToolUse" if i % 2 else "PermissionRequest"
            payload = {"session_id": "s", "tool_use_id": str(i),
                       "tool_name": "functions.request_user_input" if i % 2 else "Bash"}
            usagi.dispatch(event, payload)
            usagi.dispatch(event, payload.copy())
        self.assertEqual(self.play.call_count, 24)
        names = [Path(call.args[0][-1]).name for call in self.play.call_args_list]
        takes = [n for n in names if n in ("wula-high.mp3", "ura.mp3")]
        self.assertEqual(takes, ["wula-high.mp3", "ura.mp3"] * 3)
        voices = ["ura.mp3" if n == "wula-high.mp3" else n for n in names]
        for i in range(0, len(voices), 4):
            self.assertEqual(set(voices[i:i+4]),
                             {"ura.mp3", "wuyayiha.mp3", "puriyaha.mp3", "huh.mp3"})
        self.assertTrue(all(a != b for a, b in zip(voices, voices[1:])))
        for call, name in zip(self.play.call_args_list, names):
            expected = {"ura.mp3": "0.2025", "wula-high.mp3": "0.351"}.get(name, "0.45")
            self.assertEqual(call.args[0][:3], [usagi.PLAYER, "-v", expected])

    def test_upgrade_keeps_history_and_excludes_last_voice(self):
        usagi.DATABASE.parent.mkdir()
        with sqlite3.connect(usagi.DATABASE) as db:
            db.execute("CREATE TABLE rotation (clip TEXT PRIMARY KEY, last_play INTEGER NOT NULL)")
            db.executemany("INSERT INTO rotation VALUES (?, ?)",
                           [("ura.mp3", 4), ("wula-high.mp3", 7), ("puriyaha.mp3", 9)])
        db.close()
        with patch.object(usagi.random, "choice", side_effect=lambda names: names[-1]) as choose:
            usagi.dispatch("PermissionRequest", {})
        self.assertNotIn("puriyaha", choose.call_args.args[0])
        self.assertEqual(Path(self.play.call_args.args[0][-1]).name, "ura.mp3")

    def test_missing_takes_and_failed_playback_do_not_consume_turns(self):
        for clip in usagi.ATTENTION:
            if clip not in ("ura.mp3", "wuyayiha.mp3"):
                (usagi.SOUNDS / clip).unlink()
        payload = {"session_id": "s", "tool_use_id": "a"}
        self.play.side_effect = OSError("player unavailable")
        with self.assertRaises(OSError):
            usagi.dispatch("PermissionRequest", payload)
        self.play.reset_mock(side_effect=True)
        usagi.dispatch("PermissionRequest", payload)
        usagi.dispatch("PermissionRequest", dict(payload, tool_use_id="b"))
        names = [Path(call.args[0][-1]).name for call in self.play.call_args_list]
        self.assertCountEqual(names, ["ura.mp3", "wuyayiha.mp3"])


if __name__ == "__main__":
    unittest.main()
