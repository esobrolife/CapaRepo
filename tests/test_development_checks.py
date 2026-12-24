"""Exercise setup diagnostics outside the target's working tree."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "scripts"


class SetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "project"
        self.root.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.call("git", "init", "-q")
        self.local = self.root / ".git/capa-checks"
        self.local.mkdir()
        self.data = self.root.parent / "examples"
        for variant, code in [("base", "n=0"), ("good", "n=1"), ("bad", "n=")]:
            path = self.data / variant
            path.mkdir(parents=True)
            (path / "x.py").write_text(code)
        self.write({"name": "parse", "command": ["{python}", "-I", "-m", "py_compile", "{file}"],
                    "paths": ["*.py"]})

    def call(self, *args, code=0):
        p = subprocess.run(args, cwd=self.root, env=self.env, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, code, p.stderr + p.stdout)
        return p.stdout

    def write(self, job):
        (self.local / "checks.json").write_text(json.dumps({"checks": [job]}))

    def audit(self, *args):
        return json.loads(self.call(sys.executable, "-I", "-B", TOOLS / "audit_checks.py", *args))

    def baseline(self, data):
        (self.local / "baseline.json").write_text(json.dumps(data))

    def requirements(self):
        return {r["id"]: r for r in self.audit(".")["requirements"]}

    def probe(self, code=0, expect="SyntaxError", unrelated="notes.md", extra=()):
        return self.call(sys.executable, "-I", "-B", TOOLS / "probe_check.py", "--local", self.local,
                         "--samples", self.data, "--job", "parse", "--expect", expect,
                         "--unrelated", unrelated, *extra, code=code)

    def test_audit_never_runs_project_commands(self):
        (self.root / "pyproject.toml").write_text("do not print this")
        self.call("git", "add", "pyproject.toml")
        self.write({"name": "trap", "paths": ["src/*.py"],
                    "command": ["{python}", "-c", "raise SystemExit('secret command')", "{file}"]})
        self.call(sys.executable, "-I", "-B", TOOLS / "check_implementation.py", "--install")
        result = self.audit(".", "--path", "x.py", "--path", "src/x.py")
        self.assertEqual(result["pre_commit_file"], "matches-current-runner")
        self.assertEqual(result["markers"], ["pyproject.toml"])
        self.assertEqual(result["paths"]["src/x.py"]["jobs"], ["trap"])
        self.assertEqual(result["paths"]["x.py"]["jobs"], [])
        self.assertEqual(result["jobs"][0]["matched_files"], 0)
        self.assertFalse(result["ran_checks"])
        self.assertNotIn("secret command", str(result))
        self.assertNotIn("do not print", str(result))

    def test_audit_missing_components_and_non_repo(self):
        self.write({"name": "broken", "inputs": ["file.py"], "command":
                    ["does-not-exist-123456", "{local}/no.py"]})
        item = self.audit(".")["jobs"][0]
        self.assertEqual(item["missing_inputs"], ["file.py"])
        self.assertEqual(item["missing_helpers"], ["{local}/no.py"])
        self.assertFalse(item["executable_found"])
        self.assertEqual(self.audit(str(self.data))["plan"], "no-git-root")

    def test_probe_leaves_index_and_hook_untouched(self):
        (self.root / "x.py").write_text("untouched")
        self.call("git", "add", "x.py")
        before = (self.root / ".git/index").read_bytes()
        report = json.loads(self.probe())
        self.assertTrue(report["matched"])
        self.assertEqual(report["samples"]["bad"]["code"], 1)
        self.assertEqual((self.root / ".git/index").read_bytes(), before)
        self.assertFalse((self.root / ".git/hooks/pre-commit").exists())

    def test_unexpected_failure_and_noop_do_not_qualify(self):
        self.probe(code=1, expect="impossible diagnostic")
        self.write({"name": "parse", "paths": ["*.py"], "command": ["{python}", "-c", "pass", "{file}"]})
        self.probe(code=1)

    def test_unmatched_changed_paths_or_missing_command(self):
        self.probe(code=2, unrelated="doc.py")
        (self.data / "bad/extra.py").write_text("x")
        self.probe(code=2)
        self.write({"name": "parse", "paths": ["*.py"], "command": ["missing-program-12345", "{file}"]})
        self.probe(code=2)

    def test_symlink_rejected(self):
        (self.data / "bad/link").symlink_to(self.root)
        self.probe(code=2)

    def test_group_checks_require_execution_evidence(self):
        self.write({"name": "parse", "inputs": ["x.py"], "cases": [["unit", "save"]],
                    "command": ["{python}", "-c", "pass", "{report}"]})
        self.probe(code=2)

    def test_every_requirement_starts_as_a_gap(self):
        rows = self.requirements()
        self.assertEqual({r["state"] for r in rows.values()}, {"gap"})
        guide = (TOOLS.parent / "docs/development-checks.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^\| `([a-z]+)` \|", guide, flags=re.M), list(rows))
        outside = json.loads(self.call(sys.executable, "-I", "-B", TOOLS / "audit_checks.py", str(self.data)))
        self.assertEqual({r["state"] for r in outside["requirements"]}, {"gap"})

    def test_listed_job_needs_current_proof(self):
        self.baseline({"types": {"jobs": ["parse"]}})
        self.assertEqual(self.requirements()["types"]["state"], "gap")
        self.probe()
        self.assertEqual(self.requirements()["types"]["state"], "gap")
        self.probe(extra=["--record"])
        row = self.requirements()["types"]
        self.assertEqual((row["state"], row["by"]), ("met", "probe"))
        self.assertIn("seconds", row)
        helper = self.local / "helper.py"
        helper.write_text("changed")
        self.assertEqual(self.requirements()["types"]["state"], "gap")
        helper.unlink()
        self.assertEqual(self.requirements()["types"]["state"], "met")
        self.write({"name": "parse", "command": ["{python}", "-c", "pass", "{file}"], "paths": ["*.py"]})
        self.assertIn("重跑", self.requirements()["types"]["reason"])
        self.baseline({"types": {"jobs": ["removed"]}})
        self.assertIn("removed", self.requirements()["types"]["reason"])

    def test_notes_do_not_invalidate_a_proof(self):
        self.baseline({"types": {"jobs": ["parse"]}})
        self.probe(extra=["--record"])
        (self.local / "notes.md").write_text("how to rerun")
        self.assertEqual(self.requirements()["types"]["state"], "met")
        (self.local / "helper.py").write_text("changed")
        self.assertEqual(self.requirements()["types"]["state"], "gap")

    def test_unverified_sample_is_not_evidence(self):
        self.probe(extra=["--record"])
        before = (self.local / "proofs.json").read_bytes()
        script = "import sys; sys.exit(77 if open(sys.argv[1]).read() == sys.argv[2] else 0)"
        for text in ("n=1", "n="):
            with self.subTest(text=text):
                self.write({"name": "parse", "paths": ["*.py"], "command": ["{python}", "-c", script, "{file}", text]})
                self.probe(code=2, extra=["--record"])
                self.assertEqual((self.local / "proofs.json").read_bytes(), before)

    def test_damaged_proof_is_incomplete(self):
        self.baseline({"types": {"jobs": ["parse"]}})
        for data in ("[]", "{", '{"parse": {"date": "2026-01-01"}}', '{"parse": "met"}'):
            with self.subTest(data=data):
                (self.local / "proofs.json").write_text(data)
                self.call(sys.executable, "-I", "-B", TOOLS / "audit_checks.py", ".", code=2)

    def test_noop_check_cannot_be_recorded(self):
        self.probe(extra=["--record"])
        self.write({"name": "parse", "command": ["{python}", "-c", "pass", "{file}"], "paths": ["*.py"]})
        self.baseline({"types": {"jobs": ["parse"]}})
        self.probe(code=1, extra=["--record"])
        self.assertEqual(self.requirements()["types"]["state"], "gap")
        self.assertNotIn("parse", json.loads((self.local / "proofs.json").read_text()))

    def test_secret_patterns_are_tried_against_real_names(self):
        plan = {"checks": [{"name": "parse", "command": ["true", "{file}"], "paths": ["*.py"]}]}
        self.baseline({"secrets": {"block": ["shots/after.png"], "allow": ["Assets/icon.png"]}})
        self.assertEqual(self.requirements()["secrets"]["state"], "gap")
        for forbid, state, word in ((["other/*"], "gap", "shots/after.png"),
                                    (["*.png"], "gap", "Assets/icon.png"),
                                    (["shots/*"], "met", "")):
            with self.subTest(forbid=forbid):
                (self.local / "checks.json").write_text(json.dumps(dict(plan, forbid=forbid)))
                row = self.requirements()["secrets"]
                self.assertEqual(row["state"], state, row)
                self.assertIn(word, row.get("reason", ""))

    def test_skip_and_manual_evidence_are_labelled(self):
        self.baseline({"imports": {"skip": "單一模組，沒有邊界"},
                       "cases": {"manual": "CI unit 工作，改壞折扣計算會失敗"}})
        rows = self.requirements()
        self.assertEqual(rows["imports"]["state"], "skip")
        self.assertEqual((rows["cases"]["state"], rows["cases"]["by"]), ("met", "manual"))

    def test_invalid_baseline_is_incomplete(self):
        for data in ({"unknown": {"skip": "x"}}, {"types": {"skip": " "}}, {"types": {}}, {"types": "met"},
                     {"types": {"skip": "x", "manual": "y"}}, {"types": {"jobs": []}},
                     {"secrets": {"allow": ["x"]}}, {"types": {"block": ["x"]}}, []):
            with self.subTest(data=data):
                self.baseline(data)
                self.call(sys.executable, "-I", "-B", TOOLS / "audit_checks.py", ".", code=2)
