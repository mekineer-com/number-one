# Number One

A first officer for your coding crew. Number One follows your conversations with Claude Code and Codex agents and speaks up when something might slip past you: agents contradicting each other, a question left unanswered, a settled decision being reopened, or a simpler way to the goal. Otherwise Number One stays quiet.

Number One is a Claude Code session guided by the example [CLAUDE.md](CLAUDE.md). `crew.py` does the listening: the script wakes your first officer each time an agent finishes a reply, and skips the progress chatter while helpers run. On an X11 desktop, `crew.py` also pops up a small button with the agent's name whenever any watched agent finishes a reply, including Number One (a "(quiet)" reply doesn't pop up). Click the name to jump to that agent's window, or ✕ to dismiss it.

The watcher follows existing Claude Code and Codex CLI sessions. The script doesn't start agents, send them prompts, or change their transcripts.

## Try it

1. Clone this repository on the machine where the agents run. The watcher needs Python 3.8+; no pip install is needed.
2. Copy `roster.example.json` to `roster.json`. Set `user` to your name, so Number One sees who wrote each message. Give each session a name and replace its example path with the path to its actual transcript, relative to your home directory. Claude Code transcripts are under `~/.claude/projects/`; Codex CLI rollouts are under `~/.codex/sessions/`. If a pattern matches several files, the newest one wins. Pick a specific session, not an entire project. You can list Number One's own session under the `advisor` name: the watcher never prints those replies, so Number One won't wake on them, but they can still show as desktop popups.
3. Run `python3 crew.py --peek` before starting the watcher. Fix any "no transcript found" messages now; otherwise the watcher can wait indefinitely for a session it can't see. This check doesn't advance the reading position.
4. Start Claude Code in the clone and ask: **“Watch the crew.”** Number One runs the watcher in the background, wakes on each finished reply, and follows the CLAUDE.md instructions to decide whether to speak. To watch the output yourself instead, use `python3 crew.py --watch`. Use one watcher per clone: they share a reading position.

The watcher's output includes your messages, so Number One reads both sides of each conversation. Only follow conversations you're comfortable sharing with Number One. The watcher itself makes no network calls. Its local roster, reading position, held replies, and notification log are excluded from Git.

## Shared project conversation

`chat.py` uses the same roster, independently of the watcher. In each CLI,
add command hooks for `UserPromptSubmit` and `Stop` to run
`python3 /absolute/path/to/chat.py hook codex` or
`python3 /absolute/path/to/chat.py hook claude`. Trust the hooks in Codex.
They do nothing until you enroll a chat:

```sh
python3 chat.py enroll /path/to/project Builder Reviewer
python3 chat.py leave Reviewer
```

An enrolled chat adds future prompts and final replies to the project's
`CHAT.md`, with a blank line between messages, without waking anyone. On your
next prompt the agent gets up to six new message numbers and authors, newest
entries only, excluding its own replies. Joining an existing chat gives the same
short catch-up. Older entries stay in the file and aren't queued for later prompts.
The advisor contributes to `CHAT.md` but receives no references,
since the watcher already supplies its context. Background task notices
and the advisor's `(quiet)` aren't shared. Other Claude chats skip progress
updates during background work; direct replies to follow-up messages still count.
Enrollment pins the current roster session, even when its path is a wildcard.
Re-enroll a name to follow a new session or switch its project. Wait for the
current reply to finish before switching. Leave to stop sharing future turns.
For a short visit to another project, read the end of its `CHAT.md` without
switching enrollment.

Start a message with `P:` to keep it and its reply out of `CHAT.md`. Let the
reply and any background work finish before switching between personal and shared
messages. An agent can also use `P:` to leave just its reply out. The watcher
can still see these exchanges.

To let the advisor choose where to share, add `"advisor_projects"` to
`roster.json`, for example `{"AC": "~/apps-codex", "GC": "~/gemini-cli"}`.
Enroll each project first. Prefix a message to or from the advisor with one tag,
such as `AC:`. Only that project's log gets the message, without the tag.
Untagged exchanges stay out of both logs.

Edit the shared file in any text editor. Keep the message numbers intact.
Archive it as `_archive/CHAT-*.md` after everyone has caught up: numbering
continues, but only the active file is announced. Enrolling excludes these
paths from Git locally.

## When Number One wakes

Codex marks each finished turn, so the watcher can skip its progress updates. Claude Code can mark "Started three reviewers" as a finished reply too. While helpers run, the watcher holds those replies. When Claude reports back after the helpers finish, Number One gets only the latest reply, not the backlog. Direct answers to follow-up questions still come through. The watcher only knows about helpers and background jobs started through Claude Code's own tools.

**Why skip progress updates?** We sampled 50 exchanges with progress updates. The updates alone contained more text than the final replies. Two AI reviewers flagged four details missing from the replies that could have changed Number One's advice. Three reached Number One later. We didn't study mid-turn interruptions. (Aster, December 2026)

On an X11 desktop, the name buttons use `xdotool` and Python GTK 3 bindings. Match each agent's window title to the agent's name in your roster; `colors` in the roster sets each name's popup dot. Terminal output works without either dependency.

Run the tests with `python3 test_crew.py`. They use temporary transcripts, not your conversations.

## License

GPLv3. See [LICENSE](LICENSE).
