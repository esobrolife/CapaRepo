"""A folder may hold several skills that belong together, one level down."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import capa_core as core


class SkillSetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for name in ("private-skills/alone", "private-skills/pack/one", "private-skills/pack/two",
                     "private-skills/pack/two/examples/inner", "private-skills/.hidden/three", "skills/one"):
            folder = self.root / name
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"---\nname: {folder.name}\ndescription: Example\n---\n", encoding="utf-8")
        (self.root / "private-skills/pack/README.md").write_text("About this set", encoding="utf-8")
        (self.root / "private-skills/notes").mkdir()

    def test_skills_are_found_one_level_down_and_no_further(self):
        private = self.root / "private-skills"
        names = [p.relative_to(private).as_posix() for p in core.iter_skill_dirs(private)]
        self.assertEqual(names, ["alone", "pack/one", "pack/two"])

    def test_catalog_uses_the_skill_name_and_the_private_copy(self):
        with patch.multiple(core, get_private_dir=lambda: self.root,
                            get_private_skills_dir=lambda: self.root / "private-skills",
                            get_public_skills_dir=lambda: self.root / "skills",
                            get_external_skills_dir=lambda: self.root / "none",
                            load_external_manifest=lambda: {},
                            _get_repo_skill_git_timestamps=lambda *_: ({}, set())):
            skills, paths = core.collect_skills()
            self.assertEqual([s["id"] for s in skills], ["alone", "one", "two"])
            self.assertEqual(paths["one"], self.root / "private-skills/pack/one")
            self.assertTrue(core.is_library_skill(paths["one"]))
            self.assertTrue(core.is_library_skill(paths["alone"]))
            for other in ("private-skills/pack", "private-skills/notes", "private-skills/pack/two/examples/inner", "elsewhere"):
                self.assertFalse(core.is_library_skill(self.root / other), other)


if __name__ == "__main__":
    unittest.main()
