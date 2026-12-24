"""Exercise the delivery CLI against disposable Git revisions and a test double."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

CHECK = Path(__file__).resolve().parents[1] / "scripts/check_feature.py"

MAP = """# Features

## submit

- 目標 保存一次
- 前置 有權限的使用者和一筆草稿
- 操作 選提交，逾時後重試
- 路徑 `app.py` 的 submit 負責寫入
- 成功 接收端只看到一筆
- 失敗 拒絕時保留草稿
- 驗證 在 `test_app.py` 執行 SubmitTests
"""

# Deterministic stand-in for a runner which can name its JUnit suite.
RUNNER = """
from pathlib import Path
import sys
out, suite, mode = sys.argv[1:]
if mode == 'must-not-run':
    raise SystemExit(42)
if mode == 'nothing':
    raise SystemExit(0)
if mode == 'old':
    suite = 'yesterday'
klass = 'OtherTests' if mode == 'other' else 'SubmitTests'
body = '<testcase classname="SubmitTests" name="save"/>'
retry = f'<testcase classname="{klass}" name="retry"/>'
if mode in ('skipped', 'failure'):
    retry = retry.replace('/>', f'><{mode}/></testcase>')
if mode != 'missing':
    body += retry
if mode == 'duplicate':
    body += retry
if mode == 'mutate':
    Path('app.py').write_text('changed during tests')
Path(out).write_text(f'<testsuite name="{suite}">{body}</testsuite>')
if mode == 'nonzero':
    raise SystemExit(1)
"""


class FeatureCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "repo"
        self.root.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "core.hooksPath", str(self.tmp / "empty-hooks"))
        self.git("config", "commit.gpgSign", "false")
        self.plan = {
            "target": "unit",
            "features": {"submit": {
                "map": "map.md", "paths": ["app.py", "test_app.py"],
                "cases": [["SubmitTests", "save"], ["SubmitTests", "retry"]]}},
            "exempt": {"style.txt": "Formatting sample with no product behavior"},
        }
        (self.root / "docs").mkdir()
        self.config = self.root / "docs/feature-checks.json"
        self.config.write_text(json.dumps(self.plan))
        self.base = self.commit({"app.py": "v1", "test_app.py": "tests", "map.md": MAP})

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env, text=True).strip()

    def commit(self, changes):
        for name, data in changes.items():
            p = self.root / name
            if data is None:
                p.unlink()
            else:
                p.write_text(data, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def verify(self, mode="pass", status="passed", extra=(), head="HEAD", base=None, into=None):
        result = subprocess.run(
            [sys.executable, "-B", CHECK, "--base", base or self.base, "--head", head,
             "--into", into or self.base, "--target", "unit", *extra, "--", sys.executable, "-B", "-c", RUNNER,
             "{report}", "{suite}", mode],
            cwd=self.root, env=self.env, text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, {"passed": 0, "not_applicable": 0,
                                            "failed": 1, "incomplete": 2}[status],
                         (result.stdout, result.stderr))
        details = json.loads(result.stdout)
        self.assertEqual(details["status"], status, details)
        return details

    def test_existing_map_can_stay_unchanged(self):
        head = self.commit({"app.py": "v2"})
        out = self.verify()
        self.assertEqual(out["head"], head)
        self.assertEqual(out["features"], ["submit"])

    def test_wrong_stale_missing_or_failed_evidence(self):
        self.commit({"app.py": "v2"})
        for mode in ("old", "other", "missing", "skipped", "duplicate", "nothing", "failure", "nonzero"):
            with self.subTest(mode=mode):
                out = self.verify(mode, "failed" if mode in ("failure", "nonzero") else "incomplete")
                if mode in ("other", "missing"):
                    self.assertIn("retry", str(out))

    def test_missing_map_or_stale_paths(self):
        self.commit({"map.md": None})
        self.assertIn("map.md", str(self.verify("must-not-run", "failed")))
        self.commit({"map.md": MAP, "app.py": None, "renamed.py": "v2"})
        self.assertIn("app.py", str(self.verify("must-not-run", "failed")))

    def test_map_must_have_its_own_entry_and_paths(self):
        for broken in [MAP.replace("## submit", "## other"), MAP + MAP,
                       MAP.replace("- 失敗", "- 未知"), MAP.replace("`app.py`", "`gone.py`"),
                       MAP.replace("接收端只看到一筆", "TODO")]:
            with self.subTest(broken=broken):
                self.commit({"map.md": broken})
                self.verify("must-not-run", "failed")

    def test_colon_after_field_name_is_accepted_but_not_as_a_value(self):
        for separator in ("：", ": ", "\u3000"):
            with self.subTest(separator=separator):
                self.commit({"map.md": re.sub(r"^(- \S+) ", rf"\1{separator}", MAP, flags=re.M)})
                self.assertEqual(self.verify()["status"], "passed")
        for empty in ("：", "： ", " ：", "：待補", " ：TODO"):
            with self.subTest(empty=empty):
                self.commit({"map.md": MAP.replace(" 接收端只看到一筆", empty)})
                self.assertIn("成功", str(self.verify("must-not-run", "failed")))

    def test_retry_can_resume_but_login_changes_invalidate_both(self):
        approved = self.tmp / "confirmed.json"
        self.plan["features"]["submit"]["paths"].append("login.py")
        self.plan["features"]["login"] = {
            "map": "map.md", "paths": ["login.py", "test_login.py"],
            "cases": [["LoginTests", "authenticate"]]}
        approved.write_text(json.dumps(self.plan))
        args = ("--approved-plan", str(approved))
        submit = MAP.replace("`app.py`", "`login.py` 和 `app.py`")
        login = MAP.replace("## submit", "## login").replace("app.py", "login.py")
        self.base = self.commit({"map.md": submit + login, "login.py": "v1", "test_login.py": "test"})
        self.commit({"app.py": "retry", "map.md": submit.replace("重試", "安全重試") + login})
        out = self.verify(extra=args)
        self.assertEqual(out["features"], ["submit"])
        self.commit({"login.py": "v2"})
        out = self.verify("pass", "incomplete", args)
        self.assertEqual(set(out["features"]), {"login", "submit"})
        self.assertIn("authenticate", out["reason"])

    def test_unknown_change_does_not_skip_independent_checks(self):
        self.commit({"app.py": "v2", "unknown.py": "needs triage"})
        out = self.verify("pass", "incomplete")
        self.assertIn("unknown.py", out["reason"])
        self.assertEqual(out["features"], ["submit"])
        self.verify("failure", "failed")

    def test_invalid_external_plan_never_passes(self):
        self.commit({"app.py": "v2"})
        plan = self.tmp / "bad.json"
        for raw in ('{', '{}', '{"target":"a","target":"unit"}',
                    json.dumps(self.plan).replace('"unit"', '"other"'),
                    json.dumps(self.plan).replace('"app.py"', '"../outside"')):
            with self.subTest(plan=raw):
                plan.write_text(raw)
                self.verify("must-not-run", "incomplete", ("--approved-plan", str(plan)))

    def test_unmapped_and_exempt_paths(self):
        self.commit({"style.txt": "only spacing"})
        self.verify("must-not-run", "not_applicable")
        self.commit({"unknown.py": "needs triage"})
        self.assertIn("unknown.py", str(self.verify("must-not-run", "incomplete")))

    def test_candidate_cannot_shorten_required_list(self):
        self.plan["features"]["submit"]["cases"].pop()
        self.commit({"app.py": "v2", "docs/feature-checks.json": json.dumps(self.plan)})
        self.assertIn("feature-checks.json", str(self.verify("must-not-run", "incomplete")))

    def test_base_cannot_be_the_candidate_itself(self):
        self.commit({"app.py": "v2"})
        out = self.verify("must-not-run", "incomplete", base="HEAD")
        self.assertIn(self.base, out["reason"])

    def test_earlier_commit_cannot_supply_a_shortened_list(self):
        self.plan["features"]["submit"]["cases"].pop()
        shortened = self.commit({"docs/feature-checks.json": json.dumps(self.plan)})
        self.commit({"app.py": "v2"})
        out = self.verify("missing", "incomplete", base=shortened)
        self.assertIn(self.base, out["reason"])
        self.assertIn("feature-checks.json", self.verify("missing", "incomplete")["reason"])

    def test_moved_target_requires_the_fork_point(self):
        self.git("switch", "-qc", "candidate")
        self.commit({"app.py": "candidate"})
        self.git("switch", "-q", "-")
        target = self.commit({"app.py": "target moved"})
        self.git("switch", "-q", "candidate")
        out = self.verify("must-not-run", "incomplete", base=target, into=target)
        self.assertIn(self.base, out["reason"])
        self.verify(into=target)

    def test_local_work_directly_on_the_target_can_finish(self):
        self.commit({"app.py": "v2"})
        self.verify(into="HEAD")

    def test_new_plan_must_match_reviewed_copy(self):
        approved = self.tmp / "reviewed.json"
        approved.write_bytes(self.config.read_bytes())
        self.plan["features"]["submit"]["cases"].append(["SubmitTests", "reopen"])
        self.commit({"app.py": "v2", "docs/feature-checks.json": json.dumps(self.plan)})
        args = ("--approved-plan", str(approved))
        self.verify("must-not-run", "incomplete", args)
        approved.write_bytes(self.config.read_bytes())
        self.assertIn("reopen", self.verify("pass", "incomplete", args)["reason"])

    def test_new_feature_preapproved_outside_repo(self):
        approved = self.tmp / "reviewed.json"
        self.plan["features"]["submit"]["paths"].append("new.py")
        approved.write_text(json.dumps(self.plan))
        self.commit({"new.py": "new"})
        args = ("--approved-plan", str(approved))
        self.verify("must-not-run", "failed", args)
        self.commit({"map.md": MAP.replace("`app.py`", "`app.py` 與 `new.py`")})
        self.verify(extra=args)
        self.verify("must-not-run", "incomplete", ("--approved-plan", str(self.config)))

    def test_new_feature_requires_its_own_entry(self):
        reviewed = self.tmp / "new-feature.json"
        self.plan["features"]["undo"] = {
            "paths": ["undo.py", "test_undo.py"], "map": "undo.md",
            "cases": [["SubmitTests", "retry"]]}
        reviewed.write_text(json.dumps(self.plan))
        self.commit({"undo.py": "new", "test_undo.py": "new"})
        args = ("--approved-plan", str(reviewed))
        self.assertIn("undo.md", self.verify("must-not-run", "failed", args)["reason"])
        self.commit({"undo.md": MAP.replace("## submit", "## undo").replace("app.py", "undo.py")})
        self.assertEqual(self.verify(extra=args)["features"], ["undo"])

    def test_wrong_revision_or_changes_during_run(self):
        self.commit({"app.py": "v2"})
        self.verify("must-not-run", "incomplete", head=self.base)
        self.verify("mutate", "incomplete")
        self.verify("must-not-run", "incomplete")
