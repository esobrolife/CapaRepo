"""Exercise the loopback UI contract, isolated Git remotes and an in-memory GitHub double."""
import base64
import io
import json
from pathlib import Path
import unittest
import urllib.request
from unittest.mock import patch
import zipfile

if __package__:
    from . import test_knowrepo as fixture
else:
    import test_knowrepo as fixture

pub = fixture.hub.publishing
delivery = pub.delivery
site = pub.site


class Github:
    def __init__(self, test):
        self.test = test
        self.target = None
        self.pages = None
        self.enabled = False
        self.site = {}
        self.draft = None
        self.outcome = "success"
        self.calls = []
        self.dispatches = 0
        for mock in (patch.object(delivery, "online", self.online),
                     patch.object(delivery, "time"),
                     patch.object(fixture.manager, "run", self.command),
                     patch.object(pub, "PLANS", {}), patch.object(pub, "PREVIEWS", {})):
            mock.start()
            test.addCleanup(mock.stop)

    def online(self, owner, name=site.MANIFEST):
        self.test.assertEqual(owner, "alice")
        return self.site.get(name)

    def command(self, *args, **kw):
        if args[:3] == ("gh", "release", "upload"):
            self.test.assertEqual(args[-2:], ("--repo", "alice/CapaRepo"))
            self.test.assertTrue(self.draft["draft"])
            self.test.assertEqual(args[3], self.draft["tag_name"])
            self.archive = Path(args[4]).read_bytes()
            self.draft["assets"] = [{"id": 41, "name": "site.zip", "size": len(self.archive)}]
            return ""
        if args[0] != "gh" or "--method" not in args:
            return self.test.command(*args, **kw)
        start = args.index("--method")
        method, route = args[start+1:start+3]
        body = json.loads(kw.get("input_text") or "{}")
        self.calls.append((method, route))
        result = self.request(method, route, body)
        return json.dumps(result) if result is not None else None

    def request(self, method, route, body):
        if route.endswith("/contents/"+delivery.WORKFLOW_PATH+"?ref=main"):
            raw = (self.test.capa / delivery.WORKFLOW_PATH).read_bytes()
            return {"content": base64.b64encode(raw).decode()}
        if route == "repos/esobrolife/CapaRepo/forks" and method == "POST":
            self.test.assertEqual(body, {"default_branch_only": True})
            self.target = {"id": 17, "full_name": "alice/CapaRepo", "visibility": "public",
                           "default_branch": "main", "permissions": {"admin": True},
                           "source": {"full_name": "esobrolife/CapaRepo"}}
            return self.target
        self.test.assertTrue(route.startswith("repos/alice/CapaRepo"))
        path = route.removeprefix("repos/alice/CapaRepo")
        if path == "":
            return self.target
        if path == "/pages":
            if method in ("POST", "PUT"):
                self.test.assertEqual(body, {"build_type": "workflow"})
                self.pages = {"build_type": "workflow", "html_url": "https://alice.github.io/CapaRepo/"}
            return self.pages
        if path == "/actions/permissions":
            if method == "PUT":
                self.enabled = body["enabled"]
            return {"enabled": self.enabled}
        if path == "/actions/workflows/publish-pages.yml":
            return {"state": "active"}
        if path == "/releases" and method == "POST":
            self.test.assertTrue(body["draft"])
            self.draft = {"id": 27, **body}
            return self.draft
        if path == "/releases/27":
            if method == "DELETE":
                self.draft = None
                return {}
            return self.draft
        if path == "/actions/workflows/publish-pages.yml/dispatches":
            self.test.assertEqual(body["inputs"], {"asset_id": "41", "digest": site.digest(self.archive)})
            self.dispatches += 1
            return {"workflow_run_id": 12}
        if path == "/actions/runs/12":
            if self.outcome == "success":
                with zipfile.ZipFile(io.BytesIO(self.archive)) as z:
                    self.site = {name: z.read(name) for name in z.namelist()}
            return {"status":"completed","conclusion":self.outcome}
        raise AssertionError((method, route))


class Publishing(unittest.TestCase):
    def setUp(self):
        self.t = fixture.KnowRepo()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)
        self.t.create()
        self.root = self.t.know
        self.git = lambda *args: self.t.original("git", *args, cwd=self.root)
        self.gh = Github(self.t)
        self.addCleanup(self.close_previews)

    def close_previews(self):
        for server in list(pub.PREVIEWS.values()):
            server.shutdown()
            server.server_close()
        pub.PREVIEWS.clear()

    def call(self, action, data=None, expected=200):
        return self.t.call("publishing/" + action, data, expected)

    def apply(self, result, expected=200):
        return self.call("apply", {"confirmation": result["confirmation"]}, expected)

    def setup_pages(self):
        return self.apply(self.call("setup-review"))

    def article(self, slug, title, visibility="public", content=None):
        key = "30-resources/" + slug
        folder = self.root / key
        folder.mkdir(exist_ok=True)
        (folder / "note.md").write_text(
            f"---\ntitle: {title}\nvisibility: {visibility}\n---\nraw-only", encoding="utf-8")
        (folder / "index.html").write_text(
            '<!doctype html><meta charset="utf-8"><h1>' + (content or title) + "</h1>", encoding="utf-8")
        return key

    def params(self, *ids):
        return {"selected": list(ids), "revision": self.call("status")["revision"]}

    def release(self, *ids, expected=200):
        plan = self.call("review", self.params(*ids))
        return self.apply(plan, expected)

    def test_fork_setup_filtered_release_and_last_withdrawal(self):
        ready = self.article("ready", "公開文章")
        later = self.article("later", "hold-back")
        self.article("draft", "private-only", "private")
        (self.root / "00-inbox/board/details/demo.md").write_text("board-only")
        (self.root / "private-config/confidential.txt").write_text("local-only")
        plan = self.call("setup-review")
        self.assertIsNone(self.gh.target)
        self.assertTrue(plan["plan"]["createFork"])
        self.assertEqual(self.apply(plan)["published"], 0)
        self.assertTrue(self.gh.enabled)
        self.assertIsNone(self.gh.draft)
        self.assertFalse((self.t.capa / "knowledge").exists())
        self.apply(plan, 400)
        self.assertNotIn("公開文章".encode(), b"".join(self.gh.site.values()))
        self.release(ready)
        blob = b"".join(self.gh.site.values())
        for value in [b"private-only", b"hold-back", b"raw-only", b"board-only", b"local-only"]:
            self.assertNotIn(value, blob)
        self.assertFalse(any(name.endswith(".md") for name in self.gh.site))
        self.assertIn("公開文章".encode(), blob)
        self.call("visibility", {"id": ready, "visibility": "private"})
        self.assertIn("公開文章".encode(), b"".join(self.gh.site.values()))
        self.release(ready)
        self.assertNotIn("knowledge/"+ready+"/index.html", self.gh.site)
        self.assertEqual(self.call("status")["published"], 0)
        self.assertEqual(self.t.actions.count("push"), 1)  # only the initial private skeleton
        self.assertFalse((self.t.capa / "knowledge").exists())
        self.assertFalse(self.setup_pages()["needsRefresh"])
        self.assertEqual(self.gh.dispatches, 3)

    def test_nonselected_edits_and_removals_retain_verified_files(self):
        self.setup_pages()
        a, b = self.article("a", "a1"), self.article("b", "b1")
        assets = self.root / a / "assets"
        assets.mkdir()
        (assets / "chart.png").write_bytes(b"image-one")
        self.release(a,b)
        self.article("a", "a2")
        (assets / "chart.png").write_bytes(b"image-two")
        self.call("visibility", {"id": b, "visibility": "private"})
        c = self.article("c", "c1")
        self.article("d","d1","private")
        e = self.article("e","e1")
        self.release(e)
        self.assertEqual({i["state"] for i in self.call("status")["items"]},
                         {"published", "private", "remove", "update", "add"})
        preview = self.call("preview", self.params(c))["path"]
        with urllib.request.urlopen(preview + a + "/index.html", timeout=4) as response:
            content = response.read().decode()
        self.assertIn("a1", content)
        self.assertNotIn("a2", content)
        self.release(c)
        self.assertIn(b"b1", self.gh.site["knowledge/"+b+"/index.html"])
        self.assertEqual(self.gh.site["knowledge/"+a+"/assets/chart.png"], b"image-one")
        self.release(a,b)
        self.assertNotIn("knowledge/"+b+"/index.html", self.gh.site)
        self.assertEqual(self.gh.site["knowledge/"+a+"/assets/chart.png"], b"image-two")
        (self.root / a / "note.md").unlink()
        self.assertTrue(any(item.get("deleted") for item in self.call("status")["items"]))
        self.release(a)
        self.assertNotIn("knowledge/"+a+"/assets/chart.png", self.gh.site)

    def test_failure_replay_stale_account_and_site(self):
        self.setup_pages()
        old = dict(self.gh.site)
        a = self.article("a","one")
        plan = self.call("review", self.params(a))
        self.article("a","two")
        self.apply(plan,400)
        self.apply(plan,400)
        plan = self.call("review", self.params(a))
        self.t.gh_login = "bob"
        self.apply(plan,400)
        self.t.gh_login = "alice"
        self.gh.outcome = "failure"
        self.release(a,expected=400)
        self.assertIsNone(self.gh.draft)
        self.assertEqual(self.gh.site, old)
        self.assertEqual(self.call("status")["published"], 0)
        self.gh.site[site.MANIFEST] = b"changed elsewhere"
        self.release(a, expected=400)
        self.assertEqual(self.gh.dispatches, 2)

    def test_nested_private_attachment_rejected(self):
        self.setup_pages()
        a = self.article("ready", "public")
        (self.root / a / "assets").mkdir()
        b = self.article("ready/assets/draft", "hidden", "private")
        (self.root / b / "assets").mkdir()
        (self.root / b / "assets/secret.png").write_bytes(b"private")
        self.call("preview", self.params(a), 400)
        self.call("review", self.params(a), 400)
        self.assertNotIn(b"secret.png", b"".join(self.gh.site.values()))

    def test_backup_cannot_cover_unreviewed_edit(self):
        self.article("a", "v1", "private")
        plan = self.call("backup-review")
        self.article("a", "v1", "private", content="v2")
        self.apply(plan, 400)
        self.assertEqual(self.t.actions.count("push"), 1)

    def test_restore_corrupt_snapshot_and_uppercase_photo(self):
        self.setup_pages()
        a = self.article("a", "a")
        (self.root / a / "assets").mkdir()
        (self.root / a / "assets/Photo.JPG").write_bytes(b"photo")
        self.release(a)
        (self.root / "private-config/published-site.zip").write_bytes(b"partial")
        self.call("status", expected=400)
        self.assertIsNotNone(self.call("backup-review"))
        self.assertEqual(self.setup_pages()["published"], 1)
        self.assertEqual(self.gh.site["knowledge/"+a+"/assets/Photo.JPG"], b"photo")

    def test_upgrade_legacy_deploys_online_copy_not_unpublished_edits(self):
        key = self.article("article", "article", content="original")
        lib = site.Library(self.root)
        old = dict(lib.local[key][0])
        del old["files"]
        old["notePath"] = key + "/note.md"
        self.gh.site = {
            site.MANIFEST: (site.PREFIX + json.dumps({"mode":"public", "items":[old]}) + ";").encode(),
            "knowledge/" + old["htmlPath"]: lib.local[key][1]["index.html"],
        }
        self.gh.target = {"id":17, "full_name":"alice/CapaRepo", "visibility":"public",
                          "source":{"full_name":delivery.UPSTREAM},
                          "default_branch":"main", "permissions":{"admin":True}}
        self.gh.pages = {"build_type":"legacy", "html_url":"https://alice.github.io/CapaRepo/"}
        self.article("article", "article", content="unreleased")
        before = self.gh.site.copy()
        self.apply(self.call("setup-review"), expected=400)
        self.assertEqual(self.gh.site, before)
        self.assertEqual(self.gh.pages["build_type"], "legacy")
        with patch.object(delivery, "UPSTREAM", "alice/CapaRepo"):
            result = self.setup_pages()
        self.assertEqual(result["items"][0]["state"], "update")
        self.assertNotIn(b"notePath", self.gh.site[site.MANIFEST])
        self.assertEqual(self.gh.site["knowledge/" + old["htmlPath"]], before["knowledge/" + old["htmlPath"]])
        self.assertEqual(self.gh.dispatches, 1)
        self.assertEqual(self.gh.pages["build_type"], "workflow")
        config_path = self.root / "private-config/publishing.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["enabled"] = False
        config_path.write_bytes(site.serialize(config))
        self.assertTrue(self.call("status")["needsRefresh"])
        self.call("review", self.params(key), expected=400)

    def test_workflow_accepts_site_and_rejects_raw_notes(self):
        import subprocess
        import sys
        import tempfile
        import textwrap

        key = self.article("view", "view")
        folder = self.root / key / "assets"
        folder.mkdir()
        (folder/"img.JPG").write_bytes(b"image")
        archive, _ = site.build(site.Library(self.root).local)
        source = (self.t.capa/delivery.WORKFLOW_PATH).read_text(encoding="utf-8")
        code = textwrap.dedent(source.split("python3 -I - <<'PY'\n", 1)[1].split("\n          PY", 1)[0])
        for valid in (True, False):
            with tempfile.TemporaryDirectory() as cwd:
                path = Path(cwd)/"site.zip"
                path.write_bytes(archive)
                if not valid:
                    with zipfile.ZipFile(path, "a") as z:
                        z.writestr("knowledge/" + key + "/note.md", "private")
                result = subprocess.run([sys.executable,"-I","-B","-c",code], cwd=cwd, capture_output=True)
                self.assertEqual(result.returncode == 0, valid, result.stderr)
                if valid:
                    self.assertEqual((Path(cwd)/"_site/knowledge"/key/"assets/img.JPG").read_bytes(), b"image")

    def test_private_backup_and_recheck(self):
        a = self.article("a","private-only","private")
        plan = self.call("backup-review")
        self.t.private = False
        self.apply(plan,400)
        self.assertEqual(self.t.actions.count("push"),1)
        self.t.private = True
        self.apply(self.call("backup-review"))
        self.assertIn("private-only", self.t.original("git","show","main:"+a+"/note.md",cwd=self.t.remote))
        self.assertIn("private-only", self.t.original("git","show","main:manifest.js",cwd=self.t.remote))
        self.assertIn("private-only", self.t.original("git","show","main:_index.md",cwd=self.t.remote))
        self.assertEqual(self.call("backup-review")["plan"]["changed"],0)
        self.assertEqual(self.gh.calls,[])
        self.assertFalse((self.t.capa / "knowledge").exists())

    def test_forbid_wrong_origin_board_and_unselected_private(self):
        self.t.call("publishing/setup-review", expected=403, origin=False)
        self.call("visibility", {"id":"00-inbox/board","visibility":"public"},400)
        a = self.article("a","private-only","private")
        self.call("preview",self.params(a),400)
        self.t.call("/knowrepo/private-config/bundles.json",expected=404)
        self.assertEqual(self.gh.calls,[])


if __name__ == "__main__":
    unittest.main()
