#!/usr/bin/env python3
"""Play one Usagi cue for a Codex hook event on macOS."""

import argparse
import hashlib
from contextlib import closing
import json
import os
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
PROMPT_ALT = "puriyaha.mp3"
COMPLETION = "unayaha.mp3"
REQUIRED_CLIPS = ("bryy.mp3", "fight.mp3", "haiyaha.mp3", "huh.mp3", "puriyaha.mp3",
                  "sniff.mp3", "unayaha.mp3", "ura.mp3", "wula-high.mp3", "wulala.mp3",
                  "wuyayiha.mp3", "yaha-long.mp3")
ALL_CLIPS = (*REQUIRED_CLIPS, BIRTHDAY)
PROMPT_EVENT = "UserPromptSubmit"
EVENTS = ("PermissionRequest", "PreToolUse", PROMPT_EVENT, "Stop")
QUESTION_TOOLS = {"request_user_input", "request_user_input_async"}
PACK = Path(__file__).resolve().parent
SOUNDS = PACK / "sounds"
DATABASE = PACK / "state" / "cues.sqlite3"
PLAYER = "/usr/bin/afplay"
VOLUME = 0.45


def playback_volume(name, *, prompt=False):
    # Match the stereo alternate to the mono spell without changing permission alerts.
    gain = 0.72 if prompt and name == PROMPT_ALT else CUE_GAIN.get(name, 1)
    return str(round(VOLUME * gain, 6))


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


def birthday_helper():
    """Return the verified replay command and its installed protocol version."""
    helper = PACK / "usagi-replay"
    atlas = PACK.parent / "pets/usagi/spritesheet.webp"
    try:
        if helper.is_symlink() or not helper.is_file() or not os.access(helper, os.X_OK) or not atlas.is_file():
            return None, None
        record = json.loads((PACK / "install.json").read_text())
        expected = record["files"]["chiikawa-usagi/usagi-replay"]
        if hashlib.sha256(helper.read_bytes()).hexdigest() != expected:
            return None, None
        return [str(helper), str(atlas)], record.get("replay_protocol", 1)
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def launch(command):
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def try_replay(command):
    try:
        launch(command)
        return True
    except OSError:
        return False


def is_subagent(payload):
    return (bool(identifier(payload, "agent_id", "agent_type", "subagent_id"))
            or payload.get("is_subagent") is True
            or payload.get("source") == "subagent"
            or payload.get("hook_event_name") == "SubagentStop")


def completed_normally(payload):
    # The optional notify adapter forwards its payload as a Stop.
    if (payload.get("agent_sounds_source") == "notify"
            and identifier(payload, "type", "event") != "agent-turn-complete"):
        return False
    unsuccessful = ("failed", "error", "canceled", "cancelled", "interrupted", "aborted")
    return (payload.get("success") is not False
            and not payload.get("error")
            and not any(payload.get(flag) is True for flag in ("is_error", *unsuccessful))
            and identifier(payload, "status").strip().lower() not in unsuccessful)


def dispatch(event, payload):
    """Keep submission, completion and attention alerts independent."""
    tool = identifier(payload, "tool_name").removeprefix("functions.")
    birthday = event == PROMPT_EVENT
    completion = event == "Stop"
    if birthday or completion:
        if is_subagent(payload):
            return
    elif event != "PermissionRequest" and not (event == "PreToolUse" and tool in QUESTION_TOOLS):
        return

    session = identifier(payload, "session_id", "thread-id", "thread_id", "conversation_id")
    turn = identifier(payload, "turn_id", "turn-id")
    request = identifier(payload, "tool_use_id", "request_id")
    key = None
    if completion:
        if not session or not completed_normally(payload) or not (SOUNDS / COMPLETION).is_file():
            return
    elif birthday:
        if not (session or turn or identifier(payload, "prompt")):
            return
        # A follow-up prompt can share the active turn ID. Only suppress immediate
        # repeats of the same submission. Never write prompt text to the database.
        identity = json.dumps([turn, identifier(payload, "prompt")])
        key = hashlib.sha256(identity.encode()).hexdigest()
        lifetime = 3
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

        token = hashlib.sha256(turn.encode()).hexdigest() if turn else ""
        if completion:
            # Stop and notify race for the same entry. Match on session alone
            # only if one of the two events has no turn ID.
            claimed = db.execute("""DELETE FROM cues WHERE session=? AND kind='pending-completion'
                                    AND (turn='' OR ?='' OR turn=?)""", (session, token, token))
            if not claimed.rowcount:
                return
            name = COMPLETION
        elif birthday:
            if session:
                db.execute("DELETE FROM cues WHERE session=? AND kind='pending-completion'", (session,))
                db.execute("INSERT INTO cues VALUES (?, 'pending-completion', ?, ?)",
                           (session, token, now))
            if not (SOUNDS / BIRTHDAY).is_file():
                return
            # Only distinct submissions advance the prompt pair, independently of alerts.
            db.execute("CREATE TABLE IF NOT EXISTS prompt_voice (id INTEGER PRIMARY KEY, clip TEXT NOT NULL)")
            prior = db.execute("SELECT clip FROM prompt_voice WHERE id=1").fetchone()
            alternate = not prior or prior[0] != PROMPT_ALT
            name = PROMPT_ALT if alternate and (SOUNDS / PROMPT_ALT).is_file() else BIRTHDAY
            helper, protocol = birthday_helper()
        else:
            available = {voice: [n for n in clips if (SOUNDS / n).is_file()]
                         for voice, clips in VOICES.items()}
            available = {voice: clips for voice, clips in available.items() if clips}
            if not available:
                raise FileNotFoundError("No installed sounds for " + event)
            name = next_clip(db, available)
        try:
            gain = playback_volume(name, prompt=birthday)
            file = str(SOUNDS / name)
            if not (birthday and protocol == 2 and try_replay([*helper, file, gain])):
                launch([PLAYER, "-v", gain, file])
            if birthday:
                db.execute("INSERT OR REPLACE INTO prompt_voice VALUES (1, ?)", (name,))
        except OSError:
            # Preserve the pending completion even if the birthday player fails.
            # Other failures roll back the claim or the attention rotation.
            if birthday:
                db.execute("DELETE FROM cues WHERE session=? AND kind=? AND turn=?", (session, event, key))
                db.commit()
            raise
    if birthday and protocol == 1:
        try_replay(helper)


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
