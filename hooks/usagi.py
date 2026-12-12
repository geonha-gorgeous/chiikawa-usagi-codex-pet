#!/usr/bin/env python3
"""Play one Usagi cue for a Codex hook event on macOS."""

import argparse
import hashlib
from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import time


ATTENTION = ("huh.mp3", "wuyayiha.mp3", "puriyaha.mp3")
ALL_CLIPS = ("bryy.mp3", "fight.mp3", "haiyaha.mp3", "huh.mp3", "puriyaha.mp3",
             "sniff.mp3", "unayaha.mp3", "ura.mp3", "wula-high.mp3", "wulala.mp3",
             "wuyayiha.mp3", "yaha-long.mp3")
EVENTS = ("PermissionRequest", "PreToolUse")
QUESTION_TOOLS = {"request_user_input", "request_user_input_async"}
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


def dispatch(event, payload):
    """Speak only for an approval or an explicit request for the user's input."""
    tool = identifier(payload, "tool_name").removeprefix("functions.")
    if event != "PermissionRequest" and not (event == "PreToolUse" and tool in QUESTION_TOOLS):
        return
    candidates = [name for name in ATTENTION if (SOUNDS / name).is_file()]
    if not candidates:
        raise FileNotFoundError("No installed sounds for " + event)

    session = identifier(payload, "session_id", "thread-id", "thread_id", "conversation_id")
    turn = identifier(payload, "turn_id", "turn-id")
    request = identifier(payload, "tool_use_id", "request_id")
    key = None
    if session and request:
        key = json.dumps([turn, request])
        lifetime = 86400
    elif session and turn and tool and "tool_input" in payload:
        # PermissionRequest may omit a call ID. Suppress only an immediate duplicate
        # of the same request. Store a digest instead of the command or questions.
        content = json.dumps([turn, tool, payload["tool_input"]], sort_keys=True)
        key = hashlib.sha256(content.encode()).hexdigest()
        lifetime = 3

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

        if key is not None:
            prior = db.execute(
                "SELECT played FROM cues WHERE session=? AND kind=? AND turn=?",
                (session, event, key),
            ).fetchone()
            if prior and prior[0] > now - lifetime:
                return
            db.execute("INSERT OR REPLACE INTO cues VALUES (?, ?, ?, ?)",
                       (session, event, key, now))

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
    actions.add_argument("event", nargs="?", help="Codex hook event name")
    actions.add_argument("--list", action="store_true", help="list the twelve clip filenames")
    actions.add_argument("--preview", nargs="?", const="ura.mp3", choices=ALL_CLIPS,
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

    if args.event not in EVENTS:
        return 0  # Old hook registrations may still be draining after an upgrade.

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
