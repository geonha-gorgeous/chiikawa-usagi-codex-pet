import importlib.util
from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
