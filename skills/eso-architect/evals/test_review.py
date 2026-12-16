"""Deterministic checks for the local comparison tool. No LLM or project required."""
import json
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


def run_model(model):
    data = model if isinstance(model, str) else json.dumps(model)
    return subprocess.run([sys.executable, "-I", "-B", str(ROOT / "scripts" / "review.py")],
                          input=data, encoding="utf-8", capture_output=True, check=False)


class Comparison(unittest.TestCase):
    def setUp(self):
        self.model = {
            "required": ["可入場", "可查核"],
            "items": {
                "驗票": {"needs": ["驗證"], "covers": ["可入場"]},
                "驗證": {"needs": ["遠端授權"]},
                "遠端授權": {},
                "本地驗票": {"covers": ["可入場"]},
                "入場紀錄": {"covers": ["可查核"]},
                "副本": {"needs": ["入場紀錄"], "covers": ["可查核"]},
                "禮品商城": {"needs": ["商品目錄"]},
                "商品目錄": {},
            },
            "plans": {"舊": ["驗票", "入場紀錄"], "新": ["本地驗票", "入場紀錄"]},
            "forbidden": ["遠端授權"],
            "unproven": ["驗證"],
        }

    def evaluate(self):
        proc = run_model(self.model)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_indirect_conflict_and_isolation(self):
        result = self.evaluate()
        self.assertEqual(result["舊"]["forbidden_paths"], [["驗票", "驗證", "遠端授權"]])
        self.assertEqual(result["舊"]["unproven_paths"], [["驗票", "驗證"]])
        self.assertEqual(result["舊"]["no_current_outcome"], [])
        self.assertEqual(result["新"]["forbidden_paths"], [])
        self.assertEqual(result["新"]["unproven_paths"], [])

    def test_deleting_a_needed_outcome(self):
        self.model["plans"]["精簡"] = ["本地驗票"]
        self.assertEqual(self.evaluate()["精簡"]["missing"], ["可查核"])

    def test_extra_work_and_overlapping_controls(self):
        self.model["plans"]["全部"] = ["驗票", "入場紀錄", "副本", "禮品商城"]
        report = self.evaluate()["全部"]
        self.assertEqual(set(report["no_current_outcome"]), {"禮品商城", "商品目錄"})
        self.assertEqual(set(report["overlap"]["可查核"]), {"入場紀錄", "副本"})
        self.assertEqual(report["modeled_items"], 7)

    def test_cycle_does_not_poison_other_plan(self):
        self.model["items"]["遠端授權"]["needs"] = ["驗證"]
        result = self.evaluate()
        self.assertEqual(result["舊"]["cycles"], [["驗證", "遠端授權", "驗證"]])
        self.assertEqual(result["新"]["cycles"], [])

    def test_reject_ambiguous_or_incomplete_models(self):
        for bad in [
            '{"items":{},"items":{}}', "{",
            dict(self.model, required=[]), dict(self.model, unproven=["漏項"]),
            dict(self.model, forbidden="遠端授權"), dict(self.model, required=["可入場"]),
            dict(self.model, plans={"A": ["不存在"]}), dict(self.model, forebidden=[]),
            dict(self.model, items={"A": {"needs": ["B"]}}, forbidden=[], unproven=[]),
        ]:
            with self.subTest(bad=bad):
                result = run_model(bad)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

    def test_documented_example(self):
        doc = (ROOT / "references" / "check.md").read_text(encoding="utf-8")
        self.model = json.loads(doc.split("<<'JSON'\n", 1)[1].split("\nJSON\n", 1)[0])
        reports = self.evaluate()
        self.assertEqual(reports["全收"]["forbidden_paths"], [["前台", "登入", "雲端核准"]])
        self.assertEqual(reports["過度刪減"]["missing"], ["可救回訂單"])
        self.assertEqual(reports["建議"]["missing"], [])
        self.assertEqual(reports["建議"]["no_current_outcome"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
