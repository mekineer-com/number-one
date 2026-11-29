# Number One

A first officer for the days when several coding agents are working and you don't want to read every update.

Say your reviewer launches three helpers. You don't need three interruptions saying they started. You might want to hear that the review is finished, or that its conclusion contradicts the builder's. **`crew.py` watches for replies. Your Claude assistant reads them and decides whether it has anything worth saying.** The example [CLAUDE.md](CLAUDE.md) gives it that job.

The watcher follows existing Claude Code and Codex CLI sessions. It doesn't start agents, send them prompts, or change their transcripts.

## Try it

1. Clone this repository on the machine where the agents run. The watcher needs Python 3.8+; no pip install is needed.
2. Copy `roster.example.json` to `roster.json`. Set `user` to your name, so the first officer sees who wrote each message. Give each session a name and replace its example path with the path to its actual transcript, relative to your home directory. Claude Code transcripts are under `~/.claude/projects/`; Codex CLI rollouts are under `~/.codex/sessions/`. If a pattern matches several files, the newest one wins. Pick a specific session, not an entire project. You can list the first officer's own session under the `advisor` name: the watcher never prints those replies, so it won't wake itself, but it can still show them as desktop popups.
3. Run `python3 crew.py --peek` before starting the watcher. Fix any "no transcript found" messages now; otherwise it can wait indefinitely for a session it can't see. This check doesn't advance the reading position.
4. Start Claude Code in the clone and ask: **“Watch the crew.”** Claude runs the watcher in the background. A final reply wakes it; the instructions decide whether it speaks. To watch the output yourself instead, use `python3 crew.py --watch`. Use one watcher per clone: they share a reading position.

The watcher's output includes your messages for context. Only follow conversations you're comfortable sharing with the assistant reading that output. The watcher itself makes no network calls. Its local roster, reading position, held replies, and notification log are excluded from Git.

## How it decides to wake

Codex marks each finished turn, so every Codex reply wakes the assistant. Claude can also finish speaking because it is waiting for helpers. For Claude, the watcher uses recorded task IDs to hold those interim replies; a direct answer to a new user question can still come through while earlier helpers run. It cannot see detached work that Claude itself doesn't track.

On an X11 desktop, optional name buttons use `xdotool` and Python GTK 3 bindings. Match the window title to the name in your roster to use them; `colors` in the roster sets each name's popup dot. Terminal output works without either dependency.

Run the tests with `python3 test_crew.py`. They use temporary transcripts, not your conversations.

## License

GPLv3. See [LICENSE](LICENSE).
