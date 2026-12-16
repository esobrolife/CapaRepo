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
