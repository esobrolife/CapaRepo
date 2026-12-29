"""Check profile routing without launching a real CLI or editing the user's settings."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import plugin_manager as pm


class CodexProfiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.default = self.home / ".codex"
        self.work = self.home / ".codex-work"
        self.other = self.home / ".codex-other"
        for folder in (self.default, self.work, self.other):
            folder.mkdir()
            (folder / "config.toml").write_text(
                '[plugins."example@demo"]\nenabled = true\n[marketplaces.demo]\n'
                'source_type = "local"\n' + f"source = '{folder / 'store'}'\n", encoding="utf-8")
        for mock in (patch.object(Path, "home", return_value=self.home),
                     patch.dict(os.environ, {"CODEX_HOME": ""}),
                     patch.object(pm, "_PLUGINS_CACHE", {}),
                     patch.object(pm.shutil, "which", side_effect=lambda name: name if name == "codex" else None)):
            mock.start()
            self.addCleanup(mock.stop)
        self.calls = []
        self.cli = patch.object(subprocess, "run", side_effect=self.fake_cli)
        self.cli.start()
        self.addCleanup(self.cli.stop)

    def fake_cli(self, cmd, *, env, **kwargs):
        home = Path(env["CODEX_HOME"])
        self.calls.append((home, cmd))
        if cmd[2] == "list":
            out = json.dumps({"installed": [{"pluginId": "example@demo", "marketplaceName": "demo",
                                             "version": "1.0"}],
                              "available": [{"pluginId": "another@demo", "marketplaceName": "demo"},
                                            {"pluginId": "hidden@unrelated", "marketplaceName": "unrelated"}]})
        else:
            out = "done"
        return subprocess.CompletedProcess(cmd, 0, out, "")

    def test_all_profiles_and_cache(self):
        (self.home / ".codexbar").mkdir()
        (self.home / ".claude-test").mkdir()
        tools = pm.list_plugins()["tools"]
        self.assertEqual(set(tools), {"claude", "agy", "codex", "codex:.codex-work", "codex:.codex-other"})
        for key, home in [("codex", self.default), ("codex:.codex-work", self.work),
                          ("codex:.codex-other", self.other)]:
            self.assertTrue(tools[key]["plugins"][0]["enabled"])
            self.assertEqual(tools[key]["marketplaces"][0]["location"], str(home / "store"))
            self.assertEqual(tools[key]["tool"], "codex")
        self.assertEqual(len({t["label"] for t in tools.values()}), len(tools))
        self.assertEqual(os.environ["CODEX_HOME"], "")
        self.assertEqual(self.calls, [])
        pm.list_plugins()
        self.assertEqual(self.calls, [])
        pm.list_plugins("codex:.codex-work", force=True)
        self.assertEqual(self.calls, [])

    def test_configured_home_is_not_listed_twice_or_confused_with_default(self):
        pm.list_plugins()
        with patch.dict(os.environ, {"CODEX_HOME": str(self.work)}):
            tools = pm.list_plugins()["tools"]
            self.assertNotIn("codex:.codex-work", tools)
            self.assertEqual(tools["codex"]["marketplaces"][0]["location"], str(self.work / "store"))
            self.assertEqual(tools["codex:.codex"]["marketplaces"][0]["location"], str(self.default / "store"))
            self.assertEqual(os.environ["CODEX_HOME"], str(self.work))

    def test_local_config_and_skill_cache_need_no_cli(self):
        if pm.tomllib is None:
            self.skipTest("Local TOML needs Python 3.11")
        for home in (self.work, self.default):
            skill = home / "plugins/cache/demo/example/1/skills" / home.name[1:]
            skill.mkdir(parents=True)
            (skill / "SKILL.md").touch()
        (self.work / "config.toml").write_text('[plugins."example@demo"]\nenabled = false\n')
        tools = pm.list_plugins()["tools"]
        self.assertEqual(self.calls, [])
        self.assertEqual(tools["codex:.codex-work"]["plugins"][0]["skills"], ["codex-work"])
        self.assertFalse(tools["codex:.codex-work"]["plugins"][0]["enabled"])
        self.assertTrue(tools["codex"]["plugins"][0]["enabled"])

    def test_empty_settings_are_distinct_from_unreadable_settings(self):
        if pm.tomllib is None:
            self.skipTest("Local TOML needs Python 3.11")
        (self.work / "config.toml").write_text("[other]\n")
        (self.other / "config.toml").write_text("[broken")
        tools = pm.list_plugins()["tools"]
        self.assertEqual(self.calls, [])
        empty = tools["codex:.codex-work"]
        self.assertEqual(empty["plugins"], [])
        self.assertTrue(empty["fromConfig"])
        self.assertFalse(empty.get("warning"))
        self.assertFalse(empty["error"])
        self.assertTrue(tools["codex:.codex-other"]["error"])
        self.assertFalse(tools["codex:.codex-other"]["fromConfig"])

    def test_cache_adds_metadata_without_reviving_unconfigured_plugins(self):
        cache = self.work / "plugins/cache/demo"
        for name in ("example", "old"):
            manifest = cache / name / "1.2.3/.codex-plugin/plugin.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"version": "1.2.3"}))
        key = "codex:.codex-work"
        with patch.object(pm.shutil, "which", return_value=None):
            state = pm.list_plugins(key)["tools"][key]
        self.assertEqual([(p["name"], p["version"]) for p in state["plugins"]], [("example", "1.2.3")])
        self.assertFalse(state["capabilities"].get("install"))
        self.assertEqual(self.calls, [])

    def test_catalog_query_only_runs_for_selected_marketplace_and_profile(self):
        key = "codex:.codex-work"
        result = pm.run_plugin_action(key, "marketplace-list", "demo")
        self.assertEqual(self.calls, [(self.work, ["codex", "plugin", "list", "--marketplace", "demo",
                                                  "--json", "--available"])])
        self.assertEqual([(p["id"], p["installed"]) for p in result["entries"]],
                         [("example@demo", True), ("another@demo", False)])
        self.assertEqual(result["tool"], key)
        self.assertEqual(result["marketplace"], "demo")

    def test_catalog_rejects_unknown_name_and_timeout_keeps_local_results(self):
        key = "codex:.codex-work"
        before = pm.list_plugins(key)
        for name in ("", "../other", "unconfigured"):
            with self.assertRaises(ValueError):
                pm.run_plugin_action(key, "marketplace-list", name)
        self.assertEqual(self.calls, [])
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("codex", 8)) as cli:
            with self.assertRaisesRegex(RuntimeError, "逾時"):
                pm.run_plugin_action(key, "marketplace-list", "demo")
            cli.assert_called_once()
        self.assertEqual(pm.list_plugins(key), before)
        self.assertEqual(self.calls, [])

    def test_rescan_refreshes_local_state_and_ignores_broken_cache_metadata(self):
        manifest = self.work / "plugins/cache/demo/example/1.0/.codex-plugin/plugin.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text("{")
        key = "codex:.codex-work"
        first = pm.list_plugins(key)["tools"][key]
        self.assertEqual(first["plugins"][0]["version"], "")
        self.assertFalse(first["error"])
        (self.work / "config.toml").write_text('[plugins."example@demo"]\nenabled = false\n')
        self.assertFalse(pm.list_plugins(key, force=True)["tools"][key]["plugins"][0]["enabled"])
        self.assertEqual(self.calls, [])

    def test_only_locally_present_curated_catalog_is_offered(self):
        manifest = self.work / ".tmp/plugins/.agents/plugins/marketplace.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text('{"name": "openai-curated"}')
        tools = pm.list_plugins()["tools"]
        self.assertEqual([m["name"] for m in tools["codex"]["marketplaces"]], ["demo"])
        curated = tools["codex:.codex-work"]["marketplaces"][-1]
        self.assertTrue(curated["builtin"])
        self.assertEqual(curated["name"], "openai-curated")
        self.assertEqual(self.calls, [])

    def test_toggle_and_refresh_only_selected_profile(self):
        pm.list_plugins()
        self.calls.clear()
        key = "codex:.codex-work"
        result = pm.run_plugin_action(key, "disable", "example@demo")
        self.assertEqual(result["tool"], key)
        self.assertFalse(result["toolState"]["plugins"][0]["enabled"])
        self.assertIn("false", (self.work / "config.toml").read_text())
        for folder in (self.default, self.other):
            self.assertIn("true", (folder / "config.toml").read_text())
        self.assertEqual(self.calls, [])
        self.assertTrue(pm.run_plugin_action(key, "enable", "example@demo")["toolState"]["plugins"][0]["enabled"])

    def test_plugin_and_marketplace_actions_use_profile_environment(self):
        for action, target, args in [
            ("install", "example@demo", ["add", "example@demo"]),
            ("uninstall", "example@demo", ["remove", "example@demo"]),
            ("marketplace-add", "org/store", ["marketplace", "add", "org/store"]),
            ("marketplace-remove", "demo", ["marketplace", "remove", "demo"]),
            ("marketplace-update", "", ["marketplace", "upgrade"]),
        ]:
            with self.subTest(action=action):
                self.calls.clear()
                pm.run_plugin_action("codex:.codex-other", action, target)
                self.assertEqual(self.calls[0], (self.other, ["codex", "plugin", *args]))
                self.assertEqual(len(self.calls), 1)

    def test_failed_install_does_not_retry_on_default(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "failed")) as cli:
            with self.assertRaisesRegex(RuntimeError, "failed"):
                pm.run_plugin_action("codex:.codex-work", "install", "example@demo")
            cli.assert_called_once()
            self.assertEqual(cli.call_args.kwargs["env"]["CODEX_HOME"], str(self.work))

    def test_extra_profile_does_not_offer_to_clean_up_active_skills(self):
        for home in (self.work, self.default):
            skill = home / "plugins/cache/demo/example/1/skills" / home.name[1:]
            skill.mkdir(parents=True)
            (skill / "SKILL.md").touch()
        payload = pm.list_plugins()
        self.assertEqual(set(pm.build_enabled_plugin_skill_map(payload)), {"codex"})
        self.assertEqual(set(pm.get_cached_enabled_plugin_skill_map()), {"codex"})

    def test_toggle_does_not_replace_linked_settings(self):
        cfg = self.work / "config.toml"
        cfg.unlink()
        try:
            cfg.symlink_to(self.default / "config.toml")
        except OSError:
            self.skipTest("File links unavailable")
        with self.assertRaises(ValueError):
            pm.run_plugin_action("codex:.codex-work", "disable", "example@demo")
        self.assertTrue(cfg.is_symlink())
        self.assertIn("true", cfg.read_text())
        self.assertEqual(self.calls, [])

    def test_reject_unknown_removed_and_linked_profiles_even_after_cache_hit(self):
        pm.list_plugins()
        self.calls.clear()
        (self.work / "config.toml").unlink()
        self.work.rmdir()
        try:
            (self.home / ".codex-link").symlink_to(self.other, target_is_directory=True)
        except OSError:
            pass
        for key in ("codex:.codex-work", "codex:.codex-link", "codex:../other", str(self.other), "claude:.claude-test"):
            with self.assertRaises(ValueError):
                pm.list_plugins(key)
            with self.assertRaises(ValueError):
                pm.run_plugin_action(key, "disable", "example@demo")
        self.assertEqual(self.calls, [])
        self.assertFalse(self.work.exists())
        self.assertIn("true", (self.other / "config.toml").read_text())


if __name__ == "__main__":
    unittest.main()
