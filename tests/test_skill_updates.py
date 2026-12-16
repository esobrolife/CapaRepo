import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("hub", Path(__file__).parents[1] / "scripts/project-hub.py")
hub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hub)
git = hub.update_git


class SkillUpdates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.repo = root / "work"
        self.remote = root / "remote.git"
        upstream = self.upstream = root / "source"
        git(root, "init", "--bare", str(self.remote))
        for repo in (self.repo, upstream):
            git(root, "init", "-b", "main", str(repo))
            git(repo, "config", "user.name", "Test")
            git(repo, "config", "user.email", "test@example.invalid")
            git(repo, "config", "commit.gpgsign", "false")
        (upstream / "SKILL.md").write_text("new")
        (upstream / "added").touch()
        (upstream / "other-skill").mkdir()
        (upstream / "other-skill/SKILL.md").touch()
        self.skills = []
        for sid in ("one", "two", "dirty"):
            dest = self.repo / "skills" / sid
            dest.mkdir(parents=True)
            (dest / "SKILL.md").write_text("old")
            (dest / "removed").touch()
            self.skills.append(dict(id=sid, path=str(dest), source="public", hasUpstream=True,
                                    sourceInfo=dict(repoUrl=upstream.as_uri(), cloneUrl=str(upstream),
                                                    importedAt="2025-01-01")))
        for repo in (self.repo, upstream):
            git(repo, "add", ".")
            git(repo, "commit", "-m", "base")
        git(self.repo, "remote", "add", "origin", str(self.remote))
        git(self.repo, "push", "-u", "origin", "main")
        for obj, name, value in [
            (hub.core, "collect_skills", (self.skills, {})),
            (hub.core, "get_public_skills_dir", self.repo / "skills"),
            (hub.core, "get_private_skills_dir", None),
            (hub, "fetch_upstream_latest_commit", {}),
        ]:
            mock = patch.object(obj, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        sync = patch.object(hub, "resync_linked_projects", return_value=[])
        self.sync = sync.start()
        self.addCleanup(sync.stop)

    def test_batch_only_commits_successes(self):
        (self.repo / "other").touch()
        git(self.repo, "add", "other")
        (self.repo / "skills/dirty/SKILL.md").write_text("local")
        result = hub.update_skills_from_upstream(["one", "dirty", "two", "one"])
        self.assertEqual(len(result["errors"]), 1, result)
        self.assertEqual(result["pushed"], ["work"])
        self.sync.assert_called_once_with(None)
        self.assertEqual(git(self.remote, "rev-list", "--count", "main"), "2")
        self.assertEqual(git(self.remote, "log", "-1", "--format=%B", "main"),
                         "2025-01-01 → " + hub.datetime.now().strftime("%Y-%m-%d"))
        for sid in ("one", "two"):
            self.assertEqual(git(self.remote, "show", f"main:skills/{sid}/SKILL.md"), "new")
            self.assertEqual(git(self.remote, "ls-tree", "--name-only", f"main:skills/{sid}").splitlines(),
                             ["SKILL.md", "SOURCE.md", "added"])
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only"), "other")
        self.assertEqual((self.repo / "skills/dirty/SKILL.md").read_text(), "local")

    def test_single_push_failure_preserves_commit(self):
        git(self.repo, "remote", "set-url", "--push", "origin", str(self.remote.parent / "absent"))
        result = hub.update_skills_from_upstream(["one"])
        self.assertIn("已提交", result["errors"][0])
        self.assertFalse(result["pushed"])
        self.assertEqual(git(self.repo, "rev-list", "--count", "HEAD"), "2")
        self.assertEqual(git(self.remote, "rev-list", "--count", "main"), "1")
        self.assertIn("不同步", hub.update_skills_from_upstream(["two"])["errors"][0])

    def test_ignored_files_must_survive_update_unchanged(self):
        (self.repo / ".git/info/exclude").write_text(".gitignore\nprivate.txt\n")
        (self.upstream / ".gitignore").write_text("docs/\n")
        git(self.upstream, "add", "-f", ".gitignore")
        git(self.upstream, "commit", "-m", "upstream ignore rules")
        for sid, name, content in [
            ("one", ".gitignore", "docs/\n"),
            ("two", ".gitignore", "mine/\n"),
            ("dirty", "private.txt", "keep"),
        ]:
            (self.repo / "skills" / sid / name).write_text(content)
        result = hub.update_skills_from_upstream(["one", "two", "dirty"])
        self.assertEqual([item["skillId"] for item in result["updated"]], ["one"], result)
        self.assertEqual(result["pushed"], ["work"])
        self.assertEqual(len(result["errors"]), 2)
        self.assertEqual((self.repo / "skills/two/.gitignore").read_text(), "mine/\n")
        self.assertEqual((self.repo / "skills/dirty/private.txt").read_text(), "keep")
        self.assertEqual((self.repo / "skills/one/.gitignore").read_text(), "docs/\n")
