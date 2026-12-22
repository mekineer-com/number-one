# Number One

A first officer for your coding crew. Number One follows your conversations with Claude Code and Codex agents and speaks up when something might slip past you: agents contradicting each other, a question left unanswered, a settled decision being reopened, or a simpler way to the goal. Otherwise Number One stays quiet.

Number One is a Claude Code session guided by the example [CLAUDE.md](CLAUDE.md). `crew.py` does the listening: the script wakes your first officer each time an agent finishes a reply, and skips the progress chatter while helpers run. On an X11 desktop, `crew.py` also pops up a small button with the agent's name whenever any watched agent finishes a reply, including Number One (a "(quiet)" reply doesn't pop up). Click the name to jump to that agent's window, or ✕ to dismiss it.

The watcher follows existing Claude Code and Codex CLI sessions. The script doesn't start agents, send them prompts, or change their transcripts.

## Try it

Clone this repository on the machine where the agents run. The watcher needs Python 3.8+ and no extra packages. From the clone, make a folder for your advisor:

```sh
mkdir Scout && cd Scout
ln -s ../crew.py crew.py
cp ../roster.example.json roster.json
mkdir .claude
printf '{"autoMemoryDirectory":"%s/memory/"}\n' "$PWD" > .claude/settings.local.json
```

1. Edit `roster.json`. Set `user` to your name and `advisor` to the advisor's name. Replace the example sessions with names and transcript paths relative to your home directory. Claude Code transcripts are under `~/.claude/projects/`; Codex CLI rollouts are under `~/.codex/sessions/`. If a pattern matches several files, the newest wins. Pick a specific session, not an entire project.
2. Run `python3 crew.py --peek` to check the paths without advancing the reading position. Fix any "no transcript found" messages before starting.
3. Start Claude Code **in the advisor folder** and ask: **“Watch the crew.”** For desktop notifications from the advisor too, add its session to the roster under its `advisor` name and restart the watcher. The advisor won't wake itself.

One advisor can follow several projects. For a second advisor, repeat the setup with a different name. Each folder has its own roster, memory and reading position. Both inherit the clone's `CLAUDE.md`. Run only one watcher per folder, including when using `python3 crew.py --watch` to read the output yourself.

The watcher's output includes your messages, so Number One reads both sides of each conversation. Only follow conversations you're comfortable sharing with Number One. The watcher itself makes no network calls. Its local roster, reading position, held replies, and notification log are excluded from Git.

**Upgrading from a roster in the clone root?** Stop the watcher. Move your existing `roster.json`, `state.json` and optional `notify.log` into the new folder instead of copying the example. Starting Claude there doesn't move its old conversation or memories. Update the advisor's transcript path in the roster. **Shared chat won't receive the advisor's replies until you re-enroll it from its folder.** Re-enroll after moving or renaming that folder, too.

## Shared project conversation

Install one set of hooks per CLI, regardless of advisor count.
Add command hooks for `UserPromptSubmit` and `Stop` to run
`python3 /absolute/path/to/chat.py hook codex` or
`python3 /absolute/path/to/chat.py hook claude`. Trust the hooks in Codex.
Enroll from the advisor folder. Use unique names across rosters for different
sessions. Include the advisor's own session if you want its advice shared.

```sh
python3 ../chat.py enroll /path/to/project Builder Reviewer
python3 ../chat.py leave Reviewer
```

An enrolled chat adds future prompts and final replies to the project's
`CHAT.md`, with a blank line between messages, without waking anyone. On your
next prompt the agent gets up to six new message numbers and authors, newest
entries only, excluding its own replies. Joining an existing chat gives the same
short catch-up.

Run `python3 ../chat.py unread Builder` to read what Builder missed. Each agent
has its own place in the conversation. Notifications don't mark messages read.
The command skips Builder's replies and prompts addressed to Builder. Joining
or upgrading starts with the latest six messages from others. It prints
up to six messages, oldest first, and says when there are more. Use `tail`
to reread messages without moving that place.

The advisor contributes to `CHAT.md` but receives no references,
since the watcher already supplies its context. Background task notices
and the advisor's `(quiet)` aren't shared. Other Claude chats skip progress
updates during background work; direct replies to follow-up messages still count.
Enrollment reads `./roster.json` (or specify `--roster PATH` or `CREW_CHAT_ROSTER`)
and pins the current session even for a wildcard. Re-enroll a name to follow
a new session, switch projects or use a different roster. Wait for the
current reply to finish before switching. Leave to stop sharing future turns.
For a short visit to another project, read the end of its `CHAT.md` without
switching enrollment.

Start a message with `P:` to keep it and its reply out of `CHAT.md`. Let the
reply and any background work finish before switching between personal and shared
messages. An agent can also use `P:` to leave just its reply out. The watcher
can still see these exchanges.

To let the advisor choose where to share, add `"advisor_projects"` to
`roster.json`, for example `{"AC": "~/apps-codex", "GC": "~/gemini-cli"}`.
Stop the watcher before editing tags and restart it afterward. Chat hooks use
the advisor's roster immediately. Paths are relative to that roster unless
absolute or starting with `~/`. Reserve `P:` for personal messages.
Enroll each project, then enroll the advisor. Prefix a message to or from the advisor with one tag,
such as `AC:`. Only that project's log gets the message, without the tag.
Untagged exchanges stay out of both logs.

Edit the shared file in any text editor while the crew is idle. Keep the message numbers intact.
At #2100, the first 2,000 numbers move to `_archive/doc-versions/CHAT-1-2000.md` by default.
At #4100 the next 2,000 move, and so on. The latest 100 stay in `CHAT.md`.
`unread` points to the archive if you fell behind. Both paths are excluded
from Git locally.

To change the folder, set `"chat_archive_dir": "notes/chat"` in `roster.json`
and re-enroll one agent. The path is relative to the project and shared by all
its agents. Omitting the setting keeps the project's current folder. If you
already have archive blocks, move them to the new folder first while the crew is idle.

## When your advisor stops answering even simple questions

During a discussion about recovering a lost account, Claude Code started
blocking our advisor's replies. Even "Are you there?" went unanswered.
We [restored his session to the last reply before that discussion](https://github.com/mekineer-com/session-survivor/blob/main/totalitarian-survivor.md).

The watcher (`crew.py`) had already sent him a copy of that discussion
from another agent's session. While catching up, he read the watcher's
saved report and the same discussion in `CHAT.md`. Claude Code blocked
his next reply too.

Before asking your advisor to catch up, stop the watcher and check:

- **What's waiting?** The watcher reads the other agents' conversations
  directly, even if you edited `CHAT.md`. In the advisor's folder, run
  `python3 crew.py --peek` to see pending messages. If you want to handle
  **all** of them yourself, run `python3 crew.py` in your own terminal while
  the crew is idle. It prints the messages once and marks them read.
- **What was already delivered?** Look at the files the advisor read
  after restarting. An old job's output or a temporary copy of the chat
  can still exist even if the watcher has nothing new. Move stale copies
  to your private backup.
- **What's shared?** If the team wants to remove an exchange from
  `CHAT.md`, wait until everyone is idle. Back up the file, remove the
  complete entries and leave the remaining numbers alone.

Talk to your advisor directly first. Once the conversation is back where
you want it, ask the advisor to watch the crew again.

## When Number One wakes

Codex marks each finished turn, so the watcher can skip its progress updates. Claude Code can mark "Started three reviewers" as a finished reply too. While helpers run, the watcher holds those replies. When Claude reports back after the helpers finish, Number One gets only the latest reply, not the backlog. Direct answers to follow-up questions still come through. The watcher only knows about helpers and background jobs started through Claude Code's own tools.

**Why skip progress updates?** We sampled 50 exchanges with progress updates. The updates alone contained more text than the final replies. Two AI reviewers flagged four details missing from the replies that could have changed Number One's advice. Three reached Number One later. We didn't study mid-turn interruptions. (Aster, December 2026)

On an X11 desktop, the name buttons use `xdotool` and Python GTK 3 bindings. Match each agent's window title to the agent's name in your roster; `colors` in the roster sets each name's popup dot. Terminal output works without either dependency.

Run `python3 test_crew.py` and `python3 test_chat.py` from the clone root. They use temporary transcripts, not your conversations.

## License

GPLv3. See [LICENSE](LICENSE).
