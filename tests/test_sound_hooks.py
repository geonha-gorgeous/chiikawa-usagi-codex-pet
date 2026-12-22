import importlib.util
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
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
        pack = Path(temp.name).resolve() / "chiikawa-usagi"
        root = pack / "sounds"
        root.mkdir(parents=True)
        for name in usagi.REQUIRED_CLIPS:
            (root / name).touch()
        # Exercise afplay and macOS replay protocols even on Windows CI.
        settings = patch.multiple(usagi, WINDOWS=False, PACK=pack, SOUNDS=root,
                                  DATABASE=pack / "state" / "cues.sqlite3")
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

    @patch.object(usagi, "WINDOWS", True)
    @patch.object(usagi.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True)
    def test_windows_audio_and_preview(self):
        player = usagi.PACK / "음성 재생" / "ffplay.exe"
        player.parent.mkdir()
        player.touch()
        (usagi.PACK / "install.json").write_bytes(json.dumps({"ffplay": str(player)}).encode())
        self.play.return_value.returncode = 0
        self.play.return_value.communicate.return_value = (None, b"")
        prompt = {"session_id": "세션", "turn_id": "turn", "prompt": "never-forward-this-prompt"}
        usagi.dispatch(usagi.PROMPT_EVENT, prompt)
        self.play.assert_not_called()
        usagi.dispatch("Stop", prompt)
        (usagi.SOUNDS / usagi.BIRTHDAY).touch()
        prompt["turn_id"] = "second"
        for event in (usagi.PROMPT_EVENT, usagi.PROMPT_EVENT, "Stop", "Stop"):
            usagi.dispatch(event, prompt)
        usagi.dispatch("PermissionRequest", prompt)
        usagi.dispatch("PreToolUse", dict(prompt, tool_name="request_user_input"))
        calls = self.play.call_args_list
        names = [Path(c.args[0][-1]).name for c in calls]
        self.assertEqual(names[:3], [usagi.COMPLETION, usagi.BIRTHDAY, usagi.COMPLETION])
        self.assertEqual(len(names), 5)
        self.assertTrue(all(n in usagi.ATTENTION for n in names[3:]))
        self.assertEqual(self.play.return_value.communicate.call_count, 5)
        for call, name in zip(calls, names):
            command = call.args[0]
            self.assertEqual(command[0], str(player))
            self.assertEqual(call.kwargs["creationflags"], usagi.subprocess.CREATE_NO_WINDOW)
            self.assertIn("-nodisp", command)
            self.assertIn("-autoexit", command)
            self.assertNotIn(prompt["prompt"], " ".join(command))
            gain = usagi.playback_volume(name, completion=name == usagi.COMPLETION)
            self.assertIn("volume=" + gain, command)
        with patch.object(usagi.sys, "argv", ["usagi.py", "--preview", usagi.COMPLETION]):
            self.assertEqual(usagi.main(), 0)
            self.assertIn("volume=0.45", self.play.call_args.args[0])
        player.unlink()
        with self.assertRaisesRegex(OSError, "ffplay.exe"):
            usagi.dispatch("PermissionRequest", prompt)

    @patch.object(usagi, "WINDOWS", True)
    @patch.object(usagi, "playback_command", return_value=["ffplay.exe"])
    @patch.object(usagi, "launch")
    def test_windows_player_failures_are_reported(self, launch, command):
        child = launch.return_value
        child.returncode = 1
        child.communicate.return_value = (None, b"")
        with self.assertRaisesRegex(OSError, "status 1"):
            usagi.dispatch("PermissionRequest", {})
        child.returncode = 0
        child.communicate.return_value = (None, b"Invalid data found when processing input")
        with self.assertRaisesRegex(OSError, "playback error"):
            usagi.dispatch("PermissionRequest", {})
        child.communicate.side_effect = [usagi.subprocess.TimeoutExpired("ffplay", 8), (None, b"")]
        with self.assertRaisesRegex(OSError, "timed out"):
            usagi.dispatch("PermissionRequest", {})
        child.kill.assert_called_once_with()

    @patch.object(usagi, "WINDOWS", True)
    @patch.object(usagi, "playback_command", return_value=["ffplay.exe"])
    @patch.object(usagi, "launch")
    def test_windows_failed_completion_retries_once_with_stop_or_notify(self, launch, command):
        child = launch.return_value
        stop = {"session_id": "s", "turn_id": "first"}
        notify = {"thread-id": "s", "turn-id": "first", "agent_sounds_source": "notify",
                  "type": "agent-turn-complete"}
        usagi.dispatch(usagi.PROMPT_EVENT, stop)

        # A session-only Stop must not lose the prompt's original turn ID on failure.
        child.returncode = 1
        child.communicate.return_value = (None, b"")
        with self.assertRaisesRegex(OSError, "status 1"):
            usagi.dispatch("Stop", {"session_id": "s"})
        usagi.dispatch("Stop", dict(stop, turn_id="wrong"))
        usagi.dispatch("Stop", dict(stop, status="failed"))
        usagi.dispatch("Stop", dict(stop, is_subagent=True))
        self.assertEqual(launch.call_count, 1)

        child.returncode = 0
        child.communicate.return_value = (None, b"Audio device unavailable")
        with self.assertRaisesRegex(OSError, "playback error"):
            usagi.dispatch("Stop", notify)
        child.communicate.side_effect = [usagi.subprocess.TimeoutExpired("ffplay", 8), (None, b"")]
        with self.assertRaisesRegex(OSError, "timed out"):
            usagi.dispatch("Stop", stop)
        child.kill.assert_called_once_with()

        child.communicate.side_effect = None
        child.communicate.return_value = (None, b"")
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda payload: usagi.dispatch("Stop", payload), [stop, notify] * 4))
        usagi.dispatch("Stop", stop)
        self.assertEqual(launch.call_count, 4)
        command.assert_called_with(usagi.COMPLETION, "0.324")

    @patch.object(usagi, "WINDOWS", True)
    @patch.object(usagi, "playback_command", return_value=["ffplay.exe"])
    @patch.object(usagi, "launch")
    def test_windows_late_failure_does_not_revive_a_superseded_completion(self, launch, command):
        first = {"session_id": "s", "turn_id": "first"}
        second = dict(first, turn_id="second")
        child = launch.return_value
        child.returncode = 0

        def while_playing(timeout):
            usagi.dispatch("Stop", first)  # Already claimed, no concurrent playback.
            launch.assert_called_once()
            usagi.dispatch(usagi.PROMPT_EVENT, second)
            child.communicate.side_effect = None
            child.communicate.return_value = (None, b"")
            usagi.dispatch("Stop", second)
            return None, b"old player failed"

        child.communicate.side_effect = while_playing
        usagi.dispatch(usagi.PROMPT_EVENT, first)
        with self.assertRaisesRegex(OSError, "playback error"):
            usagi.dispatch("Stop", first)
        usagi.dispatch("Stop", first)
        usagi.dispatch("Stop", second)
        self.assertEqual(launch.call_count, 2)

    @patch.object(usagi, "WINDOWS", True)
    @patch.object(usagi, "playback_command", return_value=["ffplay.exe"])
    @patch.object(usagi, "launch")
    def test_windows_follow_up_reusing_turn_owns_its_own_retry(self, launch, command):
        stop = {"session_id": "s", "turn_id": "shared"}
        started, release = Event(), Event()
        child = launch.return_value
        child.returncode = 0

        def slow_playback(timeout):
            started.set()
            self.assertTrue(release.wait(timeout))
            return None, b"first playback failed"

        usagi.dispatch(usagi.PROMPT_EVENT, dict(stop, prompt="first"))
        child.communicate.side_effect = slow_playback
        with ThreadPoolExecutor(max_workers=1) as pool:
            old = pool.submit(usagi.dispatch, "Stop", stop)
            try:
                self.assertTrue(started.wait(5))
                usagi.dispatch(usagi.PROMPT_EVENT, dict(stop, prompt="follow-up"))

                def follow_up_playback(timeout):
                    release.set()
                    with self.assertRaisesRegex(OSError, "playback error"):
                        old.result(timeout=timeout)
                    # The first failure must not re-arm the still playing follow-up.
                    child.communicate.side_effect = None
                    child.communicate.return_value = (None, b"")
                    usagi.dispatch("Stop", stop)
                    self.assertEqual(launch.call_count, 2)
                    return None, b"second playback failed"

                child.communicate.side_effect = follow_up_playback
                with self.assertRaisesRegex(OSError, "playback error"):
                    usagi.dispatch("Stop", stop)
            finally:
                release.set()
        usagi.dispatch("Stop", stop)
        usagi.dispatch("Stop", stop)
        self.assertEqual(launch.call_count, 3)

    def test_each_distinct_submission_plays_only_the_birthday_spell(self):
        (usagi.SOUNDS / usagi.BIRTHDAY).touch()
        prompt = {"session_id": "s", "turn_id": "t", "prompt": "example"}
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: usagi.dispatch("UserPromptSubmit", prompt), range(8)))
        self.play.assert_called_once()
        usagi.dispatch("UserPromptSubmit", prompt.copy())
        usagi.dispatch("UserPromptSubmit", dict(prompt, turn_id="t2"))
        usagi.dispatch("UserPromptSubmit", dict(prompt, session_id="other"))
        for event in ("SessionStart", "PreModelRequest", "SubagentStart", "SubagentStop"):
            usagi.dispatch(event, prompt)
        self.assertEqual(self.play.call_count, 3)
        spell = [usagi.PLAYER, "-v", "0.45", str(usagi.SOUNDS / "birthday-spell-v2.wav")]
        self.assertEqual([c.args[0] for c in self.play.call_args_list], [spell] * 3)
        with sqlite3.connect(usagi.DATABASE) as db:
            self.assertFalse(db.execute("SELECT * FROM rotation").fetchall())
        db.close()

    def test_prompt_is_independent_of_missing_or_restored_completion_clip(self):
        (usagi.SOUNDS / usagi.BIRTHDAY).touch()
        (usagi.SOUNDS / usagi.COMPLETION).unlink()
        for turn in ("one", "two"):
            usagi.dispatch(usagi.PROMPT_EVENT, {"turn_id": turn})
        (usagi.SOUNDS / usagi.COMPLETION).touch()
        usagi.dispatch(usagi.PROMPT_EVENT, {"turn_id": "three"})
        self.assertEqual([Path(c.args[0][-1]).name for c in self.play.call_args_list],
                         [usagi.BIRTHDAY] * 3)

    def test_prompt_launch_retry_and_attention_gain(self):
        (usagi.SOUNDS / usagi.BIRTHDAY).touch()
        payload = {"session_id": "s", "turn_id": "first"}
        self.play.side_effect = OSError("no player")
        with self.assertRaises(OSError):
            usagi.dispatch(usagi.PROMPT_EVENT, payload)
        self.play.reset_mock(side_effect=True)
        usagi.dispatch(usagi.PROMPT_EVENT, payload)
        for clip in usagi.ATTENTION:
            if clip != "huh.mp3":
                (usagi.SOUNDS / clip).unlink()
        usagi.dispatch("PermissionRequest", dict(payload, request_id="permission"))
        usagi.dispatch(usagi.PROMPT_EVENT, dict(payload, turn_id="second"))
        self.assertEqual([(Path(c.args[0][-1]).name, c.args[0][-2]) for c in self.play.call_args_list],
                         [(usagi.BIRTHDAY, "0.45"), ("huh.mp3", "0.45"),
                          (usagi.BIRTHDAY, "0.45")])

    def test_stop_and_notify_share_one_completion_without_birthday_audio(self):
        self.assertIn("Stop", usagi.EVENTS)
        prompt = {"session_id": "s", "turn_id": "t", "prompt": "private-test"}
        notify = {"thread-id": "s", "turn-id": "t", "agent_sounds_source": "notify",
                  "type": "agent-turn-complete"}
        stop = {"session_id": "s", "turn_id": "t"}
        usagi.dispatch("Stop", stop)
        usagi.dispatch("UserPromptSubmit", prompt)
        self.play.assert_not_called()
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda p: usagi.dispatch("Stop", p), [stop, notify] * 4))
        usagi.dispatch("UserPromptSubmit", prompt.copy())
        usagi.dispatch("Stop", notify)
        self.play.assert_called_once()
        self.assertEqual(self.play.call_args.args[0],
                         [usagi.PLAYER, "-v", "0.324", str(usagi.SOUNDS / "puriyaha.mp3")])
        self.assertNotIn(b"private-test", usagi.DATABASE.read_bytes())

    def test_completions_follow_the_latest_prompt_and_leave_attention_rotation_alone(self):
        (usagi.SOUNDS / usagi.BIRTHDAY).touch()
        prompt = {"session_id": "s", "turn_id": "first", "prompt": "question"}
        usagi.dispatch("UserPromptSubmit", prompt)
        usagi.dispatch("UserPromptSubmit", dict(prompt, turn_id="second"))
        usagi.dispatch("Stop", {"thread-id": "s", "turn-id": "first"})
        usagi.dispatch("Stop", {"thread-id": "wrong", "turn-id": "second"})
        self.assertEqual(self.play.call_count, 2)
        usagi.dispatch("Stop", {"thread-id": "s", "turn-id": "second",
                                "agent_sounds_source": "notify", "event": "agent-turn-complete"})
        usagi.dispatch("UserPromptSubmit", dict(prompt, turn_id="second", prompt="follow-up"))
        usagi.dispatch("Stop", {"session_id": "s", "turn_id": "second", "stop_hook_active": True})
        self.assertEqual([Path(call.args[0][-1]).name for call in self.play.call_args_list],
                         [usagi.BIRTHDAY, usagi.BIRTHDAY, usagi.COMPLETION,
                          usagi.BIRTHDAY, usagi.COMPLETION])
        with sqlite3.connect(usagi.DATABASE) as db:
            self.assertFalse(db.execute("SELECT * FROM rotation").fetchall())
        db.close()

    def test_completion_requires_session_and_matches_missing_turn_by_session(self):
        usagi.dispatch("UserPromptSubmit", {"turn_id": "t"})
        usagi.dispatch("Stop", {"turn_id": "t"})
        usagi.dispatch("Stop", {"session_id": "other", "turn_id": "t"})
        usagi.dispatch("UserPromptSubmit", {"thread_id": "s"})
        usagi.dispatch("UserPromptSubmit", {"session_id": "other", "turn-id": "b"})
        usagi.dispatch("Stop", {"turn_id": "b"})
        self.play.assert_not_called()
        usagi.dispatch("Stop", {"conversation_id": "other"})
        usagi.dispatch("Stop", {"thread-id": "s", "turn-id": "t"})
        self.assertEqual(self.play.call_count, 2)

    def test_subagents_and_unsuccessful_stops_do_not_consume_main_completion(self):
        main = {"session_id": "s", "turn_id": "t"}
        children = [{"agent_type": "worker"}, {"agent_id": "child"}, {"subagent_id": "child"},
                    {"is_subagent": True}, {"source": "subagent"}, {"hook_event_name": "SubagentStop"}]
        for child in children:
            usagi.dispatch("UserPromptSubmit", {**main, **child})
        usagi.dispatch("Stop", main)
        self.play.assert_not_called()
        usagi.dispatch("UserPromptSubmit", main)
        usagi.dispatch("SubagentStop", main)
        rejected = children + [{"success": False}, {"error": "timeout"},
                               {"agent_sounds_source": "notify", "type": "other"}]
        rejected += [{flag: True} for flag in ("is_error", "aborted", "canceled", "cancelled", "interrupted")]
        rejected += [{"status": s} for s in ("failed", "error", "canceled", "cancelled",
                                             "interrupted", "aborted")]
        for bad in rejected:
            usagi.dispatch("Stop", {**main, **bad})
        self.play.assert_not_called()
        usagi.dispatch("Stop", main)
        self.play.assert_called_once()

    def test_missing_completion_clip_or_failed_launch_can_be_retried(self):
        payload = {"session_id": "s", "turn_id": "t"}
        usagi.dispatch("UserPromptSubmit", payload)
        clip = usagi.SOUNDS / usagi.COMPLETION
        clip.unlink()
        usagi.dispatch("Stop", payload)
        self.play.assert_not_called()
        clip.touch()
        self.play.side_effect = OSError("player unavailable")
        with self.assertRaises(OSError):
            usagi.dispatch("Stop", payload)
        self.play.reset_mock(side_effect=True)
        usagi.dispatch("Stop", payload)
        usagi.dispatch("Stop", payload)
        self.play.assert_called_once()

    def test_birthday_launch_failure_does_not_drop_completion(self):
        (usagi.SOUNDS / usagi.BIRTHDAY).touch()
        payload = {"session_id": "s", "turn_id": "t"}
        self.play.side_effect = OSError("player unavailable")
        with self.assertRaises(OSError):
            usagi.dispatch("UserPromptSubmit", payload)
        self.play.reset_mock(side_effect=True)
        usagi.dispatch("Stop", payload)
        self.play.assert_called_once()
        self.assertEqual(Path(self.play.call_args.args[0][-1]).name, usagi.COMPLETION)

    def replay_files(self, protocol=None):
        (usagi.SOUNDS / usagi.BIRTHDAY).touch()
        helper = usagi.PACK / "usagi-replay"
        helper.write_bytes(b"helper")
        helper.chmod(0o700)
        digest = hashlib.sha256(helper.read_bytes()).hexdigest()
        record = {"files": {"chiikawa-usagi/usagi-replay": digest}}
        if protocol is not None:
            record["replay_protocol"] = protocol
        (usagi.PACK / "install.json").write_text(json.dumps(record))
        atlas = usagi.PACK.parent / "pets/usagi/spritesheet.webp"
        atlas.parent.mkdir(parents=True)
        atlas.touch()
        return helper, atlas

    def test_synchronized_replay_owns_audio_once_per_prompt(self):
        helper, atlas = self.replay_files(protocol=2)
        prompt = {"session_id": "s", "turn_id": "t", "prompt": "private"}
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: usagi.dispatch("UserPromptSubmit", prompt), range(8)))
        usagi.dispatch("UserPromptSubmit", dict(prompt, prompt="follow-up"))
        usagi.dispatch("PermissionRequest", prompt)
        usagi.dispatch("Stop", prompt)
        command = [str(helper), str(atlas), str(usagi.SOUNDS / usagi.BIRTHDAY), "0.45"]
        self.assertTrue(all(Path(arg).is_absolute() for arg in command[:3]))
        calls = self.play.call_args_list
        self.assertEqual([c.args[0] for c in calls[:2]], [command, command])
        self.assertEqual([c.args[0][0] for c in calls[2:]], [usagi.PLAYER, usagi.PLAYER])
        self.assertIn(Path(calls[2].args[0][-1]).name, usagi.ATTENTION)
        self.assertEqual(calls[3].args[0],
                         [usagi.PLAYER, "-v", "0.324", str(usagi.SOUNDS / "puriyaha.mp3")])

    def test_synchronized_replay_falls_back_once_on_launch_or_verification_failure(self):
        helper, _ = self.replay_files(protocol=2)
        prompt = {"session_id": "s", "turn_id": "t"}
        self.play.side_effect = [OSError("launch failed"), None, None, None]
        usagi.dispatch("UserPromptSubmit", prompt)
        usagi.dispatch("UserPromptSubmit", prompt)
        helper.write_bytes(b"modified")
        usagi.dispatch("UserPromptSubmit", dict(prompt, turn_id="t2"))
        helper.unlink()
        usagi.dispatch("UserPromptSubmit", dict(prompt, turn_id="t3"))
        audio = [usagi.PLAYER, "-v", "0.45", str(usagi.SOUNDS / usagi.BIRTHDAY)]
        calls = self.play.call_args_list
        self.assertEqual(calls[0].args[0][0], str(helper))
        self.assertEqual([c.args[0] for c in calls[1:]], [audio] * 3)

    def test_question_replay_owns_one_cue_per_request_and_preserves_other_events(self):
        helper, atlas = self.replay_files(protocol=3)
        turn = {"session_id": "s", "turn_id": "t"}
        usagi.dispatch("UserPromptSubmit", turn)
        for prefix in ("", "functions.", "message_user."):
            for tool in ("request_user_input", "request_user_input_async"):
                question = dict(turn, tool_name=prefix + tool, tool_use_id=prefix + tool)
                usagi.dispatch("PreToolUse", question)
                usagi.dispatch("PreToolUse", question.copy())
                usagi.dispatch("PostToolUse", question)
        usagi.dispatch("PreToolUse", dict(turn, tool_name="other.request_user_input"))
        usagi.dispatch("PermissionRequest", dict(turn, tool_name="request_user_input"))
        usagi.dispatch("Stop", turn)
        commands = [call.args[0] for call in self.play.call_args_list]
        self.assertEqual(len(commands), 9)
        self.assertEqual(commands[0], [str(helper), str(atlas), str(usagi.SOUNDS / usagi.BIRTHDAY), "0.45"])
        self.assertEqual({Path(cmd[2]).name for cmd in commands[1:7]}, set(usagi.ATTENTION))
        for cmd in commands[1:7]:
            name = Path(cmd[2]).name
            self.assertEqual(cmd, [str(helper), str(atlas), str(usagi.SOUNDS / name), usagi.playback_volume(name)])
        self.assertEqual(commands[-2][0], usagi.PLAYER)
        self.assertIn(Path(commands[-2][-1]).name, usagi.ATTENTION)
        self.assertEqual(commands[-1], [usagi.PLAYER, "-v", "0.324", str(usagi.SOUNDS / usagi.COMPLETION)])

    def test_custom_question_voice_is_exclusive_and_does_not_advance_rotation(self):
        helper, atlas = self.replay_files(protocol=3)
        custom = usagi.SOUNDS / usagi.QUESTION
        custom.touch()
        for tool in ("request_user_input", "message_user.request_user_input_async"):
            payload = {"session_id": "q", "tool_use_id": tool, "tool_name": tool}
            for _ in range(2):
                usagi.dispatch("PreToolUse", payload)
        expected = [str(helper), str(atlas), str(custom), "0.45"]
        self.assertEqual([c.args[0] for c in self.play.call_args_list], [expected, expected])
        with closing(sqlite3.connect(usagi.DATABASE)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM rotation").fetchone()[0], 0)
        usagi.dispatch("PermissionRequest", {"session_id": "q"})
        self.assertIn(Path(self.play.call_args.args[0][-1]).name, usagi.ATTENTION)
        custom.unlink()
        usagi.dispatch("PreToolUse", {"tool_name": "request_user_input"})
        self.assertIn(Path(self.play.call_args.args[0][2]).name, usagi.ATTENTION)

    def test_questions_skip_older_animations_and_fall_back_to_audio_once(self):
        helper, _ = self.replay_files(protocol=3)
        question = {"session_id": "s", "tool_name": "request_user_input_async", "tool_use_id": "q"}
        self.play.side_effect = [OSError("launch failed"), None, None, None, None]
        usagi.dispatch("PreToolUse", question)
        usagi.dispatch("PreToolUse", question)
        manifest = usagi.PACK / "install.json"
        record = json.loads(manifest.read_text())
        for protocol in (1, 2):
            record["replay_protocol"] = protocol
            manifest.write_text(json.dumps(record))
            usagi.dispatch("PreToolUse", dict(question, tool_use_id=str(protocol)))
        record["replay_protocol"] = 3
        manifest.write_text(json.dumps(record))
        helper.write_bytes(b"modified")
        usagi.dispatch("PreToolUse", dict(question, tool_use_id="modified"))
        commands = [call.args[0] for call in self.play.call_args_list]
        self.assertEqual([cmd[0] for cmd in commands], [str(helper)] + [usagi.PLAYER] * 4)
        self.assertEqual(commands[1], [usagi.PLAYER, "-v", commands[0][3], commands[0][2]])
        self.assertTrue(all(Path(cmd[-1]).name in usagi.ATTENTION for cmd in commands[1:]))

    def test_preview_with_synchronized_replay_is_audio_only(self):
        self.replay_files(protocol=3)
        for name in (usagi.BIRTHDAY, "puriyaha.mp3", "huh.mp3"):
            with patch.object(usagi.sys, "argv", ["usagi.py", "--preview", name]), \
                    patch.object(usagi.subprocess, "run") as preview:
                preview.return_value.returncode = 0
                self.assertEqual(usagi.main(), 0)
            preview.assert_called_once_with(
                [usagi.PLAYER, "-v", "0.45", str(usagi.SOUNDS / name)])
        self.play.assert_not_called()

    def test_legacy_replay_once_per_distinct_prompt_with_separate_audio(self):
        helper, atlas = self.replay_files()
        first = {"session_id": "s", "turn_id": "t", "prompt": "private"}
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: usagi.dispatch("UserPromptSubmit", first), range(8)))
        usagi.dispatch("UserPromptSubmit", dict(first, prompt="follow-up"))
        usagi.dispatch("PermissionRequest", first)
        calls = self.play.call_args_list
        self.assertEqual([c.args[0][0] for c in calls],
                         [usagi.PLAYER, str(helper), usagi.PLAYER, str(helper), usagi.PLAYER])
        spell = [usagi.PLAYER, "-v", "0.45", str(usagi.SOUNDS / usagi.BIRTHDAY)]
        self.assertEqual([c.args[0] for c in calls[:4:2]], [spell, spell])
        for call in calls[1::2]:
            self.assertEqual(call.args[0], [str(helper), str(atlas)])
            self.assertTrue(call.kwargs["start_new_session"])
            for stream in ("stdin", "stdout", "stderr"):
                self.assertEqual(call.kwargs[stream], usagi.subprocess.DEVNULL)

    def test_failed_or_modified_replay_does_not_retry_or_suppress_sound(self):
        helper, _ = self.replay_files(protocol=1)
        first = {"session_id": "s", "turn_id": "t"}
        self.play.side_effect = [None, OSError("replay unavailable"), None, None]
        usagi.dispatch("UserPromptSubmit", first)
        usagi.dispatch("UserPromptSubmit", first)
        helper.write_bytes(b"edited")
        usagi.dispatch("UserPromptSubmit", dict(first, turn_id="t2"))
        helper.write_bytes(b"helper")
        (usagi.PACK / "install.json").unlink()
        usagi.dispatch("UserPromptSubmit", dict(first, turn_id="t3"))
        self.assertEqual([c.args[0][0] for c in self.play.call_args_list],
                         [usagi.PLAYER, str(helper), usagi.PLAYER, usagi.PLAYER])

    def test_distinct_follow_ups_in_a_running_turn_are_not_duplicates(self):
        (usagi.SOUNDS / usagi.BIRTHDAY).touch()
        first = {"session_id": "s", "turn_id": "t", "prompt": "private-first"}
        second = dict(first, prompt="private-follow-up")
        with patch.object(usagi.time, "time", side_effect=[1000, 1000.1, 1000.2, 1001, 1041]):
            usagi.dispatch("UserPromptSubmit", first)
            usagi.dispatch("UserPromptSubmit", second)
            self.assertEqual(self.play.call_count, 2)
            usagi.dispatch("UserPromptSubmit", first)
            usagi.dispatch("UserPromptSubmit", second)
            self.assertEqual(self.play.call_count, 2)
            usagi.dispatch("UserPromptSubmit", first)
        self.assertEqual(self.play.call_count, 3)
        self.assertNotIn(b"private-", usagi.DATABASE.read_bytes())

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
        self.assertEqual(takes, ["wula-high.mp3", "ura.mp3"] * 4)
        voices = ["ura.mp3" if n == "wula-high.mp3" else n for n in names]
        for i in range(0, len(voices), 3):
            self.assertEqual(set(voices[i:i+3]), {"ura.mp3", "wuyayiha.mp3", "huh.mp3"})
        self.assertTrue(all(a != b for a, b in zip(voices, voices[1:])))
        for call, name in zip(self.play.call_args_list, names):
            expected = {"ura.mp3": "0.2025", "wula-high.mp3": "0.351"}.get(name, "0.45")
            self.assertEqual(call.args[0][:3], [usagi.PLAYER, "-v", expected])

    def test_upgrade_keeps_history_and_excludes_last_voice(self):
        usagi.DATABASE.parent.mkdir()
        with sqlite3.connect(usagi.DATABASE) as db:
            db.execute("CREATE TABLE rotation (clip TEXT PRIMARY KEY, last_play INTEGER NOT NULL)")
            db.executemany("INSERT INTO rotation VALUES (?, ?)",
                           [("ura.mp3", 4), ("wula-high.mp3", 7), ("huh.mp3", 9)])
        db.close()
        with patch.object(usagi.random, "choice", side_effect=lambda names: names[-1]) as choose:
            usagi.dispatch("PermissionRequest", {})
        self.assertNotIn("huh", choose.call_args.args[0])
        self.assertEqual(Path(self.play.call_args.args[0][-1]).name, "ura.mp3")

    def test_upgrade_ignores_legacy_prompt_and_attention_entries_for_puriyaha(self):
        (usagi.SOUNDS / usagi.BIRTHDAY).touch()
        usagi.DATABASE.parent.mkdir()
        with sqlite3.connect(usagi.DATABASE) as db:
            db.execute("CREATE TABLE prompt_voice (id INTEGER PRIMARY KEY, clip TEXT NOT NULL)")
            db.execute("INSERT INTO prompt_voice VALUES (1, 'puriyaha.mp3')")
            db.execute("CREATE TABLE rotation (clip TEXT PRIMARY KEY, last_play INTEGER NOT NULL)")
            db.execute("INSERT INTO rotation VALUES ('puriyaha.mp3', 9)")
            db.execute("CREATE TABLE voice_round (voice TEXT PRIMARY KEY)")
            db.execute("INSERT INTO voice_round VALUES ('puriyaha')")
        db.close()
        for turn in ("one", "two"):
            prompt = {"session_id": "s", "turn_id": turn}
            usagi.dispatch("UserPromptSubmit", prompt)
            usagi.dispatch("Stop", prompt)
        for _ in range(6):
            usagi.dispatch("PermissionRequest", {})
        names = [Path(c.args[0][-1]).name for c in self.play.call_args_list]
        self.assertEqual(names[:4], ["birthday-spell-v2.wav", "puriyaha.mp3"] * 2)
        self.assertEqual(len(names), 10)
        self.assertNotIn("puriyaha.mp3", names[4:])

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
