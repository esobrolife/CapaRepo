"""Exercise local stage records from a real CLI in disposable projects."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/stage_log.py"


class StageLogTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.env = dict(os.environ, XDG_STATE_HOME=str(self.root / "state"))
        for key in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
            self.env.pop(key, None)

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, "-I", "-B", SCRIPT, *args],
                                cwd=self.project, env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        return result.stdout.strip()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.project, env=self.env, text=True)

    def test_resume_keeps_failures_and_only_retries_the_affected_stage(self):
        run = self.cli("begin", "fix", "build", "qa")
        self.assertIn("未結束 build qa", self.cli("check", run, ok=False))
        self.cli("mark", run, "build", "ok", "修復越界", "--next", "qa")
        self.cli("mark", run, "qa", "failed", "回歸失敗", "--cause", "test")
        self.assertIn("未結束 qa", self.cli("check", run, ok=False))
        self.cli("mark", run, "qa", "running")
        self.cli("mark", run, "qa", "ok", "續驗通過")
        report = self.cli("check", run)
        self.assertIn("qa failed", report)
        self.assertIn("qa ok", report)
        self.assertEqual(report.count("build ok"), 1)
        self.assertIn("qa 1 1 0 1 0 0 0 test=1", self.cli("report"))
        self.assertEqual(self.cli("show"), report)

    def test_parallel_runs_and_skip_are_distinct(self):
        one = self.cli("begin", "plan", "discovery", "sysarch", "design", "planner")
        two = self.cli("begin", "single", "planner")
        self.cli("mark", one, "discovery", "ok", "範圍確定")
        self.cli("mark", one, "sysarch", "reused", "沿用現有契約")
        self.cli("mark", one, "design", "skipped", "沒有介面", "--next", "planner")
        self.cli("mark", one, "planner", "blocked", "等待外部契約", "--cause", "dependency")
        self.cli("mark", two, "planner", "ok", "完成估時")
        self.assertIn("未結束 planner", self.cli("check", one, ok=False))
        self.assertNotIn("blocked", self.cli("check", two))
        self.assertIn("planner 2 0 1 0 0 0 0 dependency=1", self.cli("report"))

    def test_rejected_updates_never_change_the_file(self):
        run = self.cli("begin", "single", "setup")
        log = Path(self.cli("path")) / (run + ".jsonl")
        before = log.read_bytes()
        for args in [("setup", "running"), ("qa", "ok", "wrong stage"),
                     ("setup", "failed", "缺少分類"), ("setup", "ok", "a" * 49),
                     ("setup", "ok", "secret=value"), ("setup", "ok", "多行\n輸出"),
                     ("setup", "ok", "/tmp/log"), ("setup", "ok", "盤點完成", "--next", "qa")]:
            self.cli("mark", run, *args, ok=False)
        self.assertEqual(before, log.read_bytes())
        self.cli("show", "../other", ok=False)

    def test_ignored_workspace_stays_clean(self):
        self.git("init", "-q")
        (self.project / ".git/info/exclude").write_text(".capa/\n")
        run = self.cli("begin", "single", "build")
        self.cli("mark", run, "build", "ok", "局部驗證 3/3 通過")
        file = self.project / ".capa/product-studio" / (run + ".jsonl")
        plan, row = map(json.loads, file.read_text().splitlines())
        self.assertEqual(plan["stages"], ["build"])
        self.assertEqual(row["status"], "ok")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_no_repo_or_unprotected_repo_keeps_state_outside(self):
        self.cli("report")
        self.cli("show")
        self.assertFalse((self.root / "state").exists())
        run = self.cli("begin", "single", "design")
        self.assertEqual(list(self.project.iterdir()), [])
        self.git("init", "-q")
        self.assertIn(run, self.cli("show"))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_symlinked_storage_cannot_overwrite_other_files(self):
        self.git("init", "-q")
        (self.project / ".git/info/exclude").write_text(".capa/\n")
        other = self.root / "other"
        other.mkdir()
        (self.project / ".capa").symlink_to(other, target_is_directory=True)
        run = self.cli("begin", "single", "build")
        self.assertEqual(list(other.iterdir()), [])
        log = Path(self.cli("path")) / (run + ".jsonl")
        target = other / "unrelated"
        log.rename(target)
        before = target.read_bytes()
        log.symlink_to(target)
        self.cli("mark", run, "build", "ok", "局部驗證通過", ok=False)
        self.assertEqual(before, target.read_bytes())
