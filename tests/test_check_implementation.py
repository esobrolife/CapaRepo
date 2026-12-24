"""Local-only integration tests with real commits in disposable repositories."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

TOOL = Path(__file__).resolve().parents[1] / "scripts/check_implementation.py"
PER_FILE = {"name": "parse", "paths": ["*.py"],
            "command": ["{python}", "-I", "-B", "-m", "py_compile", "{file}"]}
SUITE = {"name": "tests", "inputs": ["lib.py", "test.py"], "paths": ["data/*"],
         "command": ["{python}", "-I", "-B", "{local}/suite.py", "{report}"],
         "cases": [["Unit", "submit"]]}
RUNNER = """
from pathlib import Path
import sys
assert Path("test.py").is_file()
assert not Path("other").exists()
contents = Path("lib.py").read_text()
if contents:
    Path(sys.argv[1]).write_text(contents)
"""
PASS = '<testcase classname="Unit" name="submit"/>'
REPORT = '<testsuite>{}</testsuite>'


class StagedChecks(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "two words"
        self.root.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q")
        self.git("config", "user.name", "Tests")
        self.git("config", "user.email", "test@example.invalid")
        self.local = self.root / ".git/capa-checks"
        self.local.mkdir()
        self.hook = self.root / ".git/hooks/pre-commit"
        self.plan(PER_FILE)

    def command(self, *args, code=0):
        p = subprocess.run(args, cwd=self.root, env=self.env, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(code, p.returncode, p.stdout)
        return p.stdout

    def git(self, *args, code=0):
        return self.command("git", *args, code=code)

    def tool(self, *args, code=0):
        return self.command(sys.executable, "-I", "-B", TOOL, *args, code=code)

    def plan(self, *jobs):
        (self.local / "checks.json").write_text(json.dumps(
            {"forbid": [".env"], "checks": jobs}))

    def stage(self, name, text):
        p = self.root / name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_text(text)
        self.git("add", "--", name)
        return p

    def test_actual_commit_uses_index_in_both_directions(self):
        self.tool("--install")
        name = "-two words.py"
        p = self.stage(name, "x =")
        p.write_text("x = 1")
        self.assertIn("SyntaxError", self.git("commit", "-qm", "bad", code=1))
        self.git("add", "--", name)
        p.write_text("x =")
        self.git("commit", "-qm", "valid")
        self.assertEqual(self.git("show", "HEAD:" + name), "x = 1")
        self.assertEqual(p.read_text(), "x =")

    def test_commit_only_uses_git_temporary_index(self):
        self.tool("--install")
        self.stage("one.py", "x=1")
        self.stage("two.py", "y=2")
        self.git("commit", "-qm", "initial")
        self.stage("two.py", "y=")
        (self.root / "one.py").write_text("x=3")
        self.git("commit", "-qm", "one", "--only", "one.py")
        self.assertEqual(self.git("show", ":two.py"), "y=")
        self.tool(code=1)

    def test_linked_worktree_uses_its_own_index_and_shared_hook(self):
        self.stage("one.py", "x=1")
        self.git("commit", "-qm", "base")
        self.tool("--install")
        other = self.root.parent / "linked"
        self.git("worktree", "add", "-q", "--detach", str(other), "HEAD")
        self.stage("one.py", "x=")
        (other / "one.py").write_text("x=2")
        self.git("-C", str(other), "commit", "-qam", "valid")
        self.assertEqual(self.git("show", ":one.py"), "x=")
        (other / "one.py").write_text("y=")
        self.assertIn("SyntaxError", self.git("-C", str(other), "commit", "-qam", "bad", code=1))

    def test_first_commit_on_an_orphan_branch(self):
        self.stage("old.py", "x=1")
        self.git("commit", "-qm", "base")
        self.git("switch", "--orphan", "fresh")
        self.stage("new.py", "x=")
        self.tool(code=1)

    def test_rename_baseline_and_delete(self):
        self.stage("old.py", "x=1")
        self.git("commit", "-qm", "base")
        self.git("mv", "old.py", "new.py")
        script = ("import sys,pathlib; n,o,p=sys.argv[1:]; "
                  "assert p=='old.py' and pathlib.Path(o).read_bytes()==pathlib.Path(n).read_bytes()")
        self.plan(dict(PER_FILE, command=["{python}", "-c", script, "{file}", "{old}", "{previous}"]))
        self.tool()
        self.git("commit", "-qm", "rename")
        self.git("rm", "-q", "new.py")
        self.assertIn("未命中", self.tool())

    def test_deny_path_without_echoing_contents_and_allow_removal(self):
        self.stage(".env", "dummy secret")
        self.assertNotIn("dummy secret", self.tool(code=1))
        self.git("commit", "-qm", "legacy")
        self.git("rm", "-q", ".env")
        self.tool()

    def test_shared_credentials_ignored_additions_and_exceptions(self):
        def stage(name, code, text="x\n"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
            self.git("add", "-f", name)
            out = self.tool(code=code)
            self.git("rm", "-q", "--cached", name)
            return out
        (self.root / ".gitignore").write_text("out/\n.env.*\n!keep/out/\n")
        (self.root / "sub").mkdir()
        (self.root / "sub/.gitignore").write_text("*.bin\n!ok.bin\n")
        self.git("add", ".")
        self.git("commit", "-qm", "rules")
        for name in ("a/.env.staging", "app/key.properties", "my-service-account-1.json"):
            self.assertIn("禁止提交", stage(name, 1))
        for name in ("out/a.txt", "sub/deep/x.bin"):
            self.assertIn(".gitignore 已排除", stage(name, 1))
        for name in (".env.example", "keep/out/a.txt", "sub/ok.bin", "x.bin", "debug.keystore"):
            stage(name, 0)
        plan = json.loads((self.local / "checks.json").read_text())
        (self.local / "checks.json").write_text(json.dumps(dict(plan, allow=["out/a.txt", "*/ca.pem"])))
        for name, code in (("out/a.txt", 0), ("out/b.txt", 1), ("certs/ca.pem", 0), ("certs/key.pem", 1)):
            stage(name, code)
        # Files that were already tracked stay editable.
        self.git("add", "-f", "out/a.txt")
        self.git("commit", "-qm", "forced")
        (self.local / "checks.json").write_text(json.dumps(plan))
        (self.root / "out/a.txt").write_text("changed\n")
        self.git("add", "-u")
        self.tool()

    def test_credentials_are_recognised_by_content(self):
        body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQ"
        key = f"-----BEGIN PRIVATE KEY-----\n{body}\n-----END PRIVATE KEY-----\n"
        token = json.dumps({"refresh_token": "1//0gAbCdEfGhIjKlMnOp"})
        cases = {"notes/deploy.txt": (key, 1), "conf/play.json": (json.dumps({"private_key": key}), 1), "conf/drive.json": (token, 1),
                 "conf/empty.json": ('{"refresh_token": ""}', 0), "conf/hint.json": ('{"client_secret": "your-client-secret-here"}', 0),
                 "conf/env.json": ('{"client_secret": "${CLIENT_SECRET_VALUE}"}', 0),
                 "conf/short.json": (json.dumps({"key": "-----BEGIN PRIVATE KEY-----\nU1lOVEhFVElD\n-----END PRIVATE KEY-----"}), 1),
                 "conf/slot.json": (json.dumps({"key": "-----BEGIN PRIVATE KEY-----\nYOUR_KEY_HERE\n-----END PRIVATE KEY-----"}), 0),
                 "docs/key.md": ("The file starts with -----BEGIN PRIVATE KEY----- and is never committed.\n", 0)}
        for name, (text, code) in cases.items():
            with self.subTest(name=name):
                (self.root / name).parent.mkdir(parents=True, exist_ok=True)
                (self.root / name).write_text(text)
                self.git("add", name)
                out = self.tool(code=code)
                self.assertNotIn(body, out)
                self.git("rm", "-q", "--cached", name)
        # An existing value may move or sit beside other edits. A new one in the same file may not.
        path = self.root / "conf/drive.json"
        self.git("add", "conf/drive.json")
        self.git("commit", "-qm", "already there")
        path.write_text(token + "\n\n")
        self.git("add", "-u")
        self.tool()
        self.git("mv", "conf/drive.json", "conf/moved.json")
        self.tool()
        (self.root / "conf/moved.json").write_text(token + json.dumps({"client_secret": "GOCSPX-abcdefghijklmnop"}))
        self.git("add", "-u")
        self.assertIn("內容含私鑰或權杖", self.tool(code=1))

    def test_check_can_read_the_rest_of_the_same_commit(self):
        script = ("import subprocess, sys\nread = lambda rev: subprocess.run(['git', '--git-dir', sys.argv[1], 'show',"
                  " rev + ':list.txt'], capture_output=True, text=True).stdout\n"
                  "sys.exit(0 if (read(sys.argv[2]), read(sys.argv[3])) == ('old', 'new') else 1)\n")
        (self.local / "peer.py").write_text(script)
        self.plan({"name": "peer", "paths": ["*.py"],
                   "command": ["{python}", "-I", "-B", "{local}/peer.py", "{git_dir}", "{base}", "{tree}", "{file}"]})
        (self.root / "list.txt").write_text("old")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        (self.root / "list.txt").write_text("new")
        (self.root / "a.py").write_text("n = 1\n")
        self.git("add", ".")
        (self.root / "list.txt").write_text("unstaged")
        self.tool()
        self.git("worktree", "add", "-q", self.root / "linked", "HEAD")
        linked = self.root / "linked"
        (linked / "list.txt").write_text("new")
        (linked / "a.py").write_text("n = 2\n")
        self.git("-C", linked, "add", ".")
        self.command(sys.executable, "-c", "import os,subprocess,sys;os.chdir(sys.argv[1]);"
                     "sys.exit(subprocess.run([sys.executable,'-I','-B',sys.argv[2]]).returncode)", linked, TOOL)

    def test_missing_tool_only_blocks_matching_files(self):
        self.plan(dict(PER_FILE, command=["nonexistent-command-for-test", "{file}"]))
        self.stage("docs.md", "x")
        self.assertIn("未命中", self.tool())
        self.stage("x.py", "")
        self.tool(code=2)

    def test_unverified_never_reads_as_a_pass(self):
        by_content = {"name": "compile", "paths": ["*.txt"], "command": [
            "{python}", "-I", "-c", "import sys; sys.exit(int(open(sys.argv[1]).read()))", "{file}"]}
        self.plan(PER_FILE, by_content)
        self.tool("--install")
        self.stage("a.txt", "77")
        out = self.git("commit", "-qm", "nothing was judged")
        self.assertIn("[local] 1 項未驗證：compile 'a.txt'\n", out)
        self.assertNotIn("通過", out)
        self.stage("b.txt", "77")
        self.stage("c.txt", "0")
        self.stage("d.txt", "77")
        self.stage("x.py", "x=1")
        self.assertIn("[local] 2 項通過，2 項未驗證：compile 'b.txt'、compile 'd.txt'\n", self.tool())
        # An unverified file does not hide a later violation or a crash.
        for text, code in (("1", 1), ("3", 2), ("crash", 1)):
            with self.subTest(text=text):
                self.stage("c.txt", text)
                self.assertNotIn("項未驗證", self.tool(code=code))

    def test_unverified_group_is_listed_once(self):
        self.plan(dict(SUITE, command=["{python}", "-c", "raise SystemExit(77)", "{report}"]))
        self.stage("lib.py", "x")
        self.stage("test.py", "x")
        out = self.tool()
        self.assertIn("[local] 1 項未驗證：tests\n", out)
        self.assertNotIn("通過", out)

    def test_hook_ownership_and_rollback(self):
        push = self.hook.with_name("pre-push")
        push.write_text("preserve")
        self.tool("--install")
        self.tool("--install")
        self.tool("--uninstall")
        self.assertFalse(self.hook.exists())
        self.assertEqual(push.read_text(), "preserve")
        self.hook.write_text("foreign")
        self.tool("--install", code=2)
        self.tool("--uninstall", code=2)
        self.assertEqual(self.hook.read_text(), "foreign")
        self.git("config", "core.hooksPath", "elsewhere")
        self.tool("--install", code=2)
        self.assertFalse((self.root / "elsewhere").exists())

    def test_report_missing_skipped_duplicate_failed_and_fresh(self):
        self.plan(SUITE)
        (self.local / "suite.py").write_text(RUNNER)
        self.stage("other", "other")
        self.stage("test.py", "x")
        for data, code in [(REPORT.format(PASS), 0), ("", 2), ("bad xml", 2),
                           (REPORT.format(""), 2), (REPORT.format(PASS * 2), 2),
                           (REPORT.format(PASS.replace("Unit", "Other")), 2),
                           (REPORT.format(PASS[:-2] + "><skipped/></testcase>"), 2),
                           (REPORT.format(PASS[:-2] + "><failure/></testcase>"), 1)]:
            with self.subTest(data=data):
                self.stage("lib.py", data).write_text(REPORT.format(PASS))
                self.tool(code=code)

    def test_group_runs_once_and_missing_inputs_block(self):
        self.plan(SUITE)
        (self.local / "suite.py").write_text(RUNNER)
        self.stage("lib.py", REPORT.format(PASS))
        self.tool(code=2)
        self.stage("test.py", "")
        self.assertEqual(self.tool().count("Verified 1"), 1)
        self.git("commit", "-qm", "base")
        self.stage("data/item", "trigger")
        self.assertIn("Verified 1", self.tool())
        self.git("rm", "-q", "test.py")
        self.tool(code=2)

    def test_staged_symlink_cannot_read_working_file(self):
        (self.root / "link.py").symlink_to("other")
        (self.root / "other").write_text("private")
        self.git("add", "link.py")
        self.assertNotIn("private", self.tool(code=2))

    def test_invalid_plan_does_not_turn_into_pass(self):
        for jobs in [(), (PER_FILE, PER_FILE), (dict(SUITE, cases=[]),),
                     (dict(SUITE, command=["true"]),), (dict(PER_FILE, typo=True),)]:
            self.plan(*jobs)
            self.tool(code=2)

    def test_change_to_index_during_check_requires_retry(self):
        other = self.root / "other"
        other.write_text("late")
        self.stage("x.py", "x=1")
        script = "import sys,subprocess;subprocess.run(['git','-C',sys.argv[1],'add','other'],check=True)"
        self.plan(dict(PER_FILE, command=["{python}", "-I", "-c", script, str(self.root), "{file}"]))
        self.assertIn("暫存內容變更", self.tool(code=2))


if __name__ == "__main__":
    unittest.main()
