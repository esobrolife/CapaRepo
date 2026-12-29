"""Real loopback panel + Git with a disposable remote. No GitHub writes or credentials."""
import http.client
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("setup_hub", ROOT / "scripts/project-hub.py")
hub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hub)
manager = hub.knowrepo_manager
core = hub.core


class KnowRepo(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.capa = base / "工作區" / "CapaRepo"
        self.know = self.capa.parent / "KnowRepo"
        self.remote = base / "github.git"
        self.capa.mkdir(parents=True)
        for folder in ["templates", ".github/workflows", "skills/eso-knowledge-author"]:
            shutil.copytree(ROOT / folder, self.capa / folder)
        for name in ["bundles.json"]:
            shutil.copy2(ROOT / name, self.capa / name)
        self.env = self.capa / ".local.env"
        self.env.write_text("# keep\nOTHER=keep\n", encoding="utf-8")
        self.gh_login, self.private, self.remote_id = "alice", True, 42
        self.actions = []
        self.original = manager.run
        which = shutil.which
        # Reject every unhandled GitHub call. Always route network Git commands to the local fixture.
        for mock in [
            patch.object(core, "CAPA_ROOT", self.capa),
            patch.dict(os.environ, {"GIT_CONFIG_GLOBAL":os.devnull, "GIT_CONFIG_NOSYSTEM":"1",
                                    "HOME":str(base), "USERPROFILE":str(base)}),
            patch.object(manager, "run", self.command),
            patch.object(manager, "PLANS", {}),
            patch.object(manager, "LOGIN", {}),
            patch.object(shutil, "which", lambda name, *a, **kw: "gh" if name == "gh" else which(name,*a,**kw)),
        ]:
            mock.start()
            self.addCleanup(mock.stop)
        server = ThreadingHTTPServer(("127.0.0.1", 0), hub.HubHandler)
        self.port = server.server_port
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval":0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def command(self, *args, **kw):
        if args[0] == "gh":
            if args[1] == "api":
                if args[-1] == "user":
                    if not self.gh_login:
                        raise ValueError("offline")
                    return json.dumps({"login": self.gh_login})
                self.assertTrue(args[-1].startswith("repos/"))
                if not self.remote.exists() and kw.get("missing"):
                    return None
                return json.dumps({"id":self.remote_id, "private":self.private,
                                   "visibility":"private" if self.private else "public",
                                   "full_name":args[-1][6:]})
            self.assertEqual(args[1:], ("repo","create","alice/KnowRepo","--private"))
            self.actions.append("create")
            self.assertFalse(self.remote.exists())
            return self.original("git","init","-q","--bare","-b","main",str(self.remote))
        if args[0] == "git" and args[1] == "-c" and "credential.helper=" in args:
            cmd = args[5:]
            self.assertIn(cmd[0], {"clone","push","ls-remote"})
            self.actions.append(cmd[0])
            if cmd[0] == "clone":
                self.assertEqual(cmd[2], "https://github.com/alice/KnowRepo.git")
            return self.original("git","-c",f"url.{self.remote.as_uri()}.insteadOf=https://github.com/alice/KnowRepo.git",*cmd,**kw)
        if args[0] == "git":
            self.assertNotIn(args[1], ("push", "clone", "ls-remote", "fetch"))
        return self.original(*args,**kw)

    def call(self, action, data=None, expected=200, origin=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            headers = {"Content-Type":"application/json"}
            if origin:
                headers["Origin"] = f"http://127.0.0.1:{self.port}"
            if action.startswith("/"):
                conn.request("GET", action, headers=headers)
            else:
                conn.request("POST", ("/api/" if action.startswith("publishing/") else "/api/knowrepo/")+action, json.dumps(data or {}), headers)
            res=conn.getresponse()
            raw=res.read().decode()
            self.assertEqual(res.status, expected, raw[:220])
            return json.loads(raw) if "json" in res.getheader("Content-Type","") else raw
        finally:
            conn.close()

    def review(self, action="create", **args):
        return self.call("review", {"action":action,"name":"KnowRepo",**args})["confirmation"]

    def apply(self, token, expected=200):
        return self.call("apply", {"confirmation":token}, expected=expected)

    def create(self):
        self.apply(self.review())
        self.assertEqual(core.get_private_dir(),self.know)

    def test_create_new_library_and_open_board(self):
        (self.capa/"templates/knowrepo/secret.txt").write_text("not part of template")
        self.assertFalse((self.capa / "knowledge").exists())
        (self.capa/".local-projects.json").write_text(json.dumps({"projects":[{"path":str(self.capa)}]}))
        backup=self.capa/".local-projects.json.migrated"
        backup.write_text("keep previous backup")
        token = self.review()
        self.assertFalse(self.remote.exists())
        self.apply(token)
        self.apply(token,400)
        self.assertEqual(self.actions,["create","push","ls-remote"])
        self.assertIn("OTHER=keep",self.env.read_text(encoding="utf-8"))
        self.assertEqual(core.get_private_dir(),self.know)
        self.assertEqual(self.call("status")["visibility"],"private")
        self.assertEqual(self.call("status")["remote"],"alice/KnowRepo")
        self.assertTrue(self.call("/knowrepo/api/health")["ok"])
        self.assertEqual(self.call("/knowrepo/api/notes")["notes"],[])
        self.assertIn("便簽板",self.call("/knowrepo/00-inbox/board/"))
        self.assertIn("KnowRepo",self.call("/"))
        self.assertIn("setupKnowRepo",self.call("/knowrepo-setup.js"))
        self.assertIn('"items": []',self.call("/knowrepo/manifest.js"))
        self.assertFalse((self.capa / "knowledge").exists())
        self.assertEqual(core.read_projects()[0]["path"],str(self.capa))
        remote_files=self.original("git","ls-tree","-r","--name-only","main",cwd=self.remote)
        for private in [".local.env","secret.txt","SKILL.md","codex-plugins.json","note.md"]:
            self.assertNotIn(private,remote_files)
        projects=self.original("git","show","main:private-config/managed-projects.json",cwd=self.remote)
        self.assertEqual(json.loads(projects),{"projects":[]})
        self.assertTrue((self.know/"private-skills").is_dir())
        self.assertEqual(self.original("git","rev-parse","HEAD",cwd=self.know),
                         self.original("git","rev-parse","main",cwd=self.remote))
        self.assertEqual(backup.read_text(),"keep previous backup")
        self.assertTrue((self.capa/".local-projects.json.migrated.1").exists())

    def test_initial_index_works_with_a_non_utf8_default(self):
        # The isolated child does not inherit the panel's UTF-8 mode. Simulate
        # a legacy default while allowing the command to set its own encoding.
        def legacy_default(*args, **kwargs):
            if args[0] == sys.executable and not any(a.startswith("utf8") for a in args[1:]):
                args = (sys.executable, "-X", "utf8=0", *args[1:])
            return self.command(*args, **kwargs)

        with patch.dict(os.environ, {"LC_ALL": "C"}), patch.object(manager, "run", legacy_default):
            self.create()
        self.assertIn("知識庫索引", (self.know / "_index.md").read_text(encoding="utf-8"))
        self.assertEqual(self.call("/knowrepo/api/notes")["notes"], [])

    def test_restore_and_reconnect_offline(self):
        self.create()
        self.original(sys.executable,"-B","scripts/notes.py","add","--title","Knowledge",cwd=self.know)
        self.original("git","add","00-inbox",cwd=self.know)
        self.original("git","-c","user.name=Test","-c","user.email=test@example.invalid","commit","-m","note",cwd=self.know)
        self.original("git","push",str(self.remote),"main",cwd=self.know)
        old=self.know.with_name("Other machine")
        self.know.rename(old)
        self.env.unlink()
        self.actions.clear()
        self.apply(self.review("restore"))
        self.assertEqual(self.actions,["clone"])
        self.assertEqual(self.call("/knowrepo/api/notes")["notes"][0]["title"],"Knowledge")
        self.gh_login = None
        self.apply(self.review("connect",path=str(old)))
        self.assertEqual(core.get_private_dir(),old)
        self.assertTrue(self.know.is_dir())
        self.assertEqual(self.call("/knowrepo/api/health")["ok"],True)
        self.assertEqual(self.actions,["clone"])

    def test_foreign_or_stale_confirmation(self):
        self.call("review",{"action":"create","name":"KnowRepo"},expected=403,origin=False)
        self.call("apply",expected=400)
        self.call("review",{"action":"create","name":"../outside"},expected=400)
        token=self.review()
        self.gh_login="bob"
        self.apply(token,400)
        token=self.review()
        self.env.write_text("UNRELATED=edited\n")
        self.apply(token,400)
        self.assertFalse(self.know.exists())
        self.assertFalse(self.remote.exists())
        self.assertEqual(self.env.read_text(),"UNRELATED=edited\n")

    def test_local_collision_and_wrong_folder(self):
        token=self.review()
        self.know.mkdir()
        (self.know/"keep").touch()
        self.apply(token,400)
        for action in ["connect","create","restore"]:
            self.call("review",{"action":action,"path":str(self.know),"name":"KnowRepo"},expected=400)
        self.assertTrue((self.know/"keep").exists())
        self.assertFalse(self.remote.exists())

    def test_refuse_public_or_changed_remote(self):
        self.create()
        self.know.rename(self.know.with_name("Original"))
        self.env.unlink()
        self.actions.clear()
        self.call("review",{"action":"create","name":"KnowRepo"},expected=400)
        token=self.review("restore")
        self.remote_id+=1
        self.apply(token,400)
        self.private=False
        self.call("review",{"action":"restore","name":"KnowRepo"},expected=400)
        self.assertEqual(self.actions,[])
        self.assertFalse(self.env.exists())
        self.assertFalse(self.know.exists())

    def test_creation_checks_private_before_push(self):
        self.private=False
        self.apply(self.review(),400)
        self.assertEqual(self.actions,["create"])
        self.assertFalse(self.know.exists())
        self.assertIsNone(core.get_private_dir())

    def test_web_login(self):
        self.gh_login=None
        proc=Mock(stderr=io.BytesIO(b"One-time code (test-only) copied to clipboard\n"))
        proc.poll.return_value=None
        opened=threading.Event()
        with patch.object(manager.subprocess,"Popen",return_value=proc) as launch, \
                patch.object(manager.webbrowser,"open_new_tab",side_effect=lambda url:opened.set()) as browser:
            self.assertFalse(self.call("status")["account"])
            self.assertEqual(self.call("login"), {"ok":True,"waiting":True})
            self.assertTrue(opened.wait(2))
            browser.assert_called_once_with("https://github.com/login/device")
            self.assertIn("--clipboard",launch.call_args[0][0])
            self.assertIn("--web",launch.call_args[0][0])
            self.assertTrue(self.call("login-status")["waiting"])
            proc.poll.return_value=proc.returncode=0
            self.gh_login="alice"
            self.assertEqual(self.call("login-status")["account"],"alice")
            proc.stderr=io.BytesIO(b"Failed to copy one-time code to clipboard\n")
            self.call("login",expected=400)
            self.assertEqual(browser.call_count,1)

    def test_failed_push(self):
        with patch.object(manager,"git_remote",side_effect=ValueError("push failed")):
            self.assertIn("alice/KnowRepo",self.apply(self.review(),400)["error"])
        self.assertTrue(self.remote.exists())
        self.assertIsNone(core.get_private_dir())

    def test_incomplete_template_never_creates_remote(self):
        (self.capa/"templates/knowrepo/scripts/serve.py").unlink()
        self.apply(self.review(),400)
        self.assertFalse(self.remote.exists())
        self.assertIsNone(core.get_private_dir())

    def test_missing_component_cannot_replace_connection(self):
        self.create()
        self.env.unlink()
        for name in ["scripts/notes_store.py","00-inbox/board/index.html","private-config","private-skills"]:
            with self.subTest(name=name):
                path=self.know/name
                saved=path.with_suffix(".saved")
                path.rename(saved)
                if saved.is_dir():
                    path.touch()
                self.call("review",{"action":"connect","path":str(self.know)},expected=400)
                self.assertFalse(self.env.exists())
                path.unlink(missing_ok=True)
                saved.rename(path)

    def test_same_path_different_library_needs_another_confirmation(self):
        self.create()
        self.env.unlink()
        token = self.review("connect", path=str(self.know))
        old = self.know.with_name("saved")
        self.know.rename(old)
        shutil.copytree(old, self.know)
        self.apply(token, 400)
        self.assertFalse(self.env.exists())
        self.apply(self.review("connect", path=str(self.know)))
        self.assertEqual(core.get_private_dir(), self.know)

    def test_template_owns_reader_and_not_articles(self):
        self.assertFalse((ROOT / "knowledge").exists())
        self.assertFalse(list((ROOT / "templates/knowrepo").rglob("note.md")))
        panel = self.call("/knowrepo-setup.js")
        guide = (ROOT / "README.md").read_text(encoding="utf-8")
        for choice in ("建立全新 KnowRepo", "從 GitHub 還原", "連接本機 KnowRepo", "稍後再說"):
            self.assertIn(choice, panel)
            self.assertIn(choice, guide)
        self.assertNotRegex(guide, r"(?i)prompt\s*[AB]\b|幫我在.{0,40}同層建立.{0,60}KnowRepo")
        self.create()
        self.assertIn("發布變更", self.call("/knowrepo/"))
        self.assertNotIn("同步公開區", self.call("/knowrepo/"))
        for name in manager.READER:
            self.assertEqual((self.know / name).read_bytes(), (ROOT / "templates/knowrepo" / name).read_bytes())


if __name__ == "__main__":
    unittest.main()
