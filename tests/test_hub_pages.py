import http.client
import http.server
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

# KnowRepo 在另一個 Repo，這裡只需要一個介面相同的替身
SERVE = """
def handle_api(request, path):
    size = int(request.headers.get("Content-Length") or 0)
    request.send_json(200, {"call": f"{request.command} {path} {request.rfile.read(size).decode()}"})
"""
BOARD = "/knowrepo/00-inbox/board/"


def load_hub():
    spec = importlib.util.spec_from_file_location("hub_pages", SCRIPTS / "project-hub.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class HubPages(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.capa, self.know = self.root / "CapaRepo", self.root / "KnowRepo"
        page = "<!doctype html><html><body class='x'>{}</body></html>"
        write(self.capa / "knowledge" / "index.html", page.format("public home"))
        write(self.know / "index.html", page.format("private home"))
        write(self.know / "00-inbox/board/index.html", page.format("board"))
        write(self.know / "30-resources/a/index.html", page.format("article"))
        write(self.know / "shared/a.css", "body { color: red }")
        write(self.know / ".git/config", "token")
        write(self.know / "scripts/serve.py", SERVE)

    def serve(self, know=True):
        hub = load_hub()
        for name, value in (("CAPA_ROOT", self.capa), ("get_private_dir", lambda: self.know if know else None)):
            replaced = patch.object(hub.core, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), hub.HubHandler)
        self.port = server.server_port
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def request(self, path="/", method="GET", body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        self.addCleanup(conn.close)
        conn.request(method, path, body, headers)
        self.response = conn.getresponse()
        return self.response.status, self.response.read().decode("utf-8")

    def tabs(self, path):
        """回傳切換列的頁面，以及目前所在的頁面。"""
        status, text = self.request(path)
        self.assertEqual(status, 200)
        nav = re.search(r'<body[^>]*>.*?<nav id="siteNav"[^>]*>(.*?)</nav>', text, re.S)
        links = re.findall(r'<a href="([^"]+)"( aria-current=page)?>([^<]+)</a>', nav.group(1)) if nav else []
        return {title: href for href, _, title in links}, [title for _, current, title in links if current]

    def test_every_page_leads_to_the_others(self):
        self.serve()
        expected = {"掛載管理": "/", "知識庫": "/knowrepo/", "便簽板": BOARD}
        for path, current in (("/", "掛載管理"), ("/knowrepo/", "知識庫"), ("/knowrepo/30-resources/a/", "知識庫"),
                              (BOARD, "便簽板")):
            with self.subTest(path=path):
                self.assertEqual(self.tabs(path), (expected, [current]))
        self.assertIn("private home", self.request("/knowrepo/")[1])
        self.assertEqual(self.request("/knowledge/index.html")[0], 404)
        write(self.know / "private-config" / "publishing.json", "{}")
        self.assertEqual(self.request("/knowrepo/private-config/publishing.json")[0], 404)

    def test_both_entries_offer_setup_even_when_there_are_no_sites(self):
        self.serve(know=False)
        expected = {"掛載管理": "/", "知識庫": "/?enable=knowledge", "便簽板": "/?enable=board"}
        self.assertEqual(self.tabs("/"), (expected, ["掛載管理"]))
        for path, page in (("/knowrepo/", "knowledge"), (BOARD, "board")):
            self.assertEqual(self.request(path)[0], 302)
            self.assertEqual(self.response.getheader("Location"), "/?enable=" + page)
        self.assertEqual(self.request("/knowrepo/api/notes")[0], 404)
        shutil.rmtree(self.capa / "knowledge")
        self.assertEqual(self.tabs("/"), (expected, ["掛載管理"]))

    def test_a_knowrepo_without_a_board_or_pages(self):
        self.serve()
        shutil.rmtree(self.know / "00-inbox")
        self.assertEqual(self.tabs("/")[0], {"掛載管理": "/", "知識庫": "/knowrepo/", "便簽板": "/?enable=board"})
        (self.know / "index.html").unlink()
        self.assertEqual(self.tabs("/")[0], {"掛載管理": "/", "知識庫": "/?enable=knowledge", "便簽板": "/?enable=board"})

    def test_files(self):
        self.serve()
        self.assertEqual(self.request("/knowrepo/shared/a.css"), (200, "body { color: red }"))
        self.assertEqual(self.response.headers.get_content_type(), "text/css")
        self.assertEqual(self.response.headers["X-Frame-Options"], "SAMEORIGIN")
        for path, status, location in (
            ("/knowrepo", 302, "/knowrepo/"), ("/knowledge", 302, "/knowrepo/"), ("/knowledge/", 302, "/knowrepo/"), (BOARD[:-1], 302, BOARD),
            ("/knowrepo/.git/config", 404, None), ("/knowrepo/%2egit/config", 404, None),
            ("/knowrepo/shared/", 404, None), ("/knowrepo/../CapaRepo/knowledge/index.html", 403, None),
            ("/knowledge/%2e%2e/%2e%2e/KnowRepo/index.html", 404, None),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], status)
                self.assertEqual(self.response.headers["Location"], location)

    def test_file_types_do_not_depend_on_the_system(self):
        # Windows 的登錄檔常把 .js 改成 text/plain
        self.serve()
        write(self.know / "shared/a.js", "1")
        with patch("mimetypes.guess_type", return_value=("text/plain", None)):
            for path, kind in (("/knowrepo/", "text/html"), ("/knowrepo/shared/a.css", "text/css"),
                               ("/knowrepo/shared/a.js", "text/javascript")):
                self.assertEqual(self.request(path)[0], 200)
                self.assertEqual(self.response.headers["Content-Type"], f"{kind}; charset=utf-8")
            self.assertIn("便簽板", self.tabs("/knowrepo/")[0])

    def test_the_api_is_answered_by_knowrepo(self):
        self.serve()
        for method in ("GET", "POST", "PATCH"):
            body = None if method == "GET" else "{}"
            self.assertEqual(self.request("/knowrepo/api/notes?since=1", method, body),
                             (200, f'{{"call": "{method} /api/notes?since=1 {body or ""}"}}'))
        self.assertEqual(self.request("/api/unknown", "PATCH", "{}")[0], 404)

    def test_a_broken_api_says_why_and_recovers(self):
        self.serve()
        write(self.know / "scripts/serve.py", "raise ValueError('壞了')")
        status, text = self.request("/knowrepo/api/health")
        self.assertEqual((status, "壞了" in text), (500, True))
        self.assertEqual(self.request("/knowrepo/")[0], 200)
        write(self.know / "scripts/serve.py", SERVE)
        self.assertEqual(self.request("/knowrepo/api/health")[0], 200)

    def test_a_changed_api_is_used_right_away(self):
        self.serve()
        self.assertIn("call", self.request("/knowrepo/api/health")[1])
        write(self.know / "scripts/serve.py", SERVE.replace('"call"', '"changed"'))
        self.assertIn("changed", self.request("/knowrepo/api/health")[1])

    def test_other_sites_are_refused(self):
        self.serve()
        targets = (("GET", "/"), ("GET", "/knowrepo/"), ("GET", "/knowrepo/api/notes"), ("POST", "/api/unknown"),
                   ("POST", "/knowrepo/api/publish"), ("PATCH", "/knowrepo/api/notes/N001"))
        for headers in ({"Origin": "http://evil.example"}, {"Origin": "null"}, {"Origin": "http://127.0.0.1:1"},
                        {"Origin": f"http://localhost:{self.port}"},
                        {"Host": "evil.example"}, {"Host": f"evil.example:{self.port}"},
                        {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors"},
                        {"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "no-cors"}):
            for method, path in targets:
                with self.subTest(headers=headers, path=path):
                    self.assertEqual(self.request(path, method, None if method == "GET" else "{}", **headers)[0], 403)
        # The panel itself, and the .command that asks a running server to stop.
        for headers in ({"Origin": f"http://127.0.0.1:{self.port}"}, {}, {"Host": f"localhost:{self.port}"},
                        {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request("/api/unknown", "POST", "{}", **headers)[0], 404)
                self.assertEqual(self.request("/knowrepo/api/notes", "POST", "{}", **headers)[0], 200)
                self.assertEqual(self.request(**headers)[0], 200)

    def test_links_from_other_sites_open_pages_but_not_the_api(self):
        self.serve()
        link = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}
        for path in ("/", "/knowrepo/", BOARD):
            self.assertEqual(self.request(path, **link)[0], 200)
        for path in ("/api/unknown", "/knowrepo/api/publish-info"):
            self.assertEqual(self.request(path, **link)[0], 403)

    def test_fixed_headers_make_room_for_the_tabs(self):
        # 兩個頁面的固定頁首須為切換列留下空間
        name = re.search(r":root { (--[\w-]+): 40px; }", load_hub().SITE_NAV_STYLE).group(1)
        for path in ("scripts/project-hub.html", "templates/knowrepo/shared/reader.css"):
            text = (SCRIPTS.parent / path).read_text(encoding="utf-8")
            self.assertRegex(text, r"\.topbar \{\s+position: sticky;\s+top: var\(" + name + r", 0px\)", path)

    def test_linking_a_project_works_with_any_system_encoding(self):
        # Windows 的管線預設是 cp950 或 cp1252，印不出 ✓
        capa, project = self.root / "copy", self.root / "project"
        shutil.copytree(SCRIPTS, capa / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("docs", "bundles.json"):
            source = SCRIPTS.parent / name
            (shutil.copytree if source.is_dir() else shutil.copy)(source, capa / name)
        (capa / "skills").mkdir()
        (project / ".git" / "info").mkdir(parents=True)
        hub = load_hub()
        with patch.object(hub, "SETUP_SCRIPT", capa / "scripts/setup_links.py"), \
                patch.dict(os.environ, PYTHONIOENCODING="cp950"):
            self.assertIn("✓", hub.run_setup("link", str(project), ["default"]))
        self.assertTrue((project / ".capa").exists())

    def test_the_real_knowrepo_offers_the_api(self):
        hub = load_hub()
        private = hub.get_private_site()
        if not private or not (private / "scripts" / "serve.py").is_file():
            self.skipTest("這台電腦沒有 KnowRepo")
        self.assertTrue(callable(hub.load_private_api(private)))


class TempSite(unittest.TestCase):
    """用暫存的副本與埠執行真的程式，網址寫進檔案而不開瀏覽器。"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.capa, self.know = self.root / "CapaRepo", self.root / "KnowRepo"
        shutil.copytree(SCRIPTS, self.capa / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        write(self.know / "index.html", "<body>home")
        write(self.capa / "knowledge" / "index.html", "<body>public")
        write(self.capa / ".local.env", f'PRIVATE_REPO_DIR="{self.know}"\n')
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.opened = self.root / "opened.txt"
        recorder = self.root / "browser.py"
        write(recorder, f"import sys\nopen({str(self.opened)!r}, 'a').write(sys.argv[1] + '\\n')\n")
        self.env = {**os.environ, "CAPA_HUB_PORT": str(self.port), "PYTHONIOENCODING": "utf-8",
                    "BROWSER": f'"{sys.executable}" "{recorder}" %s'}

    def command(self, *args):
        return [sys.executable, "-B", str(self.capa / "scripts" / "project-hub.py"), *args]

    def run_command(self, *args):
        return subprocess.run(self.command(*args), env=self.env, capture_output=True, encoding="utf-8", timeout=20)

    def start(self, *args):
        proc = subprocess.Popen(self.command(*args), env=self.env, stdout=subprocess.DEVNULL)
        self.addCleanup(proc.wait, 10)
        self.addCleanup(proc.terminate)
        for _ in range(100):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", self.port)) == 0:
                    return proc
            time.sleep(0.05)
        self.fail("server did not start")

    def urls(self, count):
        for _ in range(300):  # Windows 的 CI 啟動較慢
            urls = self.opened.read_text().split() if self.opened.exists() else []
            if len(urls) >= count:
                break
            time.sleep(0.05)
        return [url.removeprefix(f"http://127.0.0.1:{self.port}") for url in urls]

    def request(self, method="GET", path="/", body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        self.addCleanup(conn.close)
        conn.request(method, path, body)
        response = conn.getresponse()
        return response.status, response.read().decode("utf-8")


class Command(TempSite):
    """等於雙擊 .command 或 .bat。"""

    def test_the_launcher_file(self):
        windows = sys.platform == "win32"
        name = "開啟專案掛載管理" + (".bat" if windows else ".command")
        shutil.copy(SCRIPTS.parent / name, self.capa / name)
        launch = [*(["cmd", "/c"] if windows else ["bash"]), str(self.capa / name)]
        options = {"env": self.env, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL}
        running = subprocess.Popen(launch, **options)
        self.addCleanup(running.wait, 15)
        self.addCleanup(running.terminate)
        self.assertEqual(self.urls(1), ["/"])
        self.assertIn('id="siteNav"', self.request()[1])
        self.request("POST", "/api/shutdown", "{}")
        self.assertEqual(running.wait(15), 0)
        # 失敗時只執行一次，並把原因留在畫面上
        write(self.capa / "scripts/project-hub.py", f"open({str(self.root / 'runs')!r}, 'a').write('x')\nraise SystemExit(1)\n")
        done = subprocess.run(launch, env=self.env, input="\n", capture_output=True, encoding="utf-8", errors="replace", timeout=20)
        self.assertEqual((self.root / "runs").read_text(), "x", done.stderr)

    @unittest.skipIf(sys.platform == "win32", "bash only")
    def test_launchers_use_whichever_python_is_new_enough(self):
        tools = self.root / "bin"
        tools.mkdir()
        for name in ("bash", "dirname"):
            (tools / name).symlink_to(shutil.which(name))
        good, old = f'exec "{sys.executable}" "$@"', "exit 1"
        launchers = [p for folder in (SCRIPTS.parent, SCRIPTS.parent / "templates/knowrepo") for p in folder.glob("*.command")]
        self.assertEqual(len(launchers), 3)
        for source in [*launchers, SCRIPTS / "setup-links.sh"]:
            folder = self.root / source.stem
            path = folder / source.name
            write(path, source.read_text(encoding="utf-8"))
            for name in ("web_service.py", "serve.py", "setup_links.py"):  # 只看有沒有用對的 Python 執行
                write(folder / "scripts" / name, "print('ran')")
                write(folder / name, "print('ran')")
            for installed, works in (({"python": good}, True), ({"python3": good}, True), ({"python3": old, "python": good}, True),
                                     ({"python3": old, "python": old}, False), ({}, False)):
                with self.subTest(path=source.name, installed=installed):
                    for name in ("python", "python3"):
                        (tools / name).unlink(missing_ok=True)
                        if name in installed:
                            write(tools / name, f"#!/bin/sh\n{installed[name]}\n")
                            (tools / name).chmod(0o755)
                    done = subprocess.run([str(tools / "bash"), str(path)], env={"PATH": str(tools)}, capture_output=True, encoding="utf-8")
                    self.assertEqual((done.returncode, done.stdout), (0, "ran\n") if works else (1, ""), done.stderr)
                    self.assertEqual("需要 Python 3.9 以上" in done.stderr, not works)

    def test_the_switch_is_hidden_on_a_custom_port(self):
        self.start("--no-browser")
        self.assertEqual(json.loads(self.request("GET", "/api/projects")[1])["autoStart"], {"supported": False})

    def test_windows_launchers_stay_open_on_errors(self):
        # 沒有 Windows 時至少確認寫法：只執行一次，出錯時停住
        for path in [*SCRIPTS.parent.glob("*.bat"), *SCRIPTS.parent.glob("templates/knowrepo/*.bat")]:
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertIn("(py python python3)", lines[4], path.name)
            self.assertEqual(sum("scripts\\" in line for line in lines), 1, path.name)
            self.assertEqual(lines[-1], "if errorlevel 1 pause", path.name)

    def test_another_page_keeps_the_running_server(self):
        first = self.start()
        self.assertEqual(self.urls(1), ["/"])
        self.assertEqual(self.run_command("--page", "knowledge").returncode, 0)
        self.assertIsNone(first.poll())
        self.assertEqual(self.urls(2), ["/", "/knowrepo/"])
        # 掛載管理的 .command 用來換上新版程式，照常重新啟動
        self.start("--no-browser")
        self.assertEqual(first.wait(10), 0)

    def test_an_old_server_without_the_page_is_replaced(self):
        class Old(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_error(404)

            def do_POST(self):
                self.send_response(200)
                self.end_headers()
                threading.Thread(target=self.server.shutdown).start()

            def log_message(self, *args):
                pass

        with http.server.ThreadingHTTPServer(("127.0.0.1", self.port), Old) as old:
            thread = threading.Thread(target=old.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            thread.start()
            threading.Thread(target=lambda: (thread.join(), old.socket.close()), daemon=True).start()
            self.start("--page", "knowledge")
            self.assertEqual(self.urls(1), ["/knowrepo/"])
            self.assertFalse(thread.is_alive())

    def test_moved_settings_are_explained(self):
        write(self.capa / ".local-projects.json", json.dumps({"projects": [{"name": "p", "path": str(self.root)}]}))
        self.start("--no-browser")
        self.assertIn("migrationNotice", self.request("GET", "/api/projects")[1])

    def test_waits_for_a_slow_start(self):
        # 由 launchd 代管時，第一個請求才會啟動服務，外接碟可能很慢
        def answer(listener):
            listener.accept()[0].close()  # 檢查埠的連線，沒有送資料
            conn = listener.accept()[0]
            time.sleep(2.5)
            conn.recv(1000)
            conn.sendall(b"HTTP/1.0 200 OK\r\n\r\nok")
            conn.close()

        with socket.create_server(("127.0.0.1", self.port)) as listener:
            threading.Thread(target=answer, args=(listener,), daemon=True).start()
            done = self.run_command("--page", "knowledge")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.urls(1), ["/knowrepo/"])

    def test_explains_why_it_cannot_open(self):
        class Other(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_error(404)

            def log_message(self, *args):
                pass

        with http.server.ThreadingHTTPServer(("127.0.0.1", self.port), Other) as other:
            threading.Thread(target=other.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
            self.assertIn("正被其他程式使用", self.run_command().stderr)
            other.shutdown()
        self.assertIn("PRIVATE_REPO_DIR", self.run_command("--page", "board").stderr)
        (self.capa / ".local.env").unlink()
        self.assertIn("PRIVATE_REPO_DIR", self.run_command("--page", "knowledge").stderr)
        self.assertFalse(self.opened.exists())


TEST_ROUTES = """    def do_POST(self):
        if self.path.startswith("/work"):
            with UPDATE_LOCK:
                time.sleep(float(self.path[5:]))
                self.send_json(200, {"version": "one", "at": time.time()})
            return
        if self.path == "/session":
            self.send_json(200, {"kept": "s" in INSPECT_SESSIONS})
            INSPECT_SESSIONS["s"] = {"createdAt": time.time(), "tmpDir": "none"}
            return
"""


class Update(TempSite):
    """改過程式後，重新整理就換成新版，不必重新啟動。"""

    def setUp(self):
        super().setUp()
        self.hub, self.core = self.capa / "scripts/project-hub.py", self.capa / "scripts/capa_core.py"
        self.change(self.hub, "    def do_POST(self):\n", TEST_ROUTES)
        self.running = self.start("--no-browser")

    def command(self, *args):
        # 和 .command 一樣不加 -B
        return [part for part in super().command(*args) if part != "-B"]

    def change(self, path, old, new):
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def post(self, path):
        return json.loads(self.request("POST", path, "{}")[1])

    def test_a_refresh_uses_the_changed_program(self):
        self.assertIn(">知識庫<", self.request()[1])
        self.change(self.hub, '"知識庫"', '"新的名稱"')
        self.assertIn(">新的名稱<", self.request()[1])
        self.change(self.core, "def get_private_dir() -> Path | None:\n", "def get_private_dir() -> Path | None:\n    return None\n")
        self.assertIn('href="/?enable=knowledge"', self.request()[1])
        self.assertIsNone(self.running.poll())

    def test_two_edits_in_the_same_second(self):
        for name in ("甲甲甲", "乙乙乙", "丙丙丙"):
            before = self.core.stat()
            text = self.core.read_text(encoding="utf-8").split("\nNAME = ")[0]
            self.core.write_text(f'{text}\nNAME = "{name}"\n', encoding="utf-8")
            if name == "甲甲甲":
                second = before.st_mtime_ns // 10**9 * 10**9
                self.change(self.hub, '"知識庫"', "core.NAME")
            second += 1000
            os.utime(self.core, ns=(second, second))
            self.assertIn(f">{name}<", self.request()[1])

    def test_a_broken_change_keeps_the_working_version(self):
        for broken, shown in (("raise ValueError('<壞了>')", "&lt;壞了&gt;"), ("raise SystemExit('離開')", "離開")):
            with self.subTest(broken=broken):
                self.change(self.core, "import json\n", f"import json\n{broken}\n")
                status, text = self.request()
                self.assertEqual((status, shown in text, ">知識庫<" in text), (200, True, True))
                self.assertEqual(self.post("/work0")["version"], "one")
                self.change(self.core, f"{broken}\n", "")
                self.assertNotIn('role="status"', self.request()[1])

    def test_a_change_that_fails_while_answering_says_why_and_recovers(self):
        for method in ("do_GET", "is_foreign_request"):
            with self.subTest(method=method):
                old = re.search(rf"    def {method}\(self\).*:\n", self.hub.read_text(encoding="utf-8")).group()
                self.change(self.hub, old, old + "        打錯的名稱\n")
                status, text = self.request()
                self.assertEqual((status, "打錯的名稱" in text), (500, True))
                self.change(self.hub, "        打錯的名稱\n", "")
                self.assertEqual(self.request()[0], 200)

    def test_an_older_program_can_come_and_go(self):
        latest = self.hub.read_text(encoding="utf-8")
        write(self.hub, "from http.server import SimpleHTTPRequestHandler as HubHandler\n")
        self.assertNotIn("siteNav", self.request()[1])
        write(self.hub, latest)
        self.assertIn("siteNav", self.request()[1])

    def test_running_work_is_neither_stopped_nor_repeated(self):
        replies = []
        work = threading.Thread(target=lambda: replies.append(self.post("/work1.5")))
        work.start()
        time.sleep(0.4)
        self.change(self.hub, '"version": "one"', '"version": "two"')
        started = time.time()
        self.assertEqual(self.request()[0], 200)
        self.assertLess(time.time() - started, 1)  # 開頁面不必等它
        after = self.post("/work0")  # 新舊兩版共用同一個鎖，要排在它後面
        work.join()
        self.assertEqual((replies[0]["version"], after["version"]), ("one", "two"))
        self.assertGreaterEqual(after["at"], replies[0]["at"])

    def test_a_running_import_is_kept(self):
        self.assertFalse(self.post("/session")["kept"])
        self.change(self.core, "import json\n", "import json\n1 / 0\n")  # 中間改壞過也一樣
        self.assertIn("ZeroDivisionError", self.request()[1])
        self.change(self.core, "1 / 0\n", "")
        self.change(self.hub, '"知識庫"', '"新的名稱"')
        self.assertTrue(self.post("/session")["kept"])

    def test_connections_opened_before_the_change_use_the_new_version(self):
        # Chrome 開頁面時會多開一條，等到要讀資料才送出請求
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as early:
            time.sleep(0.2)
            self.change(self.hub, '"知識庫"', '"新的名稱"')
            self.request()
            early.sendall(f"GET / HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode())
            reply = b"".join(iter(lambda: early.recv(65536), b""))
        self.assertIn(">新的名稱<", reply.decode("utf-8"))

    def test_a_changed_server_asks_for_a_restart(self):
        self.change(self.capa / "scripts/live_server.py", "FIXED = ", "ADDED = 1\nFIXED = ")
        self.assertIn("重新啟動", self.request()[1])
        self.change(self.hub, "from live_server import ", "from live_server import ADDED, ")  # 一起更新
        self.assertIn("重新啟動", self.request()[1])

    @unittest.skipIf(sys.platform == "win32", "chmod cannot hide a file there")
    def test_a_file_that_was_briefly_unreadable_is_tried_again(self):
        self.change(self.hub, '"知識庫"', '"新的名稱"')
        self.core.chmod(0)
        self.assertIn("PermissionError", self.request()[1])
        self.core.chmod(0o644)
        self.assertIn(">新的名稱<", self.request()[1])


if __name__ == "__main__":
    unittest.main()
