#!/usr/bin/env python3
"""Play one Usagi cue for a Codex hook event on macOS or Windows."""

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
    "ura": ("wula-high.mp3", "ura.mp3"),
}
ATTENTION = tuple(clip for clips in VOICES.values() for clip in clips)
# Match the two louder Ura recordings to the level of the other attention cues.
CUE_GAIN = {"ura.mp3": 0.45, "wula-high.mp3": 0.78}
BIRTHDAY = "birthday-spell-v2.wav"
COMPLETION = "puriyaha.mp3"
QUESTION = "red-yaha.wav"
REQUIRED_CLIPS = ("bryy.mp3", "fight.mp3", "haiyaha.mp3", "huh.mp3", "puriyaha.mp3",
                  "sniff.mp3", "unayaha.mp3", "ura.mp3", "wula-high.mp3", "wulala.mp3",
                  "wuyayiha.mp3", "yaha-long.mp3")
ALL_CLIPS = (*REQUIRED_CLIPS, BIRTHDAY, QUESTION)
PROMPT_EVENT = "UserPromptSubmit"
EVENTS = ("PermissionRequest", "PreToolUse", PROMPT_EVENT, "Stop")
QUESTION_TOOLS = {"request_user_input", "request_user_input_async"}
PACK = Path(__file__).resolve().parent
SOUNDS = PACK / "sounds"
DATABASE = PACK / "state" / "cues.sqlite3"
WINDOWS = sys.platform == "win32"
PLAYER = "/usr/bin/afplay"
VOLUME = 0.45


def playback_volume(name, *, completion=False):
    # Keep the stereo completion cue at its previous level and previews at full gain.
    gain = 0.72 if completion else CUE_GAIN.get(name, 1)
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
        remaining = list(available)
    if history and len(remaining) > 1:
        last = max(history, key=history.get)
        remaining = [voice for voice in remaining if last not in VOICES[voice]]
    voice = random.choice(remaining)
    clips = available[voice]
    return min(clips, key=lambda clip: history.get(clip, 0))


def record_clip(db, available, name):
    """Advance the current round without overwriting intervening permission cues."""
    played = {row[0] for row in db.execute("SELECT voice FROM voice_round")}
    if played.issuperset(available):
        db.execute("DELETE FROM voice_round")
    voice = next(voice for voice, clips in available.items() if name in clips)
    db.execute("INSERT OR IGNORE INTO voice_round VALUES (?)", (voice,))
    db.execute("""INSERT OR REPLACE INTO rotation
                  SELECT ?, COALESCE(MAX(last_play), 0) + 1 FROM rotation""", (name,))


def replay_helper():
    """Return the verified replay command and its installed protocol version."""
    if WINDOWS:
        return None, None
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


def windows_media_command(path, gain):
    """Play a bundled local file through Windows PowerShell's WPF media player."""
    powershell = Path(os.environ.get("SystemRoot", "")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    if not powershell.is_absolute() or not powershell.is_file():
        raise OSError("Cannot find Windows PowerShell. Install FFmpeg with ffplay and rerun install.py.")
    # Path.as_uri percent-encodes quotes, spaces and PowerShell metacharacters.
    # Use a dispatcher so the async hook stays alive until playback actually ends.
    uri = path.as_uri().replace("'", "%27")
    script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationCore
$player = [System.Windows.Media.MediaPlayer]::new()
$frame = [System.Windows.Threading.DispatcherFrame]::new()
$state = @{{ played = $false }}
$player.add_MediaEnded({{ $state.played = $true; $frame.Continue = $false }})
$player.add_MediaFailed({{
    param($sender, $failure)
    $frame.Continue = $false
    [Console]::Error.WriteLine('WPF HRESULT 0x' + $failure.ErrorException.HResult.ToString('X8'))
}})
try {{
    $player.Volume = {float(gain):.6f}
    $player.Open([Uri]::new('{uri}'))
    $player.Play()
    [System.Windows.Threading.Dispatcher]::PushFrame($frame)
}} finally {{ $player.Close() }}
if (-not $state.played) {{ exit 1 }}
"""
    return [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-STA", "-Command", script]


def playback_command(name, gain):
    path = SOUNDS / name
    if not WINDOWS:
        return [PLAYER, "-v", gain, str(path)]
    try:
        record = json.loads((PACK / "install.json").read_bytes())
    except (ValueError, OSError) as exc:
        raise OSError("Cannot read install.json. Rerun py -3 install.py.") from exc
    if isinstance(record, dict) and record.get("windows_player") == "wpf":
        return windows_media_command(path, gain)
    try:
        player = Path(record["ffplay"])
        if not player.is_absolute() or player.name.lower() != "ffplay.exe" or not player.is_file():
            raise FileNotFoundError(player)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise OSError("Cannot find ffplay.exe. Check PATH and rerun py -3 install.py.") from exc
    return [str(player), "-nodisp", "-autoexit", "-nostats", "-loglevel", "error", "-vn", "-sn",
            "-af", f"volume={gain}", "-protocol_whitelist", "file",
            "-f", path.suffix[1:], "-i", str(path)]


def windows_question_command(*, offscreen=False):
    """Use only the helper and sprite strip recorded by the opt-in installer."""
    if not WINDOWS:
        return None
    try:
        record = json.loads((PACK / "install.json").read_bytes())
        if not isinstance(record, dict) or record.get("windows_question_replay") is not True:
            return None
        paths = [PACK / "UsagiQuestion.cs", PACK / "waiting.png"]
        for path in paths:
            expected = record["files"][str(Path("chiikawa-usagi") / path.name)]
            if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                return None
        shell = Path(os.environ.get("SystemRoot", "")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        if not shell.is_absolute() or not shell.is_file():
            return None
        source, sheet = [p.as_uri().replace("'", "%27") for p in paths]
    except (ValueError, OSError, KeyError, TypeError):
        return None
    # Use framework assemblies already present with Windows PowerShell.
    mode = "$true" if offscreen else "$false"
    script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName WindowsBase,PresentationCore,PresentationFramework,UIAutomationTypes,UIAutomationClient,System.Xaml
$refs = @('System.dll', 'System.Core.dll',
    [System.Windows.Rect].Assembly.Location, [System.Windows.Media.Visual].Assembly.Location,
    [System.Windows.Window].Assembly.Location, [System.Windows.Automation.ControlType].Assembly.Location,
    [System.Windows.Automation.AutomationElement].Assembly.Location, [System.Xaml.XamlReader].Assembly.Location)
Add-Type -LiteralPath ([uri]'{source}').LocalPath -ReferencedAssemblies $refs
exit ([UsagiQuestion]::Run(([uri]'{sheet}').LocalPath, {mode}))
"""
    return [str(shell), "-NoProfile", "-NoLogo", "-NonInteractive", "-STA", "-Command", script]


def play_windows_question(db, session, key, name, gain, panel):
    """Allow redelivery only if this question failed before its first successful cue."""
    generation = os.urandom(16).hex()
    db.execute("INSERT INTO cues VALUES ('', 'windows-question', ?, ?)", (generation, time.time()))
    db.commit()  # Other hooks must be able to cancel playback while we wait.
    delivered = False

    def active():
        return db.execute("SELECT 1 FROM cues WHERE kind='windows-question' AND turn=?",
                          (generation,)).fetchone() is not None

    def finish(player, timeout):
        nonlocal delivered
        finish_windows_playback(player, name, timeout=timeout)
        delivered = True

    try:
        audio = playback_command(name, gain)
        if panel:
            play_question_panel(panel, audio, active, finish)
        elif active():
            finish(launch(audio), 8)
        return delivered
    except OSError:
        if not delivered and key is not None:
            # Keep the duplicate record. Only the current generation can give
            # this ID a retry, and newer input revokes it in either race order.
            db.execute("""UPDATE cues SET kind='windows-question-retry', session=?, turn=?
                          WHERE kind='windows-question' AND turn=?""", (session, key, generation))
            db.commit()
        raise


def play_question_panel(command, audio, active, finish):
    """Read timing signals from the Windows panel and fall back to voice alone."""
    import queue
    import threading

    def single():
        if active():
            finish(launch(audio), 5)

    try:
        panel = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError:
        single()
        return

    events = queue.Queue()

    def read_events():
        try:
            for line in panel.stdout:
                events.put(line.strip())
        finally:
            events.put(None)

    reader = threading.Thread(target=read_events, daemon=True)
    player = None
    started = None
    repeated = False
    cancelled = False
    try:
        reader.start()
        # Leave time for one audio fallback if UI Automation hangs. The hook
        # has a 10 s budget including both process launches.
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            if not active():
                return
            try:
                event = events.get(timeout=0.075)
            except queue.Empty:
                continue
            if event is None:
                break
            if event == b"cancel":
                cancelled = True
                return
            if not active():
                return
            if event == b"cue 0" and started is None:
                player = launch(audio)
                started = time.monotonic()
                deadline = started + 6.3
            elif (event == b"cue 1" and started is not None and not repeated
                  and time.monotonic() - started >= 2.5 and player.poll() is not None):
                finish(player, 1)
                player = launch(audio)
                repeated = True
    finally:
        if panel.poll() is None:
            panel.kill()
        panel.wait()
        reader.join(timeout=0.3)
        panel.stdout.close()
        if player is not None and player.poll() is None:
            if cancelled or not active():
                player.kill()
                player.communicate()
                player = None
            else:
                finish(player, 1)
                player = None
    if started is None:
        single()
    elif player is not None:
        finish(player, 1)


def launch(command):
    options = ({"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS
               else {"start_new_session": True})
    return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE if WINDOWS else subprocess.DEVNULL, **options)


def finish_windows_playback(player, name, timeout=None):
    # ffplay can return zero even when decoding or opening the audio device failed.
    native = isinstance(player.args, list) and Path(player.args[0]).name.lower() == "powershell.exe"
    engine = "Windows Media" if native else "ffplay"
    try:
        _, errors = player.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        player.kill()
        player.communicate()
        raise OSError(f"{engine} timed out playing {name}") from exc
    if player.returncode or errors.strip():
        detail = f"status {player.returncode}" if player.returncode else "playback error"
        if native and errors.startswith(b"WPF HRESULT 0x"):
            detail = errors[:22].decode("ascii", errors="replace")
        raise OSError(f"{engine} {detail} for {name}. Check the audio file and output device.")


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
    tool = identifier(payload, "tool_name")
    if tool.startswith(("functions.", "message_user.")):
        tool = tool.split(".", 1)[1]
    question = event == "PreToolUse" and tool in QUESTION_TOOLS
    birthday = event == PROMPT_EVENT
    completion = event == "Stop"
    if birthday or completion:
        if is_subagent(payload):
            return
    elif event != "PermissionRequest" and not question:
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

    replay = windows_question_command() if WINDOWS and question else None
    player = None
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
                if not (WINDOWS and question and db.execute(
                    "SELECT 1 FROM cues WHERE session=? AND kind='windows-question-retry' AND turn=?",
                    (session, key),
                ).fetchone()):
                    return
            db.execute("INSERT OR REPLACE INTO cues VALUES (?, ?, ?, ?)",
                       (session, event, key, now))

        if WINDOWS and (birthday or question):
            # BEGIN IMMEDIATE makes checking and consuming a retry atomic.
            db.execute("DELETE FROM cues WHERE kind IN ('windows-question', 'windows-question-retry')")

        token = hashlib.sha256(turn.encode()).hexdigest() if turn else ""
        if completion:
            # Stop and notify race for the same entry. Match on session alone
            # only if one of the two events has no turn ID.
            match = """WHERE session=? AND kind='pending-completion'
                       AND (turn='' OR ?='' OR turn=?)"""
            if WINDOWS:
                # A follow-up can reuse a turn ID. Only this attempt may undo its claim.
                claim = "playing-completion:" + os.urandom(16).hex()
                claimed = db.execute("UPDATE cues SET kind=? " + match, (claim, session, token, token))
            else:
                claimed = db.execute("DELETE FROM cues " + match, (session, token, token))
            if not claimed.rowcount:
                return
            name = COMPLETION
        elif birthday:
            if session:
                db.execute("""DELETE FROM cues WHERE session=?
                              AND (kind='pending-completion' OR kind GLOB 'playing-completion:*')""",
                           (session,))
                db.execute("INSERT INTO cues VALUES (?, 'pending-completion', ?, ?)",
                           (session, token, now))
            if not (SOUNDS / BIRTHDAY).is_file():
                return
            name = BIRTHDAY
        elif question and (SOUNDS / QUESTION).is_file():
            name = QUESTION
        else:
            available = {voice: [n for n in clips if (SOUNDS / n).is_file()]
                         for voice, clips in VOICES.items()}
            available = {voice: clips for voice, clips in available.items() if clips}
            if not available:
                raise FileNotFoundError("No installed sounds for " + event)
            name = next_clip(db, available)
            if not (WINDOWS and question):
                record_clip(db, available, name)
        # v1 draws only, v2 owns the birthday audio, v3 also animates questions.
        helper, protocol = replay_helper() if birthday or question else (None, None)
        synchronized = protocol == 3 or (birthday and protocol == 2)
        try:
            gain = playback_volume(name, completion=completion)
            file = str(SOUNDS / name)
            if WINDOWS and question:
                played = play_windows_question(db, session, key, name, gain,
                                               replay if name == QUESTION else None)
                if played and name != QUESTION:
                    # Legacy packs use the permission rotation. Do not consume
                    # a voice on launch failure or when decoding failed.
                    db.execute("BEGIN IMMEDIATE")
                    record_clip(db, available, name)
                return
            if not (synchronized and try_replay([*helper, file, gain])):
                player = launch(playback_command(name, gain))
        except OSError:
            # Preserve the pending completion even if the birthday player fails.
            # Windows questions handle their committed claims separately.
            if birthday:
                db.execute("DELETE FROM cues WHERE session=? AND kind=? AND turn=?", (session, event, key))
                db.commit()
            raise

        if WINDOWS and player is not None:
            db.commit()  # Release the write lock during playback.
            try:
                finish_windows_playback(player, name, timeout=8)
            except OSError:
                if completion:
                    # A newer prompt removes this claim, making a late failure a no-op.
                    db.execute("UPDATE cues SET kind='pending-completion' WHERE session=? AND kind=?",
                               (session, claim))
                    db.commit()
                raise
            if completion:
                db.execute("DELETE FROM cues WHERE session=? AND kind=?", (session, claim))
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
            command = playback_command(args.preview, playback_volume(args.preview))
            if WINDOWS:
                if not (SOUNDS / args.preview).is_file():
                    raise FileNotFoundError(f"{args.preview} is not installed. Use --list to check clips.")
                finish_windows_playback(launch(command), args.preview, timeout=8)
                return 0
            return subprocess.run(command).returncode
        except OSError as error:
            print("Usagi preview:", error, file=sys.stderr)
            return 1

    if args.event not in EVENTS:
        return 0  # Old hook registrations may still be draining after an upgrade.

    try:
        payload = json.load(sys.stdin.buffer)
        if isinstance(payload, dict):
            dispatch(args.event, payload)
    except (ValueError, OSError, sqlite3.Error) as error:
        # Sound errors must not prevent Codex from executing the user's task.
        print("Usagi sound:", error, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
