import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4


CHAT = Path(__file__).resolve().with_name("chat.py")
HEARTBEAT = ("<system-reminder>\n"
             "<task-notification><status>completed</status></task-notification>\n"
             "</system-reminder>")


class ChatTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sessions = {}
        roster = self.root / "roster.json"
        self.env = {
            "PATH": os.defpath,
            "HOME": str(self.root),
            "CREW_CHAT_STATE": str(self.root / "state.json"),
            "CREW_CHAT_ROSTER": str(roster),
            "GIT_CEILING_DIRECTORIES": str(self.root),
        }
        sessions = {}
        for name, provider in (("Advisor", "claude"), ("Builder", "codex"),
                               ("Observer", "claude"), ("Reviewer", "claude")):
            sid = str(uuid4())
            self.sessions[name] = provider, sid
            if provider == "claude":
                path = Path(f".claude/projects/{name}/{sid}.jsonl")
            else:
                path = Path(f".codex/sessions/2026/01/01/rollout-test-{sid}.jsonl")
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).touch()
            if name == "Advisor":
                path = path.with_name("*.jsonl")
            sessions[name] = [provider, str(path)]
        roster.write_text(json.dumps({
            "user": "Marcos", "advisor": "Advisor", "sessions": sessions,
        }))

    def run_chat(self, *args, payload=None, error=None):
        result = subprocess.run(
            [sys.executable, "-B", str(CHAT), *args],
            input=json.dumps(payload) if payload is not None else "",
            text=True, capture_output=True, cwd=self.root, env=self.env, timeout=5,
        )
        if error:
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(error, result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def set_archive_dir(self, folder):
        roster = self.root / "roster.json"
        config = json.loads(roster.read_text())
        config["chat_archive_dir"] = folder
        roster.write_text(json.dumps(config))

    def enroll(self, project, *names):
        path = self.root / project
        path.mkdir()
        self.run_chat("enroll", str(path), *names)
        return path / "CHAT.md"

    def hook(self, name, event, **data):
        provider, sid = self.sessions[name]
        return self.run_chat("hook", provider, payload={
            "session_id": sid, "hook_event_name": event, "cwd": str(self.root), **data,
        })

    def prompt(self, name, text, refs=""):
        output = self.hook(name, "UserPromptSubmit", prompt=text)
        if not refs:
            self.assertEqual(output, "")
            return
        context = json.loads(output)["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(context.startswith(f"CHAT.md: {refs}"), context)
        self.assertEqual(re.findall(r"#\d+", context), re.findall(r"#\d+", refs))
        self.assertNotIn("BODY:", context)

    def stop(self, name, text, **data):
        self.assertEqual(self.hook(name, "Stop", last_assistant_message=text, **data), "")

    def test_unread_is_not_announced_or_shared_between_readers(self):
        chat = self.enroll("alpha", "Builder", "Observer", "Reviewer")
        self.stop("Reviewer", "one")
        self.prompt("Builder", "already heard", "#1 Reviewer")
        self.stop("Builder", "already said")
        self.prompt("Reviewer", "to another agent", "#2 Marcos \u2192 Builder, #3 Builder")
        self.assertEqual(self.run_chat("unread", "Builder"),
                         "#1 Reviewer: one\n\n#4 Marcos \u2192 Reviewer: to another agent\n")
        self.prompt("Builder", "no repeat")
        self.assertEqual(self.run_chat("unread", "Builder"), "")
        self.assertIn("#3 Builder: already said", self.run_chat("unread", "Observer"))
        self.run_chat("enroll", str(chat.parent), "Builder")
        self.assertEqual(self.run_chat("unread", "Builder"), "")

    def test_archive_keeps_last_hundred_and_unread_pages(self):
        chat = self.enroll("alpha", "Builder", "Reviewer")
        archive = chat.parent / "_archive/doc-versions/CHAT-1-2000.md"
        old = b"#1999 Reviewer: edited\xff\ncontinued\n"
        kept = b"".join(f"#{n} Reviewer: note {n}\n\n".encode() for n in range(2001, 2100))
        chat.write_bytes(old + b"\n#2000 Reviewer: boundary\n\n" + kept.rstrip() + b"\n")
        self.assertFalse(archive.exists())
        self.stop("Reviewer", "new")
        self.assertEqual(archive.read_bytes(), old + b"\n#2000 Reviewer: boundary\n\n")
        self.assertEqual(chat.read_bytes(), kept + b"#2100 Reviewer: new\n")
        page = self.run_chat("unread", "Builder")
        self.assertIn(archive.name, page)
        self.assertIn("#2006 Reviewer: note 2006", page)
        self.assertNotIn("#2007", page)
        self.assertIn("more", page.lower())
        self.assertTrue(self.run_chat("unread", "Builder").startswith("#2007 "))
        self.prompt("Builder", "caught up", ", ".join(f"#{n} Reviewer" for n in range(2095, 2101)))

    def test_git_excludes_archived_chat(self):
        project = self.root / "alpha"
        project.mkdir()
        def git(*args):
            return subprocess.check_output(["git", "-C", str(project), *args], env=self.env, text=True)
        git("init", "-q")
        self.run_chat("enroll", str(project), "Builder")
        git("check-ignore", "-q", "_archive/doc-versions/CHAT-1-2000.md")
        git("check-ignore", "-q", ".crew-archive-abcd/retained.part")
        self.set_archive_dir("notes/chat history")
        self.run_chat("enroll", str(project), "Builder")
        block = "notes/chat history/CHAT-2001-4000.md"
        git("check-ignore", "-q", block)
        (project / "CHAT.md").write_text("#4000 Reviewer: earlier\n\n#4099 Builder: recent\n")
        self.stop("Builder", "new")
        self.assertTrue((project / block).exists())
        self.assertEqual(git("status", "--short"), "")
        (project / "notes/chat history/notes.md").touch()
        self.assertIn("notes.md", git("status", "--short", "-uall"))

    def test_retry_removes_interrupted_staging_only(self):
        chat = self.enroll("alpha", "Builder")
        old = "#2000 Reviewer: earlier\n\n"
        chat.write_text(old + "#2099 Builder: recent\n")
        archive = chat.parent / "_archive/doc-versions/CHAT-1-2000.md"
        archive.parent.mkdir(parents=True)
        stale = chat.parent / ".crew-archive-abc12345"
        stale.mkdir()
        (stale / "retained.part").write_text("#2099 Builder: recent\n")
        (stale / "block.part").write_text(old)
        os.link(stale / "block.part", archive)
        unrelated = chat.parent / ".crew-archive-personal"
        unrelated.mkdir()
        (unrelated / "CHAT.md").touch()
        (chat.parent / ".crew-archive-link1234").symlink_to(unrelated)
        self.stop("Builder", "retry")
        self.assertFalse(stale.exists())
        self.assertTrue((unrelated / "CHAT.md").exists())
        self.assertEqual(archive.read_text(), old)
        self.assertEqual(chat.read_text(), "#2099 Builder: recent\n\n#2100 Builder: retry\n")

    def test_archive_follows_project_not_agent_or_live_roster(self):
        roster = self.root / "roster.json"
        config = json.loads(roster.read_text())
        config["advisor_projects"] = {"A": "alpha", "B": "beta"}
        alpha = self.enroll("alpha", "Advisor")
        roster.write_text(json.dumps(dict(config, chat_archive_dir="notes/chat history")))
        beta = self.enroll("beta", "Builder")
        block = beta.parent / "notes/chat history/CHAT-1-2000.md"
        roster.write_text(json.dumps(config))
        self.run_chat("enroll", str(beta.parent), "Reviewer")
        for path in (alpha, beta):
            path.write_text("#2000 Builder: old\n\n#2099 Builder: recent\n")
        self.stop("Advisor", "B: routed")
        self.stop("Advisor", "A: home")
        self.assertTrue((alpha.parent / "_archive/doc-versions/CHAT-1-2000.md").exists())
        self.assertEqual(block.read_text(), "#2000 Builder: old\n\n")
        for name in ("Builder", "Reviewer"):
            self.assertIn(f"Earlier messages: {block}", self.run_chat("unread", name))

    def test_switch_archive_requires_moving_old_blocks(self):
        chat = self.enroll("alpha", "Builder")
        state = self.root / "state.json"
        legacy = json.loads(state.read_text())
        legacy.pop("archives", None)
        state.write_text(json.dumps(legacy))
        chat.write_text("#2000 Builder: old\n\n#2099 Builder: recent\n")
        self.stop("Builder", "new")
        old = chat.parent / "_archive/doc-versions/CHAT-1-2000.md"
        self.set_archive_dir("history")
        before = state.read_bytes()
        self.run_chat("enroll", str(chat.parent), "Reviewer", error=str(old.parent))
        self.assertEqual(state.read_bytes(), before)
        new = chat.parent / "history" / old.name
        new.parent.mkdir()
        old.rename(new)
        (old.parent / "CHAT-meeting-notes.md").touch()
        self.run_chat("enroll", str(chat.parent), "Reviewer")
        self.assertIn(str(new), self.run_chat("unread", "Builder"))

    def test_bad_archive_folder_does_not_enroll(self):
        project = self.root / "alpha"
        project.mkdir()
        (project / "file").touch()
        (project / "link").symlink_to(self.root)
        for folder in (None, "", " ", ".", "/tmp", "~/chat", "a/../b", ".git", "CHAT.md",
                       "bad\nrule", "logs/*", "file/sub", "link/out"):
            with self.subTest(folder=folder):
                self.set_archive_dir(folder)
                self.run_chat("enroll", str(project), "Builder", error="chat_archive_dir")
                self.assertFalse((self.root / "state.json").exists())

    def test_overdue_archive_never_overwrites_and_points_to_both_blocks(self):
        chat = self.enroll("alpha", "Builder", "Reviewer")
        archive = chat.parent / "_archive/doc-versions/CHAT-1-2000.md"
        archive.parent.mkdir(parents=True)
        archive.write_text("already exists")
        chat.write_text("#2000 Reviewer: one\n\n#2099 Builder: two\n")
        self.stop("Reviewer", "three")
        self.assertEqual(archive.read_text(), "already exists")
        page = self.run_chat("unread", "Builder")
        self.assertIn("Archive overdue", page)
        self.assertNotIn("Earlier messages:", page)
        self.assertIn("#2000 Reviewer: one", page)
        self.assertIn("Archive overdue", self.run_chat("unread", "Builder"))
        self.run_chat("enroll", str(chat.parent), "Observer")
        archive.unlink()
        self.stop("Reviewer", "four")
        self.assertEqual(archive.read_text(), "#2000 Reviewer: one\n\n")
        with chat.open("a") as log:
            log.write("\n#4099 Reviewer: five\n")
        self.stop("Reviewer", "six")
        page = self.run_chat("unread", "Observer")
        self.assertNotIn("Archive overdue", page)
        self.assertIn("CHAT-1-2000.md", page)
        self.assertIn("CHAT-2001-4000.md", page)
        self.assertIn("#4100 Reviewer: six", page)

    def test_existing_enrollment_starts_with_the_announced_catch_up(self):
        chat = self.enroll("alpha", "Builder")
        state = Path(self.env["CREW_CHAT_STATE"])
        data = json.loads(state.read_text())
        del data["chats"]["Builder"]["read"]
        state.write_text(json.dumps(data))
        chat.write_text("".join(f"#{n} Reviewer: note\n" for n in range(1, 11)))
        self.prompt("Builder", "catch up", ", ".join(f"#{n} Reviewer" for n in range(5, 11)))
        page = self.run_chat("unread", "Builder")
        self.assertTrue(page.startswith("#5 Reviewer"))
        self.assertIn("#10 Reviewer", page)

    def test_old_notifications_do_not_mark_messages_read(self):
        chat = self.enroll("alpha", "Builder")
        state = Path(self.env["CREW_CHAT_STATE"])
        data = json.loads(state.read_text())
        del data["chats"]["Builder"]["read"]
        data["chats"]["Builder"]["announced"] = 8
        state.write_text(json.dumps(data))
        chat.write_text("#1 Reviewer: earlier\n" + "".join(f"#{n} Builder: mine\n" for n in range(2, 9)))
        self.assertEqual(self.run_chat("unread", "Builder"), "#1 Reviewer: earlier\n")
        self.run_chat("leave", "Builder")
        self.run_chat("enroll", str(chat.parent), "Builder")
        self.assertEqual(self.run_chat("unread", "Builder"), "#1 Reviewer: earlier\n")

    def test_pinned_wildcard_and_heartbeat_keep_unread_refs(self):
        advisor_dir = self.root / ".claude/projects/Advisor"
        pinned = advisor_dir / f"{self.sessions['Advisor'][1]}.jsonl"
        older = advisor_dir / f"{uuid4()}.jsonl"
        older.touch()
        os.utime(older, (1, 1))
        os.utime(pinned, (2, 2))
        chat = self.enroll("alpha", "Advisor", "Builder")
        self.prompt("Builder", "BODY: first request")

        newer = advisor_dir / f"{uuid4()}.jsonl"
        newer.touch()
        os.utime(newer, (3, 3))
        self.assertEqual(self.hook("Advisor", "UserPromptSubmit", session_id=newer.stem,
                                   prompt="BODY: unpinned prompt"), "")
        self.assertEqual(self.hook("Advisor", "Stop", session_id=newer.stem,
                                   last_assistant_message="BODY: unpinned reply"), "")

        self.prompt("Advisor", HEARTBEAT)
        self.stop("Advisor", "(quiet)")
        self.prompt("Advisor", ' <agent-message from="test">BODY: review</agent-message>')
        self.assertEqual(chat.read_text().splitlines(), ["#1 Marcos \u2192 Builder: BODY: first request"])
        self.prompt("Advisor", HEARTBEAT)
        self.stop("Advisor", "BODY: useful background reply")
        human_prompt = "BODY: What does <task-notification>sample</task-notification> mean?"
        self.prompt("Advisor", human_prompt)
        self.assertTrue(chat.read_text().splitlines()[-1].endswith(f" Marcos \u2192 Advisor: {human_prompt}"))
        self.stop("Advisor", "BODY: direct answer")
        self.prompt("Builder", "BODY: catch up", "#2 Advisor, #3 Marcos \u2192 Advisor, #4 Advisor")

    def test_projects_are_separate_and_numbering_survives_archiving(self):
        chat = self.enroll("alpha", "Observer", "Builder")
        self.enroll("beta", "Reviewer")
        self.prompt("Reviewer", "BODY: beta request")
        self.stop("Reviewer", "BODY: beta reply")

        long_prefix = "BODY: " + "x" * 12000
        self.prompt("Builder", long_prefix + "  tail\n  continued")
        self.stop("Builder", "BODY: alpha reply")
        self.prompt("Observer", "BODY: alpha follow-up", "#1 Marcos \u2192 Builder, #2 Builder")
        self.assertIn(f"#1 Marcos \u2192 Builder: {long_prefix}  tail   continued", chat.read_text().splitlines())

        archive = chat.parent / "_archive"
        archive.mkdir()
        chat.rename(archive / chat.name)
        self.stop("Builder", "BODY: after archive")
        self.assertIn("#4 Builder: BODY: after archive", chat.read_text().splitlines())
        self.prompt("Observer", "BODY: new prompt", "#4 Builder")
        self.prompt("Reviewer", "BODY: another beta prompt")

        self.run_chat("leave", "Builder")
        before = chat.read_text()
        self.stop("Builder", "BODY: not enrolled")
        self.assertEqual(chat.read_text(), before)

    def test_advisor_shares_only_with_the_named_project(self):
        roster = Path(self.env.pop("CREW_CHAT_ROSTER"))
        config = json.loads(roster.read_text())
        alpha = self.enroll("alpha", "Advisor", "Builder")
        beta = self.enroll("beta", "Reviewer")
        config["advisor_projects"] = {"GC": "~/alpha", "AC": "~/beta", "P": "~/alpha"}
        roster.write_text(json.dumps(config))

        self.prompt("Advisor", "BODY: personal question")
        self.stop("Advisor", "BODY: personal reply")
        self.stop("Advisor", "XX: BODY: wrong tag")
        self.stop("Advisor", "AC: (quiet)")
        self.assertFalse(alpha.exists())
        self.assertFalse(beta.exists())

        self.hook("Advisor", "UserPromptSubmit", prompt_id="personal", prompt="P: BODY: private question")
        self.stop("Advisor", "GC: BODY: note for alpha", prompt_id="watcher")
        self.stop("Advisor", "AC: BODY: private answer", prompt_id="personal")
        self.hook("Advisor", "UserPromptSubmit", prompt_id="tag-first", prompt="AC: P: BODY: private question")
        self.stop("Advisor", "AC: BODY: private answer", prompt_id="tag-first")
        self.stop("Advisor", "GC: P: BODY: private note")
        self.prompt("Advisor", "AC: BODY: question for beta")
        self.stop("Advisor", "AC: BODY: note for beta")
        self.assertEqual(alpha.read_text(), "#1 Advisor: BODY: note for alpha\n")
        self.assertEqual(beta.read_text(), "#1 Marcos \u2192 Advisor: BODY: question for beta\n\n"
                                          "#2 Advisor: BODY: note for beta\n")
        self.prompt("Builder", "BODY: alpha catch-up", "#1 Advisor")
        self.prompt("Reviewer", "BODY: beta catch-up", "#1 Marcos \u2192 Advisor, #2 Advisor")

        other = self.root / "second.json"
        other.write_text(json.dumps(dict(config, advisor="Observer", advisor_projects={})))
        self.run_chat("enroll", "--roster", str(other), str(beta.parent), "Observer")
        self.stop("Observer", "second advisor")
        self.stop("Advisor", "still private")
        self.assertEqual(beta.read_text().splitlines()[-1], "#4 Observer: second advisor")
        self.assertNotIn("still private", alpha.read_text())

        config.pop("advisor_projects")
        roster.write_text(json.dumps(config))
        self.stop("Advisor", "now shared")
        self.assertIn("#3 Advisor: now shared", alpha.read_text())

    def test_advisor_shares_unrelated_updates_during_private_work(self):
        chat = self.enroll("alpha", "Advisor")
        jobs = [{"id": "s", "type": "subagent"}]
        self.hook("Advisor", "UserPromptSubmit", prompt_id="question", prompt="P: secret")
        self.stop("Advisor", "working", prompt_id="question", background_tasks=jobs)
        self.stop("Advisor", "public update", prompt_id="watch", background_tasks=jobs)
        self.stop("Advisor", "P: private answer", prompt_id="done")
        self.assertEqual(chat.read_text(), "#1 Advisor: public update\n")

    def test_personal_exchange_does_not_share_or_use_references(self):
        chat = self.enroll("alpha", "Observer", "Builder")
        self.stop("Observer", "BODY: earlier update")

        self.prompt("Builder", "P: BODY: personal question")
        self.stop("Builder", "BODY: personal answer")
        self.prompt("Builder", "BODY: back to work", "#1 Observer")
        self.stop("Builder", "P: BODY: agent chose a personal reply")

        jobs = [{"id": "check", "type": "subagent", "status": "running"}]
        self.hook("Observer", "UserPromptSubmit", prompt_id="personal", prompt="P: BODY: private check")
        self.stop("Observer", "BODY: private progress", prompt_id="personal", background_tasks=jobs)
        self.stop("Observer", "BODY: private result", prompt_id="callback", background_tasks=[])
        self.prompt("Observer", "BODY: back to work", "#2 Marcos \u2192 Builder")
        self.stop("Observer", "P: BODY: agent chose a personal reply")
        self.stop("Observer", "BODY: shared again")
        self.assertEqual([line for line in chat.read_text().splitlines() if line], [
            "#1 Observer: BODY: earlier update",
            "#2 Marcos \u2192 Builder: BODY: back to work",
            "#3 Marcos \u2192 Observer: BODY: back to work",
            "#4 Observer: BODY: shared again",
        ])

    def test_reenrolling_keeps_pending_references_after_hand_edit(self):
        chat = self.enroll("alpha", "Observer", "Builder")
        chat.write_bytes(b"".join(f"#{n} Builder: BODY: edited ".encode() + b"\xff\n"
                                  for n in range(1, 10)))
        self.run_chat("enroll", str(chat.parent), "Observer", "Builder")
        refs = ", ".join(f"#{n} Builder" for n in range(4, 10))
        self.prompt("Observer", "BODY: catch up", refs)
        self.prompt("Observer", "BODY: no repeat")

        self.run_chat("enroll", str(chat.parent), "Reviewer")
        self.prompt("Reviewer", "BODY: just joined",
                    "#6 Builder, #7 Builder, #8 Builder, #9 Builder, "
                    "#10 Marcos \u2192 Observer, #11 Marcos \u2192 Observer")

    def test_codex_helper_neither_writes_nor_uses_parent_references(self):
        chat = self.enroll("alpha", "Observer", "Builder")
        self.stop("Observer", "BODY: update")
        self.assertEqual(self.hook("Builder", "UserPromptSubmit", agent_id=str(uuid4()),
                                   prompt="BODY: helper assignment"), "")
        self.prompt("Builder", "BODY: real prompt", "#1 Observer")
        self.assertEqual(chat.read_text(),
                         "#1 Observer: BODY: update\n\n#2 Marcos \u2192 Builder: BODY: real prompt\n")

    def test_claude_holds_progress_but_keeps_direct_and_final_replies(self):
        chat = self.enroll("alpha", "Observer")
        jobs = [{"id": "reviewer", "type": "subagent", "status": "running"}]
        self.hook("Observer", "UserPromptSubmit", prompt_id="review", prompt="Review it.")
        self.stop("Observer", "Started the review.", prompt_id="review", background_tasks=jobs)
        self.hook("Observer", "UserPromptSubmit", prompt_id="follow-up", prompt="What did I send?")
        self.stop("Observer", "The new build.", prompt_id="follow-up", background_tasks=jobs)
        self.hook("Observer", "UserPromptSubmit", prompt_id="heartbeat", prompt=HEARTBEAT)
        self.stop("Observer", "Still waiting.", prompt_id="heartbeat", background_tasks=jobs)
        self.stop("Observer", "Review finished.", prompt_id="result", background_tasks=[])
        self.assertEqual([line for line in chat.read_text().splitlines() if line], [
            "#1 Marcos \u2192 Observer: Review it.",
            "#2 Marcos \u2192 Observer: What did I send?",
            "#3 Observer: The new build.",
            "#4 Observer: Review finished.",
        ])

    def test_claude_ignores_older_shell_but_still_waits_for_review_shell(self):
        chat = self.enroll("alpha", "Observer")
        server = [{"id": "server", "type": "shell", "status": "running"}]
        review = server + [{"id": "reviewer", "type": "shell", "status": "running"}]
        self.hook("Observer", "UserPromptSubmit", prompt_id="server", prompt="Start the server.")
        self.stop("Observer", "Server started.", prompt_id="server", background_tasks=server)
        self.hook("Observer", "UserPromptSubmit", prompt_id="review", prompt="Review it.")
        self.stop("Observer", "Started the review.", prompt_id="review", background_tasks=review)
        self.hook("Observer", "UserPromptSubmit", prompt_id="status", prompt="Status?")
        self.stop("Observer", "One reviewer is still working.", prompt_id="status", background_tasks=review)
        self.stop("Observer", "Still waiting.", prompt_id="heartbeat", background_tasks=review)
        self.stop("Observer", "Review finished.", prompt_id="result", background_tasks=server)
        self.assertEqual([line for line in chat.read_text().splitlines() if line], [
            "#1 Marcos \u2192 Observer: Start the server.",
            "#2 Marcos \u2192 Observer: Review it.",
            "#3 Marcos \u2192 Observer: Status?",
            "#4 Observer: One reviewer is still working.",
            "#5 Observer: Review finished.",
        ])


if __name__ == "__main__":
    unittest.main()
