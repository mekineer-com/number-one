"""Keep a local project conversation for explicitly enrolled crew sessions."""

import argparse
import fcntl
import glob
import json
import os
import re
import shlex
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


STATE = Path(os.environ.get("CREW_CHAT_STATE", Path.home() / ".local/state/crew-chat/state.json"))
SESSION = re.compile(r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.jsonl$", re.I)
ENTRY = re.compile(r"^#([1-9][0-9]*) ([^:\n]+): ", re.M)
MAX_REFS = 6
BLOCK = 2000
KEEP = 100
DEFAULT_ARCHIVE = "_archive/doc-versions"


@contextmanager
def locked_state():
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with STATE.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(STATE.read_text()) if STATE.exists() else {"chats": {}, "last": {}}
        yield state


def save(state):
    pending = STATE.with_suffix(".tmp")
    pending.write_text(json.dumps(state, indent=2) + "\n")
    pending.replace(STATE)


def entries(path):
    try:
        with path.open(encoding="utf-8", errors="replace") as log:
            for line in log:
                match = ENTRY.match(line)
                if match:
                    yield int(match[1]), match[2]
    except FileNotFoundError:
        pass


def append(path, number, author, text, folder):
    with path.open("a+b") as log:
        if log.tell():
            log.seek(-1, os.SEEK_END)
            log.write(b"\n" if log.read(1) == b"\n" else b"\n\n")
        log.write(f"#{number} {author}: {text}\n".encode("utf-8"))
    if number >= BLOCK + KEEP:
        try:
            archive(path, number, folder)
        except (OSError, ValueError) as error:
            # The message is already written. Finish the hook and retry next time.
            print(f"crew chat: archive deferred: {error}", file=sys.stderr)


def archive_folder(state, root):
    return Path(root) / state.get("archives", {}).get(str(root), DEFAULT_ARCHIVE)


def archive_path(folder, end):
    return folder / f"CHAT-{end - BLOCK + 1}-{end}.md"


def archive(path, number, folder):
    """Move overdue blocks under the same lock as append."""
    first = next(entries(path), (number,))[0]
    end = ((first - 1) // BLOCK + 1) * BLOCK
    while end + KEEP <= number:
        split_archive(path, end, archive_path(folder, end))
        end += BLOCK


def clear_interrupted_archives(root):
    # The project lock excludes other writers. Only remove our two staging files.
    for folder in root.glob(".crew-archive-*"):
        if folder.is_symlink() or not folder.is_dir() or folder.stat().st_uid != os.getuid():
            continue
        files = list(folder.iterdir())
        if all(f.name in ("block.part", "retained.part") and not f.is_symlink()
               and f.is_file() for f in files):
            for f in files:
                f.unlink()
            folder.rmdir()


def split_archive(path, end, dest):
    data = path.read_bytes()
    split = next((m.start() for m in re.finditer(rb"^#([1-9][0-9]*) [^:\n]+: ", data, re.M)
                  if int(m[1]) > end), 0)
    if not split:
        return
    keep_local(path.parent, dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    clear_interrupted_archives(path.parent)
    with TemporaryDirectory(prefix=".crew-archive-", dir=path.parent) as staging:
        tmp = Path(staging) / "retained.part"
        tmp.write_bytes(data[split:])
        block = Path(staging) / "block.part"
        block.write_bytes(data[:split])
        if not dest.exists() or dest.read_bytes() != data[:split]:
            os.link(block, dest)  # Publish complete bytes without replacing an existing file.
        block.unlink()  # No staging copy left if killed just after replacing CHAT.md.
        if path.read_bytes() != data:
            raise ValueError(f"{path} changed during archiving; kept both files")
        tmp.replace(path)


def catch_up(rows, name, chat):
    own = {name, f"{chat['user']} \u2192 {name}"}
    previous = [n for n, author in rows if author not in own]
    return previous[-MAX_REFS:][0] - 1 if previous else 0


def unread(name):
    output = []
    with locked_state() as state:
        chat = state["chats"][name]
        root = chat["project"]
        path = Path(root) / "CHAT.md"
        if not path.exists():
            return
        text = path.read_text(encoding="utf-8", errors="replace")
        rows = list(ENTRY.finditer(text))
        cursor = chat.get("read")
        if cursor is None:
            cursor = catch_up(((int(m[1]), m[2]) for m in rows), name, chat)
        own = {name, f"{chat['user']} \u2192 {name}"}
        pending = [i for i, m in enumerate(rows) if int(m[1]) > cursor and m[2] not in own]
        folder = archive_folder(state, root)
        due = state["last"][root] - KEEP
        first = int(rows[0][1]) if rows else due + 1
        next_end = ((first - 1) // BLOCK + 1) * BLOCK
        if next_end <= due:
            output.append(f"Archive overdue: check {archive_path(folder, next_end)}; messages remain in {path}.")
        for end in range((cursor // BLOCK + 1) * BLOCK, min(first, due + 1), BLOCK):
            older = archive_path(folder, end)
            if older.exists():
                output.append(f"Earlier messages: {older}")
        for pos, i in enumerate(pending[:MAX_REFS]):
            stop = rows[i + 1].start() if i + 1 < len(rows) else len(text)
            if pos:
                output.append("")
            output.append(text[rows[i].start():stop].rstrip())
        if len(pending) > MAX_REFS:
            output.append(f"{len(pending) - MAX_REFS} more; run unread again.")
            cursor = int(rows[pending[MAX_REFS - 1]][1])
        elif rows:
            cursor = max(cursor, int(rows[-1][1]))
        chat["read"] = cursor
        save(state)
    # A stalled pipe must not hold up the hooks in every project.
    if output:
        print("\n".join(output))


def claude_reply_ready(chat, event):
    tasks = {task["id"]: task.get("type") for task in event.get("background_tasks") or ()}
    previous = set(chat.get("pending", ()))
    new = tasks.keys() - set(chat.get("seen", previous))
    pending = previous & tasks.keys()
    human = chat.pop("human_prompt_id", None)
    answering = human is not None and human == event.get("prompt_id")
    if answering and new:  # A status question alone doesn't abandon the review's shells.
        pending = {task for task in pending if tasks[task] == "subagent"}
    pending |= new
    chat["seen"] = sorted(tasks)
    chat["pending"] = sorted(pending)
    return not pending or (answering and not new)


def hook(provider, event):
    kind = event.get("hook_event_name")
    if kind not in ("UserPromptSubmit", "Stop"):
        return
    prompt = kind == "UserPromptSubmit"
    if provider == "codex" and prompt and event.get("agent_id"):
        return
    text = event.get("prompt" if prompt else "last_assistant_message") or ""
    if provider == "claude" and prompt and (
        text.lstrip().startswith("<agent-message ")
        or (re.match(r"\s*(?:<system-reminder>\s*)?<task-notification>", text)
            and "</task-notification>" in text)
    ):
        return
    text = " ".join(text.strip().splitlines())
    if not STATE.is_file() or (not text and (prompt or provider != "claude")):
        return

    with locked_state() as state:
        for name, chat in state["chats"].items():
            if (chat["provider"], chat["session"]) == (provider, event.get("session_id")):
                break
        else:
            return

        projects = None
        if chat["advisor"]:
            if "roster" not in chat:
                raise ValueError(f"Re-enroll {name} from its advisor folder before sharing messages.")
            roster = Path(chat["roster"])
            projects = json.loads(roster.read_text()).get("advisor_projects")
        if projects:
            tag, sep, body = text.partition(":")
            target = projects.get(tag) if sep and tag != "P" else None
            if target:
                text = body.lstrip()

        if prompt:
            if text.startswith("P:"):
                # The advisor can post unrelated watcher replies between human turns.
                chat["personal"] = (event.get("prompt_id") if chat["advisor"] else None) or True
            elif chat.pop("personal", None):
                save(state)
        if provider == "claude" and not chat["advisor"]:
            if prompt:
                chat["human_prompt_id"] = event.get("prompt_id")
            elif not claude_reply_ready(chat, event) or not text:
                save(state)
                return
        personal = chat.get("personal")
        if personal and (personal is True or personal == event.get("prompt_id")):
            if not prompt:
                del chat["personal"]
            save(state)
            return
        if not prompt and text.startswith("P:"):
            save(state)
            return

        root = chat["project"]
        if projects:
            if not target:
                return
            root = str((roster.parent / Path(target).expanduser()).resolve())
            if root not in state["last"]:
                raise ValueError(f"Enroll the advisor project {root} before routing {tag}: there.")
        if not text or (not prompt and chat["advisor"] and text == "(quiet)"):
            return

        path = Path(root) / "CHAT.md"
        rows = list(entries(path))
        number = max(state["last"].get(root, 0), max((n for n, _ in rows), default=0)) + 1
        author = f"{chat['user']} \u2192 {name}" if prompt else name
        append(path, number, author, text, archive_folder(state, root))
        state["last"][root] = number
        refs = []
        if prompt and not chat["advisor"]:
            if "read" not in chat:
                chat["read"] = catch_up(rows, name, chat)
            since = max(chat["announced"], chat["read"])
            refs = [f"#{n} {author}" for n, author in rows
                    if n > since and author != name][-MAX_REFS:]
            chat["announced"] = number
        save(state)
    if refs:
        context = "CHAT.md: " + ", ".join(refs)
        context += "\n" + shlex.join(["python3", str(Path(__file__).resolve()), "unread", name])
        return {"hookSpecificOutput": {"hookEventName": kind, "additionalContext": context}}


def keep_local(root, archive):
    folder = archive.parent.relative_to(root)
    current = root
    for part in folder.parts:
        current /= part
        if current.is_symlink() or (current.exists() and not current.is_dir()):
            raise ValueError(f"chat_archive_dir needs a real directory: {current}")

    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True)

    result = git("rev-parse", "--show-prefix", "--path-format=absolute", "--git-path", "info/exclude")
    if result.returncode:
        return
    if git("ls-files", "--error-unmatch", "--", "CHAT.md").returncode == 0:
        raise ValueError("Untrack CHAT.md before enrolling this project.")
    prefix, filename = result.stdout.splitlines()
    exclude = Path(filename)
    rules = ["/" + glob.escape(prefix) + name for name in
             ("CHAT.md", ".crew-archive-*/", "_archive/CHAT*.md", f"{folder}/CHAT-*.md")]
    existing = exclude.read_text().splitlines() if exclude.exists() else []
    missing = [rule for rule in rules if rule not in existing]
    if missing:
        with exclude.open("a") as f:
            f.write("\n" + "\n".join(missing) + "\n")
    if git("check-ignore", "-q", "--", "CHAT.md").returncode:
        raise ValueError("Git does not ignore CHAT.md. Check the project's ignore rules.")
    if git("check-ignore", "-q", "--", str(archive)).returncode:
        raise ValueError(f"Git does not ignore {archive}")


def configure_archive(state, root, roster):
    old = archive_folder(state, root)
    value = roster.get("chat_archive_dir", str(old.relative_to(root)))
    if not isinstance(value, str) or not value.isprintable() or value != value.strip():
        raise ValueError("chat_archive_dir must be a string without control characters or outer spaces.")
    relative = Path(value)
    if (not relative.parts or relative.is_absolute() or value.startswith("~")
            or any(c in value for c in ":\\*?[]")
            or any(part in ("..", ".git", "CHAT.md") for part in relative.parts)):
        raise ValueError("chat_archive_dir must be a relative folder inside the project.")
    folder = root / relative
    if folder != old and old.is_dir():
        if any(re.fullmatch(r"CHAT-\d+-\d+\.md", p.name) for p in old.iterdir()):
            raise ValueError(f"Move the chat archives from {old} to {folder} before re-enrolling.")
    keep_local(root, archive_path(folder, BLOCK))
    state.setdefault("archives", {})[str(root)] = str(relative)


def enroll(root, names, roster_path):
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"Project directory does not exist: {root}")
    roster = json.loads(roster_path.read_text())
    chats = {}
    for name in names:
        provider, pattern = roster["sessions"][name]
        session = SESSION.search(pattern)
        if not session:
            matches = glob.glob(str(Path.home() / pattern))
            if matches:
                session = SESSION.search(max(matches, key=os.path.getmtime))
        if not session or provider not in ("codex", "claude"):
            raise ValueError(f"{name}: roster needs a specific Codex or Claude session ID")
        chats[name] = {"provider": provider, "session": session[1], "project": str(root),
                       "user": roster["user"], "advisor": name == roster.get("advisor", "Number One")}
        if chats[name]["advisor"]:
            chats[name]["roster"] = str(roster_path.absolute())
    if len({(chat["provider"], chat["session"]) for chat in chats.values()}) != len(chats):
        raise ValueError("Two roster names resolve to the same session.")
    with locked_state() as state:
        rows = list(entries(root / "CHAT.md"))
        last = max(state["last"].get(str(root), 0), max((n for n, _ in rows), default=0))
        for name, chat in chats.items():
            binding = dict(chat, announced=0, read=catch_up(rows, name, chat))
            for old_name, old in list(state["chats"].items()):
                if (chat["provider"], chat["session"]) == (old["provider"], old["session"]):
                    if old["advisor"] != chat["advisor"]:
                        raise ValueError(f"Use leave {old_name} before changing its advisor role.")
                    if old["project"] == chat["project"]:
                        binding = {**old, **chat}
                    del state["chats"][old_name]
            state["chats"][name] = binding
        configure_archive(state, root, roster)
        state["last"][str(root)] = last
        save(state)
    for name, chat in chats.items():
        print(f"{name}: {root} ({chat['session']})")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("enroll", help="start sharing future turns from roster names")
    add.add_argument("--roster", type=Path, default=os.environ.get("CREW_CHAT_ROSTER", "roster.json"))
    add.add_argument("project", type=Path)
    add.add_argument("names", nargs="+")
    commands.add_parser("leave", help="stop sharing without removing past entries").add_argument("names", nargs="+")
    commands.add_parser("unread", help="read the next shared messages for an enrolled agent").add_argument("name")
    commands.add_parser("hook").add_argument("provider", choices=("claude", "codex"))
    args = parser.parse_args()
    try:
        if args.command == "enroll":
            enroll(args.project, args.names, args.roster)
        elif args.command == "unread":
            unread(args.name)
        elif args.command == "leave":
            with locked_state() as state:
                for name in args.names:
                    state["chats"].pop(name, None)
                save(state)
        else:
            result = hook(args.provider, json.load(sys.stdin))
            if result:
                print(json.dumps(result))
    except (KeyError, OSError, ValueError) as e:
        parser.exit(1, f"crew chat: {e}\n")


if __name__ == "__main__":
    main()
