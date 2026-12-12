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


VOICES = {
    "huh": ("huh.mp3",),
    "wuyayiha": ("wuyayiha.mp3",),
    "puriyaha": ("puriyaha.mp3",),
    "ura": ("wula-high.mp3", "ura.mp3"),
}
ATTENTION = tuple(clip for clips in VOICES.values() for clip in clips)
# Match the two louder Ura recordings to the level of the other attention cues.
CUE_GAIN = {"ura.mp3": 0.45, "wula-high.mp3": 0.78}
BIRTHDAY = "birthday-spell-v2.wav"
REQUIRED_CLIPS = ("bryy.mp3", "fight.mp3", "haiyaha.mp3", "huh.mp3", "puriyaha.mp3",
                  "sniff.mp3", "unayaha.mp3", "ura.mp3", "wula-high.mp3", "wulala.mp3",
                  "wuyayiha.mp3", "yaha-long.mp3")
ALL_CLIPS = (*REQUIRED_CLIPS, BIRTHDAY)
PROMPT_EVENT = "UserPromptSubmit"
EVENTS = ("PermissionRequest", "PreToolUse", PROMPT_EVENT)
QUESTION_TOOLS = {"request_user_input", "request_user_input_async"}
PACK = Path(__file__).resolve().parent
SOUNDS = PACK / "sounds"
DATABASE = PACK / "state" / "cues.sqlite3"
PLAYER = "/usr/bin/afplay"
VOLUME = 0.45


def playback_volume(name):
    return str(round(VOLUME * CUE_GAIN.get(name, 1), 6))


def identifier(payload, *keys):
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def next_clip(db, available):
    """Draw each voice once per round, alternating takes of the same voice."""
    db.execute("CREATE TABLE IF NOT EXISTS voice_round (voice TEXT PRIMARY KEY)")
    history = dict(db.execute("SELECT clip, last_play FROM rotation"))
    played = {row[0] for row in db.execute("SELECT voice FROM voice_round")}
    remaining = [voice for voice in available if voice not in played]
    if not remaining:
        db.execute("DELETE FROM voice_round")
        remaining = list(available)
    if history and len(remaining) > 1:
        last = max(history, key=history.get)
        remaining = [voice for voice in remaining if last not in VOICES[voice]]
    voice = random.choice(remaining)
    clips = available[voice]
    name = min(clips, key=lambda clip: history.get(clip, 0))
    db.execute("INSERT INTO voice_round VALUES (?)", (voice,))
    db.execute("INSERT OR REPLACE INTO rotation VALUES (?, ?)",
               (name, max(history.values(), default=0) + 1))
    return name


def dispatch(event, payload):
    """Play the birthday cue once per turn, independently of attention alerts."""
    tool = identifier(payload, "tool_name").removeprefix("functions.")
    birthday = event == PROMPT_EVENT
    if not birthday and event != "PermissionRequest" and not (event == "PreToolUse" and tool in QUESTION_TOOLS):
        return

    session = identifier(payload, "session_id", "thread-id", "thread_id", "conversation_id")
    turn = identifier(payload, "turn_id", "turn-id")
    request = identifier(payload, "tool_use_id", "request_id")
    key = None
    if birthday:
        if not (SOUNDS / BIRTHDAY).is_file() or not (session or turn or identifier(payload, "prompt")):
            return
        # Use the turn ID when available. Never write a prompt to the database.
        fallback = "" if turn else identifier(payload, "prompt")
        key = hashlib.sha256(json.dumps([turn, fallback]).encode()).hexdigest()
        lifetime = 86400 if turn else 3
    elif session and request:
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

        if birthday:
            name = BIRTHDAY
        else:
            available = {voice: [n for n in clips if (SOUNDS / n).is_file()]
                         for voice, clips in VOICES.items()}
            available = {voice: clips for voice, clips in available.items() if clips}
            if not available:
                raise FileNotFoundError("No installed sounds for " + event)
            name = next_clip(db, available)
        # A failed launch rolls back both the cooldown and the rotation entry.
        subprocess.Popen([PLAYER, "-v", playback_volume(name), str(SOUNDS / name)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("event", nargs="?", help="Codex hook event name")
    actions.add_argument("--list", action="store_true", help="list installed clips")
    actions.add_argument("--preview", nargs="?", const="ura.mp3", choices=ALL_CLIPS,
                         metavar="CLIP", help="play one clip without changing hook history")
    args = parser.parse_args()
    if args.list:
        print("\n".join(name for name in ALL_CLIPS if (SOUNDS / name).is_file()))
        return 0
    if args.preview:
        try:
            return subprocess.run([PLAYER, "-v", playback_volume(args.preview),
                                   str(SOUNDS / args.preview)]).returncode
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
