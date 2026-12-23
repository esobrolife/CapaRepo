"""Exercise local rule pointers in a disposable home. Never touch actual AI profiles."""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ai_rules
import read_rules


class EntryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        for p in (patch.object(Path, "home", return_value=self.home),
                  patch.dict(os.environ, {"CODEX_HOME": "", "CLAUDE_CONFIG_DIR": ""})):
            p.start()
            self.addCleanup(p.stop)

    def test_four_clients_have_three_independent_targets(self):
        self.assertEqual([r["state"] for r in ai_rules.status()], ["off"] * 3)
        self.assertFalse(list(self.home.iterdir()))
        for key, relative in (("codex", ".codex/AGENTS.md"), ("claude", ".claude/CLAUDE.md"),
                              ("gemini", ".gemini/GEMINI.md")):
            dest = self.home / relative
            dest.parent.mkdir()
            original = "原有指令\r\n保留".encode()
            dest.write_bytes(original)
            ai_rules.update(key, "enable")
            ai_rules.update(key, "enable")
            self.assertEqual(dest.read_bytes().count(ai_rules.START.encode()), 1)
            self.assertTrue(dest.read_bytes().startswith(original))
            with dest.open("ab") as out:
                out.write(b"\nnew content")
            ai_rules.update(key, "disable")
            ai_rules.update(key, "disable")
            self.assertEqual(dest.read_bytes(), original + b"\nnew content")

    def test_profiles_are_discovered_without_writes_and_toggle_independently(self):
        for name in (".codex-work", ".codex-personal", ".claude_alt", ".gemini.demo", ".codexbar"):
            (self.home / name).mkdir()
        (self.home / ".claude.json").touch()
        with patch.dict(os.environ, {"CODEX_HOME": str(self.home / ".codex-work")}):
            rows = ai_rules.status()
            paths = {Path(row["path"]).relative_to(self.home).as_posix(): row["id"] for row in rows}
            self.assertEqual(len(rows), 7)
            self.assertEqual(set(paths), {
                ".codex/AGENTS.md", ".codex-work/AGENTS.md", ".codex-personal/AGENTS.md",
                ".claude/CLAUDE.md", ".claude_alt/CLAUDE.md", ".gemini/GEMINI.md", ".gemini.demo/GEMINI.md",
            })
            self.assertFalse(list(self.home.rglob("*.md")))
            self.assertEqual(ai_rules.target("codex"), self.home / ".codex-work/AGENTS.md")
            for name, key in paths.items():
                ai_rules.update(key, "enable")
                self.assertIn(ai_rules.START, (self.home / name).read_text(encoding="utf-8"))
            ai_rules.update(paths[".codex-personal/AGENTS.md"], "disable")
            self.assertEqual([row["id"] for row in ai_rules.status() if row["state"] != "on"],
                             [paths[".codex-personal/AGENTS.md"]])

    def test_profiles_reject_override_removed_folder_and_unknown_targets(self):
        folder = self.home / ".codex-work"
        folder.mkdir()
        key = next(row["id"] for row in ai_rules.status() if row["path"] == str(folder / "AGENTS.md"))
        override = folder / "AGENTS.override.md"
        override.write_bytes(b"existing")
        self.assertEqual(next(row["state"] for row in ai_rules.status() if row["id"] == key), "blocked")
        override.unlink()
        folder.rmdir()
        for value in (key, "codex:../other", "codex:.codexbar", str(self.home), None):
            with self.assertRaises(ValueError):
                ai_rules.update(value, "enable")
        self.assertFalse(folder.exists())

    def test_linked_folder_does_not_expose_another_directory(self):
        dest = self.home / "other"
        dest.mkdir()
        try:
            (self.home / ".claude-test").symlink_to(dest, target_is_directory=True)
        except OSError:
            self.skipTest("Directory links unavailable")
        self.assertEqual(len(ai_rules.status()), 3)
        self.assertFalse(list(dest.iterdir()))

    def test_moved_repository_and_edited_marker(self):
        dest = ai_rules.target("claude")
        dest.parent.mkdir()
        dest.write_bytes(("\n\n" + ai_rules.pointer("old location")).encode())
        self.assertEqual(ai_rules.inspect("claude")[-1], "moved")
        ai_rules.update("claude", "enable")
        self.assertEqual(ai_rules.inspect("claude")[-1], "on")
        changed = dest.read_bytes().replace(b"base.md", b"other.md")
        dest.write_bytes(changed)
        for action in ("enable", "disable"):
            with self.assertRaises(ValueError):
                ai_rules.update("claude", action)
            self.assertEqual(dest.read_bytes(), changed)

    def test_alternate_home_and_override(self):
        with patch.dict(os.environ, {"CODEX_HOME": str(self.home / "custom home")}):
            dest = ai_rules.target("codex")
            self.assertEqual(dest, self.home / "custom home/AGENTS.md")
            dest.parent.mkdir()
            dest.with_name("AGENTS.override.md").write_bytes(b"existing")
            with self.assertRaises(ValueError):
                ai_rules.update("codex", "enable")
            self.assertFalse(dest.exists())
        with self.assertRaises(ValueError):
            ai_rules.update("unrecognized", "enable")

    def test_rule_lookup_reports_private_default_without_public_fallback(self):
        repo = self.home / "public"
        private = self.home / "private"
        for name in ("AGENTS.md", "docs/rules/base.md", "docs/coding-standards.md",
                     "docs/glossary.md", "scripts/setup_links.py"):
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture", encoding="utf-8")
        private.mkdir()
        with patch.object(read_rules, "__file__", str(repo / "scripts/read_rules.py")):
            for location in (None, repo, repo / "docs", self.home / "missing", private):
                with self.subTest(location=location), contextlib.redirect_stdout(io.StringIO()) as buf:
                    if location:
                        (repo / ".local.env").write_text(f"PRIVATE_REPO_DIR={location}", encoding="utf-8")
                    read_rules.show(repo)
                    if location == private:
                        self.assertIn(str(private / "private-skills"), buf.getvalue())
                        self.assertIn(str(private / "private-config/bundles.json"), buf.getvalue())
                        self.assertFalse(list(private.iterdir()))
                    else:
                        self.assertIn("勿自動改存公庫", buf.getvalue())
                        self.assertNotIn(str(repo / "skills"), buf.getvalue())

    def test_topics_are_loaded_only_when_requested(self):
        repo = self.home / "topics"
        for f in ("AGENTS.md", "docs/rules/base.md", "docs/coding-standards.md",
                  "docs/glossary.md", "scripts/setup_links.py", "docs/rules/skills.md",
                  "docs/rules/mounts.md", "docs/development-checks.md"):
            path = repo / f
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("content " + f, encoding="utf-8")
        with patch.object(read_rules, "__file__", str(repo / "scripts/read_rules.py")):
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                read_rules.show(repo)
            self.assertNotIn("--- skills.md", buf.getvalue())
            self.assertNotIn("--- development-checks.md", buf.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                read_rules.show(repo, ["skills", "mounts", "checks"])
            self.assertEqual(buf.getvalue().count("--- mounts.md"), 1)
            self.assertIn("--- skills.md", buf.getvalue())
            self.assertIn("--- development-checks.md", buf.getvalue())
            with self.assertRaises(OSError):
                read_rules.show(repo, ["knowledge"])

    def test_rules_are_live_and_unrelated_config_is_ignored(self):
        project = self.home / "new"
        project.mkdir()
        (self.home / "docs/rules").mkdir(parents=True)
        for f in ("AGENTS.md", "docs/coding-standards.md", "docs/glossary.md",
                  "scripts/setup_links.py"):
            (self.home / f).parent.mkdir(exist_ok=True)
            (self.home / f).write_text("fixture", encoding="utf-8")
        (self.home / ".local.env").write_bytes(b"OTHER=not-for-display\n")
        with patch.object(read_rules, "__file__", str(self.home / "scripts/read_rules.py")):
            for content in ("first", "second"):
                (self.home / "docs/rules/base.md").write_text(content, encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()) as buf:
                    read_rules.show(project)
                self.assertIn(content, buf.getvalue())
                self.assertNotIn("not-for-display", buf.getvalue())
            (project / ".capa").mkdir()
            with self.assertRaises(OSError):
                read_rules.show(project)


if __name__ == "__main__":
    unittest.main()
