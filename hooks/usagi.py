#!/usr/bin/env python3
"""Play one Usagi cue for a Codex hook event on macOS."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import time


START = ("ura.mp3", "haiyaha.mp3", "bryy.mp3", "puriyaha.mp3", "wula-high.mp3")
WORK = ("bryy.mp3", "wulala.mp3", "sniff.mp3", "puriyaha.mp3", "wula-high.mp3",
        "haiyaha.mp3", "ura.mp3")
FINISH = ("fight.mp3", "wulala.mp3", "bryy.mp3", "wula-high.mp3",
          "unayaha.mp3", "puriyaha.mp3")
ATTENTION = ("huh.mp3", "wuyayiha.mp3", "puriyaha.mp3")
FAILURE = ("huh.mp3", "yaha-long.mp3", "wuyayiha.mp3")
EVENTS = {
    "SessionStart": START,
    "UserPromptSubmit": START,
    "PreToolUse": WORK,
    "PostToolUse": WORK,
    "PermissionRequest": ATTENTION,
    "SubagentStart": START,
    "SubagentStop": FINISH,
    "PreModelRequest": WORK,
    "PostModelRequest": WORK,
    "PreCompact": START,
    "PostCompact": FINISH,
    "Interrupt": ATTENTION,
    "Stop": FINISH,
    "SessionEnd": FINISH,
}
ALL_CLIPS = tuple(sorted(set(START + WORK + FINISH + ATTENTION + FAILURE)))
PACK = Path(__file__).resolve().parent
SOUNDS = PACK / "sounds"
DATABASE = PACK / "state" / "cues.sqlite3"
PLAYER = "/usr/bin/afplay"
VOLUME = "0.45"


def identifier(payload, *keys):
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def is_failure(event, payload):
    if event == "PostModelRequest":
        return payload.get("status") == "failed"
    response = payload.get("tool_response")
    if event != "PostToolUse" or not isinstance(response, dict):
        return False
    return (
        response.get("isError") is True or response.get("is_error") is True
        or response.get("success") is False or response.get("status") in ("failed", "error")
        or any(type(response.get(k)) in (int, float) and response[k] != 0
               for k in ("exit_code", "exitCode"))
    )


def dispatch(event, payload):
    """Choose and launch the cue in one transaction shared by concurrent hooks."""
    failure = is_failure(event, payload)
    pool = FAILURE if failure else EVENTS[event]
    candidates = [name for name in pool if (SOUNDS / name).is_file()]
    if not candidates:
        raise FileNotFoundError("No installed sounds for " + event)

    session = identifier(payload, "session_id", "thread-id", "thread_id", "conversation_id")
    turn = identifier(payload, "turn_id", "turn-id")
    DATABASE.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(str(DATABASE), timeout=1.5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS cues (
            session TEXT, kind TEXT, turn TEXT, played REAL NOT NULL,
            PRIMARY KEY(session, kind, turn))""")
        db.execute("""CREATE TABLE IF NOT EXISTS rotation (
            clip TEXT PRIMARY KEY, last_play INTEGER NOT NULL)""")
        now = time.time()
        db.execute("DELETE FROM cues WHERE played < ?", (now - 86400,))

        def recent(kind, key, seconds):
            return db.execute(
                "SELECT 1 FROM cues WHERE session=? AND kind=? AND turn=? AND played>?",
                (session, kind, key, now - seconds),
            ).fetchone() is not None

        def record(kind, key=""):
            db.execute("INSERT OR REPLACE INTO cues VALUES (?, ?, ?, ?)",
                       (session, kind, key, now))

        if event == "Stop":
            if turn and (recent("turn", turn, 86400) or recent("unidentified", "", 5)):
                record("turn", turn)
                db.execute("DELETE FROM cues WHERE session=? AND kind='unidentified'", (session,))
                return
            if not turn and recent("stop", "", 5):
                return
            record("turn" if turn else "unidentified", turn)
            record("stop")
        elif event == "UserPromptSubmit":
            db.execute("DELETE FROM cues WHERE session=? AND kind IN ('stop', 'unidentified')",
                       (session,))

        if not failure and EVENTS[event] == WORK and recent("activity", "", 8):
            return
        record("activity")

        history = dict(db.execute("SELECT clip, last_play FROM rotation"))
        least_recent = min(history.get(name, 0) for name in candidates)
        name = random.choice([name for name in candidates if history.get(name, 0) == least_recent])
        db.execute("INSERT OR REPLACE INTO rotation VALUES (?, ?)",
                   (name, max(history.values(), default=0) + 1))
        # A failed launch rolls back both the cooldown and the rotation entry.
        subprocess.Popen([PLAYER, "-v", VOLUME, str(SOUNDS / name)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("event", nargs="?", choices=tuple(EVENTS))
    actions.add_argument("--list", action="store_true", help="list the twelve clip filenames")
    actions.add_argument("--preview", nargs="?", const=START[0], choices=ALL_CLIPS,
                         metavar="CLIP.mp3", help="play one clip without changing hook history")
    args = parser.parse_args()
    if args.list:
        print("\n".join(ALL_CLIPS))
        return 0
    if args.preview:
        try:
            return subprocess.run([PLAYER, "-v", VOLUME, str(SOUNDS / args.preview)]).returncode
        except OSError as error:
            print("Usagi preview:", error, file=sys.stderr)
            return 1

    try:
        payload = json.load(sys.stdin)
        if isinstance(payload, dict):
            dispatch(args.event, payload)
    except (ValueError, OSError, sqlite3.Error) as error:
        # Sound errors must not prevent Codex from executing the user's task.
        print("Usagi sound:", error, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
