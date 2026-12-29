"""Local files only. Optional integration test uses an isolated Codex home."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import codex_plugins as cp
import plugin_manager as pm

ID = "demo@sample"
REL = Path("plugins/cache/sample/demo")


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")


def marketplace(path, version="1.0.0"):
    write(path / ".agents/plugins/marketplace.json", {
        "name": "sample", "interface": {"displayName": "Sample"},
        "plugins": [{"name": "demo", "source": {"source": "local", "path": "./plugins/demo"},
                     "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                     "category": "Productivity"}]})
    write(path / "plugins/demo/.codex-plugin/plugin.json",
          {"name": "demo", "description": "Temporary example", "version": version, "skills": "./skills/"})
    write(path / "plugins/demo/skills/sample/SKILL.md",
          "---\nname: sample\ndescription: A test only\n---\n\nSample.")


@unittest.skipUnless(os.name == "posix" and cp.tomllib, "POSIX and Python 3.11 required")
class Shared(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.names = [".codex", ".codex-work", ".codex-lab"]
        self.homes = [self.home / n for n in self.names]
        self.one, self.two, self.three = self.homes
        for h in self.homes:
            write(h / "config.toml", '# existing\nmodel = "unchanged"\n')
        (self.home / "private-config").mkdir()
        for mock in (patch.dict(os.environ, {"CODEX_HOME": str(self.three), "HOME": str(self.home)}),
                     patch.object(cp.capa_core, "get_private_dir", return_value=self.home),
                     patch.object(pm, "_PLUGINS_CACHE", {})):
            mock.start()
            self.addCleanup(mock.stop)
        self.sample = self.one / ".tmp/marketplaces/sample"
        marketplace(self.sample)
        write(self.one / REL / "1/.claude-plugin/plugin.json", {"name": "demo", "version": "1"})
        write(self.one / "config.toml", '# existing\n[marketplaces.sample]\nsource_type = "git"\n'
              'source = "org/market" # keep\n[plugins."demo@sample"]\nenabled = true # preserve\n'
              '[plugins."test@openai-bundled"]\nenabled = false\n')
        self.initial = [(h / "config.toml").read_bytes() for h in self.homes]

    def adopt(self, **kw):
        return cp.apply("adopt", [ID], self.names, **kw)

    def assert_original(self):
        self.assertEqual(self.initial, [(h / "config.toml").read_bytes() for h in self.homes])
        self.assertTrue(self.sample.is_dir())
        self.assertTrue((self.one / REL / "1").is_dir())
        self.assertFalse((self.one / REL).is_symlink())
        self.assertFalse((self.two / REL).is_symlink())
        self.assertFalse(cp.settings_path().exists())

    def test_migrate_and_follow(self):
        self.adopt(dry_run=True)
        self.assert_original()
        result = self.adopt()
        backup = Path(result["backup"])
        self.assertEqual((backup / ".codex-config.toml").read_bytes(), self.initial[0])
        for h in self.homes:
            self.assertTrue(cp.linked(h, ID))
            self.assertEqual(cp.parse(cp.read(h / "config.toml"))["marketplaces"]["sample"]["source"],
                             str(cp.store() / "marketplaces/sample"))
        self.assertTrue((self.one / REL).samefile(self.three / REL))
        with patch.object(subprocess, "run", side_effect=AssertionError("no CLI needed")):
            profile = "codex:.codex-work"
            pm.run_plugin_action(profile, "disable", ID)
            pm.run_plugin_action("codex", "default-off", ID)
            # Profile membership is based on the directory, even if CODEX_HOME changes.
            with patch.dict(os.environ, {"CODEX_HOME": str(self.two)}):
                res = pm.run_plugin_action("codex", "default-on", ID)
                self.assertEqual(sorted(p["enabled"] for st in res["codexStates"].values()
                                        for p in st["plugins"] if p["id"] == ID), [False, True, True])
                plugin = res["toolState"]["plugins"][0]
                self.assertTrue(plugin["override"])
                self.assertEqual(plugin["version"], "1")
                pm.run_plugin_action("codex", "follow", ID)
        self.assertEqual(cp.info()["plugins"][ID]["overrides"], {})
        one = (self.one / "config.toml").read_text()
        self.assertIn("# preserve", one)
        self.assertIn("# keep", one)
        self.assertIn('[plugins."test@openai-bundled"]\nenabled = false', one)
        self.assertNotIn("openai-bundled", (self.three / "config.toml").read_text())

    def test_foreign_link_and_invalid_id(self):
        for unsafe in ("x@openai-curated-remote", "x@workspace-directory", "x@../else", "..@name", "x@a/b"):
            with self.assertRaises(ValueError):
                cp.parts(unsafe)
        (self.two / "plugins").symlink_to(self.one / "plugins", target_is_directory=True)
        with self.assertRaises(ValueError):
            self.adopt()
        self.assert_original()

    def test_write_failure_restores_moved_data(self):
        real = cp.write
        def fail_once(path, data):
            if path == self.two / "config.toml":
                raise OSError("read-only")
            real(path, data)
        with patch.object(cp, "write", side_effect=fail_once), self.assertRaises(OSError):
            self.adopt()
        self.assert_original()
        self.assertFalse((cp.store() / "plugins" / REL.relative_to("plugins/cache")).exists())

    def test_two_installations_conflict(self):
        shutil.copytree(self.one / REL, self.two / REL)
        with self.assertRaises(ValueError):
            self.adopt()
        self.assert_original()

    def test_bad_profile_and_unexpected_target_block_writes(self):
        self.adopt()
        with self.assertRaises(ValueError):
            pm.run_plugin_action("codex", "disable", "other@sample")
        with self.assertRaises(ValueError):
            pm.run_plugin_action("codex", "uninstall", ID)
        (self.two / REL).unlink()
        (self.two / REL).symlink_to(self.home, target_is_directory=True)
        with self.assertRaises(ValueError):
            cp.toggle(self.one, ID, "disable")
        self.assertEqual(cp.info()["plugins"][ID]["overrides"], {})

    @unittest.skipUnless(shutil.which("codex"), "Codex CLI optional")
    def test_real_local_agent_install_update_preserves_override(self):
        source = self.home / "fresh"
        self.one.joinpath("config.toml").write_text("# clean\n")
        shutil.rmtree(self.one / REL)
        marketplace(source)
        cp.apply("install", [ID], self.names, source=str(source))
        cp.toggle(self.two, ID, "disable")
        marketplace(source, "2.0.0")
        with patch.dict(os.environ, {"CODEX_HOME": str(self.one)}):
            cp.apply("update", [ID])
        for h in self.homes:
            result = subprocess.run(["codex", "plugin", "list", "--marketplace", "sample", "--json"],
                                    env=dict(os.environ, CODEX_HOME=str(h)), cwd=h, capture_output=True,
                                    timeout=20, check=True, text=True)
            plugin = json.loads(result.stdout)["installed"][0]
            self.assertEqual(plugin["version"], "2.0.0")
            self.assertEqual(plugin["enabled"], h != self.two)
            self.assertTrue((self.one / REL).samefile(h / REL))


if __name__ == "__main__":
    unittest.main()
