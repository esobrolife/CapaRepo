"""Run the public repository checks against disposable synthetic repositories."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/validate_repo.py"
# Assembled at runtime so that this file does not contain a local path itself.
LOCAL_PATH = "/".join(["", "Users", "alice", "work"])
NOTE = "---\ntitle: Example\n{}\n---\nBody\n"


class ValidateRepoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "repo"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.write("scripts/validate_repo.py", SCRIPT.read_bytes())
        self.write(".gitignore", "__pycache__/\n")
        self.write("skills/eso-demo/SKILL.md", "---\nname: eso-demo\ndescription: Example\n---\n")
        self.write("bundles.json", json.dumps({"bundles": {"default": {"skills": ["eso-demo"]}}}))
        self.git("init", "-q")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True, capture_output=True)

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())

    def check(self, code, **env):
        self.git("add", "-A")
        result = subprocess.run([sys.executable, "-B", "scripts/validate_repo.py"], cwd=self.root,
                                env={**self.env, **env}, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_local_path_is_found_in_any_text_file(self):
        for name in ("a.md", "a.swift", "a.ts", "a.svg", "a.csv", "NOTICE"):
            with self.subTest(name=name):
                self.write(name, "first\n" + LOCAL_PATH)
                out = self.check(1)
                self.assertIn(f"{name} 第 2 行", out)
                self.assertNotIn("alice", out)
                (self.root / name).unlink()
        self.write("legacy.md", "中文".encode("big5") + LOCAL_PATH.encode())
        self.check(1)

    def test_skill_set_needs_a_readme_and_named_skills(self):
        skill = "---\nname: {0}\ndescription: Example\nmetadata:\n  origin: custom\n---\n"
        self.write("skills/demo-set/demo-one/SKILL.md", skill.format("demo-one"))
        self.write("bundles.json", json.dumps({"bundles": {"default": {"skills": ["eso-demo", "demo-one"]}}}))
        self.assertIn("README.md", self.check(1))
        self.write("skills/demo-set/README.md", "# Demo")
        self.check(0)
        self.write("skills/demo-set/demo-two/SKILL.md", skill.format("another-name"))
        self.assertIn("demo-two", self.check(1))
        shutil.rmtree(self.root / "skills/demo-set/demo-two")
        self.write("skills/loose/notes.txt", "no skill here")
        self.assertIn("skills/loose", self.check(1))

    def test_placeholders_and_binary_files_are_allowed(self):
        self.write("a.swift", "/Users/<name>/work /Users/username/work ~/work")
        self.write("image.png", b"\x89PNG\0" + LOCAL_PATH.encode())
        self.check(0)

    def test_knowledge_data_stays_in_knowrepo(self):
        self.write("docs/note.md", NOTE.format("visibility: private"))
        self.write("templates/knowrepo/index.html", "<body>reader")
        self.check(0)
        for name in ("knowledge/10-areas/topic/note.md", "knowledge/index.html",
                     "templates/knowrepo/30-resources/topic/note.md", "templates/knowrepo/manifest.js",
                     "templates/knowrepo/00-inbox/board/notes.json", "private-config/published-site.zip"):
            with self.subTest(name=name):
                self.write(name, NOTE.format("visibility: public"))
                self.assertIn(name, self.check(1))

    def test_credential_files_are_blocked_but_examples_are_allowed(self):
        self.write(".env.example", "KEY=")
        self.write("docs/environment.md", "text")
        self.check(0)
        for name in (".env", "app/.env.production", "certs/AuthKey.p8", "id_ed25519"):
            with self.subTest(name=name):
                self.write(name, "do not print this")
                out = self.check(1)
                self.assertIn(name, out)
                self.assertNotIn("do not print", out)
                (self.root / name).unlink()

    def test_missing_input_or_tool_is_incomplete(self):
        empty = self.root.parent / "empty"
        empty.mkdir()
        self.assertIn("未完成", self.check(2, PATH=str(empty)))
        shutil.rmtree(self.root / "skills")
        self.write("bundles.json", json.dumps({"bundles": {"default": {"skills": []}}}))
        self.assertIn("skills", self.check(2))


if __name__ == "__main__":
    unittest.main()
