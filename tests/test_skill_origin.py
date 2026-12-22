"""Check private authorship without changing the rules for imports or the public catalog."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import capa_core as core


class SkillOriginTests(unittest.TestCase):
    def test_only_private_authored_skills_can_opt_out_of_prefix(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            private = root / "private-skills"
            public = root / "skills"
            cache = root / "cache"
            for folder, name in (
                (private, "pilot"), (private, "unmarked"), (private, "imported"),
                (private, "eso-existing"), (public, "ordinary"), (cache, "cached"),
            ):
                dest = folder / name
                dest.mkdir(parents=True)
                meta = "" if name in {"unmarked", "eso-existing"} else "metadata:\n  origin: custom\n"
                source = dest / "SKILL.md"
                source.write_text(f"---\nname: {name}\ndescription: Example\n{meta}---\n", encoding="utf-8")
                if name == "imported":
                    (dest / "SOURCE.md").touch()
                self.assertEqual(core.parse_skill_meta(source), (name, "Example"))

            with patch.multiple(core, get_private_dir=lambda: root,
                                get_private_skills_dir=lambda: private,
                                get_public_skills_dir=lambda: public,
                                get_external_skills_dir=lambda: cache,
                                load_external_manifest=lambda: {},
                                _get_repo_skill_git_timestamps=lambda *_: ({}, set())):
                skills, _ = core.collect_skills()
            self.assertEqual({s["id"]: s["origin"] for s in skills}, {
                "pilot": "custom", "eso-existing": "custom", "unmarked": "external",
                "imported": "external", "ordinary": "external", "cached": "external",
            })
