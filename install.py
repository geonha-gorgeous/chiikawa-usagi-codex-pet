#!/usr/bin/env python3
"""Install or remove the Usagi pet and macOS sound hooks for the current user."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import shlex
import stat
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent
PACK = Path("chiikawa-usagi")
PET = Path("pets/usagi")
MANIFEST = PACK / "install.json"
HOOKS = Path("hooks.json")
BIRTHDAY = PACK / "sounds" / "birthday-spell-v2.wav"
REPLAY = PACK / "usagi-replay"


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def target(home, relative):
    """Keep every write inside the selected home and respect linked user files."""
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Unexpected install path: {relative}")
    path = home / relative
    if path.resolve() != path or path.is_symlink():
        raise ValueError(f"Linked path requires a manual installation: {path}")
    return path


def replace(path, data, mode=None):
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode is None:
        mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fchmod(out.fileno(), mode)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def apply(home, changes, expected):
    """Preflight all destinations and restore previous contents on write failure."""
    originals = {rel: read(target(home, rel)) for rel in changes}
    if any(originals[rel] != data for rel, data in expected.items() if rel in changes):
        raise ValueError("Configuration changed during installation. Please retry.")
    modes = {rel: stat.S_IMODE((home / rel).stat().st_mode)
             for rel, data in originals.items() if data is not None}
    written = []
    try:
        for rel, data in changes.items():
            mode = 0o700 if rel == REPLAY and data is not None else modes.get(rel)
            if originals[rel] == data and modes.get(rel) == mode:
                continue
            path = target(home, rel)
            if read(path) != originals[rel]:
                raise ValueError(f"File changed during installation; retry: {path}")
            replace(path, data, mode)
            written.append(rel)
    except BaseException:
        for rel in reversed(written):
            replace(home / rel, originals[rel], modes.get(rel))
        raise


def build_replay():
    if sys.platform != "darwin" or int(platform.mac_ver()[0].split(".")[0]) < 14:
        raise ValueError("--replay requires macOS 14 or later.")
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / REPLAY.name
        result = subprocess.run(["/usr/bin/swiftc", "-O", str(ROOT / "hooks/UsagiReplay.swift"),
                                 "-o", str(binary)])
        if result.returncode:
            raise ValueError("Could not build usagi-replay with swiftc.")
        return binary.read_bytes()


def assets(folder, audio, keep_birthday):
    paths = {PET / n: ROOT / "pet/usagi" / n for n in ("pet.json", "spritesheet.webp")}
    if not audio:
        return paths, []
    script = ROOT / "hooks/usagi.py"
    runtime = runpy.run_path(str(script))
    paths[PACK / "usagi.py"] = script
    if folder is not None:
        aliases = {v: k for k, v in json.loads((ROOT / "tools/sound-filenames.json").read_text()).items()}
        missing = []
        for name in runtime["REQUIRED_CLIPS"]:
            source = folder / name
            if not source.is_file() and name in aliases:
                source = folder / aliases[name]
            if not source.is_file():
                missing.append(name)
                continue
            if subprocess.run(["/usr/bin/afinfo", str(source)], capture_output=True).returncode:
                raise ValueError(f"macOS could not read this audio file: {source}")
            paths[PACK / "sounds" / name] = source
        if missing:
            raise ValueError("Missing audio files in " + str(folder) + ": " + ", ".join(missing))
        birthday = folder / runtime["BIRTHDAY"]
        if birthday.is_file():
            if subprocess.run(["/usr/bin/afinfo", str(birthday)], capture_output=True).returncode:
                raise ValueError(f"macOS could not read this audio file: {birthday}")
            paths[BIRTHDAY] = birthday
    events = list(runtime["EVENTS"])
    if BIRTHDAY not in paths and not keep_birthday:
        events.remove(runtime["PROMPT_EVENT"])
    return paths, events


def read_hooks(home):
    raw = read(target(home, HOOKS))
    config = json.loads(raw) if raw is not None else {}
    if not isinstance(config, dict):
        raise ValueError("hooks.json must contain a JSON object.")
    hooks = config.get("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("Expected an object in hooks.json at 'hooks'.")
    for event, groups in hooks.items():
        if not isinstance(groups, list) or any(
            not isinstance(group, dict) or not isinstance(group.get("hooks"), list)
            or any(not isinstance(handler, dict) for handler in group["hooks"])
            for group in groups
        ):
            raise ValueError(f"Unrecognized hooks.json entry for {event}.")
    return config, hooks, raw


def edit_hooks(hooks, previous, requested, created_events):
    """Change only handlers recorded by this installer. Keep other groups in order."""
    owned = {}
    for event in dict.fromkeys([*previous, *requested]):
        old = previous.get(event)
        new = requested.get(event)
        groups = hooks.get(event, [])
        found = False
        for group in list(groups):
            handlers = group["hooks"]
            for item in list(handlers):
                if item.get("type") != "command":
                    continue
                command = item.get("command")
                if old and command == old:
                    if new:
                        item["command"] = new
                        found = True
                        owned[event] = new
                    else:
                        handlers.remove(item)
                        if not handlers:
                            groups.remove(group)
                elif new and command == new:
                    found = True  # An equivalent handler may predate this install.
        if new and not found:
            entry = {"type": "command", "command": new,
                     "timeout": 2 if event in ("Interrupt", "SessionEnd") else 10}
            if event != "SessionEnd":
                entry["async"] = True
            groups.append({"hooks": [entry]})
            if event not in hooks:
                created_events.add(event)
            hooks[event] = groups
            owned[event] = new
        if not groups and old and event in created_events:
            hooks.pop(event, None)
    return owned


def owned_asset(name):
    p = Path(name)
    return (p in {PET / "pet.json", PET / "spritesheet.webp", PACK / "usagi.py", BIRTHDAY, REPLAY} or
            (p.parent == PACK / "sounds" and p.suffix == ".mp3"))


def run(home, uninstall, folder, replay=False):
    if uninstall and replay:
        raise ValueError("--replay cannot be used with --uninstall.")
    manifest_data = read(target(home, MANIFEST))
    old = json.loads(manifest_data) if manifest_data is not None else {}
    if manifest_data is not None and (not isinstance(old, dict) or old.get("version") != 1):
        raise ValueError(f"Unrecognized installer record: {home / MANIFEST}")
    if uninstall and not old:
        print("Usagi is not installed by this installer.")
        return
    had_audio = old.get("audio", False)
    audio = not uninstall and (folder is not None or had_audio)
    keep_birthday = audio and old.get("birthday", False) and target(home, BIRTHDAY).is_file()
    desired, events = ({}, []) if uninstall else assets(folder, audio, keep_birthday)
    if replay:
        if BIRTHDAY not in desired and not keep_birthday:
            raise ValueError(f"--replay requires --sounds DIR with {BIRTHDAY.name} or an installed birthday cue.")
        desired[REPLAY] = build_replay()
    changes = {}
    expected = {}
    previous_files = old.get("files", {})
    files = {}
    keep_audio = audio and folder is None

    for name, checksum in previous_files.items():
        if not owned_asset(name):
            raise ValueError(f"Unexpected installer record: {name}")
        rel = Path(name)
        if rel == REPLAY and not uninstall and not replay:
            if target(home, rel).is_file():
                files[name] = checksum
            continue
        if rel == BIRTHDAY and rel not in desired and keep_birthday:
            files[name] = checksum
            continue
        if keep_audio and rel.parent == PACK / "sounds" and rel != BIRTHDAY:
            files[name] = checksum
            continue
        current = read(target(home, rel))
        if current is not None and digest(current) != checksum:
            if rel in desired:
                raise ValueError(f"Locally modified file. Move it aside before updating: {home / rel}")
            print(f"Keeping locally modified file: {home / rel}")
        elif rel not in desired:
            changes[rel] = None

    for rel, source in desired.items():
        data = source if rel == REPLAY else source.read_bytes()
        current = read(target(home, rel))
        if current is not None and str(rel) not in previous_files:
            if rel == REPLAY:
                raise ValueError(f"Existing helper. Move it aside before installing: {home / rel}")
            if data != current:
                raise ValueError(f"Existing file differs. Move it aside before installing: {home / rel}")
            continue  # A matching pre-existing asset remains user-owned.
        files[str(rel)] = digest(data)
        changes[rel] = data

    record = {"version": 1, "files": files, "audio": audio,
              "birthday": BIRTHDAY in desired or keep_birthday}
    if str(REPLAY) in files:
        # Only an explicit rebuild upgrades an atlas-only helper to synchronized playback.
        record["replay_protocol"] = 2 if replay else old.get("replay_protocol", 1)
    if had_audio or audio:
        config, hooks, raw = read_hooks(home)
        original_config = encoded(config)
        expected[HOOKS] = raw
        command = [sys.executable, str(home / PACK / "usagi.py")]
        requested = {event: shlex.join([*command, event]) for event in events}
        created_events = set(old.get("created_events", []))
        owned = edit_hooks(hooks, old.get("commands", {}), requested, created_events)
        created_hooks = old.get("created_hooks", raw is None)
        created_key = old.get("created_key", "hooks" not in config)
        if hooks or not created_key or not uninstall:
            config["hooks"] = hooks
        else:
            config.pop("hooks", None)
        if uninstall and created_hooks and not config:
            changes[HOOKS] = None
        elif encoded(config) != original_config:
            changes[HOOKS] = encoded(config)
        created_state = old.get("created_state", not target(home, PACK / "state").exists())
        record.update(commands=owned, created_hooks=created_hooks, created_key=created_key,
                      created_events=sorted(created_events), created_state=created_state)

    changes[MANIFEST] = None if uninstall else encoded(record)
    if uninstall and old.get("created_state"):
        for suffix in ("", "-wal", "-shm", "-journal"):
            changes[PACK / "state" / ("cues.sqlite3" + suffix)] = None
    apply(home, changes, expected)
    if uninstall:
        for rel in (PACK / "state", PACK / "sounds", PACK, PET):
            try:
                (home / rel).rmdir()
            except OSError:
                pass  # Keep directories that contain other files.
        print("Removed Usagi's registered hooks and installer-owned files.")
    elif audio:
        print(f"Installed Usagi in {home}. Open /hooks in Codex CLI to review the sound hooks.")
    else:
        print(f"Installed the Usagi pet in {home}. To add sounds, run: python3 install.py --sounds /path/to/mp3-folder")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sounds", type=Path, metavar="DIR",
                      help="import 12 MP3 files and optional birthday-spell-v2.wav")
    mode.add_argument("--uninstall", action="store_true", help="remove this installation")
    parser.add_argument("--replay", action="store_true",
                        help="build the optional three-loop birthday replay helper (macOS 14+, swiftc)")
    args = parser.parse_args()
    if args.replay and args.uninstall:
        parser.error("--replay cannot be used with --uninstall")
    folder = args.sounds.expanduser().resolve() if args.sounds else None
    if not args.uninstall and folder is None and any((ROOT / "sounds").glob("*.mp3")):
        folder = ROOT / "sounds"
    if folder is not None and not folder.is_dir():
        raise ValueError(f"Audio folder does not exist: {folder}")
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve()
    if args.uninstall and not home.exists():
        print("Usagi is not installed by this installer.")
        return
    home.mkdir(parents=True, exist_ok=True)
    fd = os.open(home, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        run(home, args.uninstall, folder, replay=args.replay)
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"Usagi: {exc}")
