"""Check the CLI against the XML shapes of flat and grouped test runs."""
from pathlib import Path
import subprocess
import sys
import unittest


CHECK = Path(__file__).resolve().parents[1] / "scripts/check_test_cases.py"


class CheckTestCasesTests(unittest.TestCase):
    def check(self, xml, *names):
        return subprocess.run([sys.executable, "-B", CHECK, *names],
                              input=xml, capture_output=True, text=True)

    def test_flat_and_grouped_results_match_by_exact_name(self):
        for xml in ('<testsuites><testcase name="save"/><testcase name="retry"/></testsuites>',
                    '<testsuite><testcase name="retry"/><testcase name="save"/></testsuite>'):
            with self.subTest(xml=xml):
                self.assertEqual(self.check(xml, "save", "retry").returncode, 0)

    def test_partial_selection_and_file_fallback_do_not_pass(self):
        for name in ("save", "save retry", "example.test.mjs"):
            result = self.check(f'<testsuites><testcase name="{name}"/></testsuites>', "save", "retry")
            self.assertEqual(result.returncode, 2)
            self.assertIn("retry", result.stderr)

    def test_ambiguous_or_unexecuted_results_do_not_pass(self):
        for body in ('<testcase name="a"/>' * 2, '<testcase name="a"><skipped/></testcase>',
                     '<testcase name="a" status="notrun"/>', '<testcase name="a" status="run" result="skipped"/>',
                     '<testcase name="a"><skipped type="todo"/></testcase>'):
            with self.subTest(body=body):
                self.assertEqual(self.check(f"<testsuite>{body}</testsuite>", "a").returncode, 2)

    def test_unrelated_failure_or_suite_error_preserves_failure(self):
        for failed in ('<testcase name="b"><failure>private output</failure></testcase>',
                       '<testsuite errors="1"/>', '<testcase name="b"><error/></testcase>'):
            result = self.check(f'<testsuites><testcase name="a"/>{failed}</testsuites>', "a")
            self.assertEqual(result.returncode, 1)
            self.assertNotIn("private output", result.stdout + result.stderr)

    def test_missing_or_invalid_input_never_passes(self):
        for xml in ("", "<testsuite>", '<other><testcase name="a"/></other>', "<testsuite/>"):
            self.assertEqual(self.check(xml, "a").returncode, 2)
        for names in ([], ["a", "a"], [" "]):
            self.assertEqual(self.check('<testsuite><testcase name="a"/></testsuite>', *names).returncode, 2)
