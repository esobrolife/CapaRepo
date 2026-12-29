import http.client
import http.server
import importlib.util
import os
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

# 知識庫在另一個 Repo，這裡只需要一個介面相同的替身
KNOWLEDGE = """
import os
from http.server import BaseHTTPRequestHandler
PORT = int(os.environ.get("KNOWLEDGE_PORT", "8765"))
def is_port_open(port): return False
class KnowledgeHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"knowledge")
"""


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def request(port, method="GET", path="/", body=None, timeout=15, **headers):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, path, body, headers)
        response = conn.getresponse()
        return response.status, response.read().decode("utf-8")
    finally:
        conn.close()


@unittest.skipIf(sys.platform == "win32", "launchd only")
class HubServer(unittest.TestCase):
    def serve(self, idle_seconds, handler=None):
        web = load(SCRIPTS / "web_service.py", "web_service")
        handler = handler or load(SCRIPTS / "project-hub.py", "hub_for_web").HubHandler
        listener = socket.create_server(("127.0.0.1", 0))
        self.port = listener.getsockname()[1]
        server = self.server = web.OnDemandServer(listener, handler, idle_seconds)
        self.thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def test_other_sites_are_refused(self):
        self.serve(60)
        local = f"127.0.0.1:{self.port}"
        for headers in ({"Origin": "http://evil.example"}, {"Origin": "null"}, {"Origin": "http://127.0.0.1:1"},
                        {"Host": "evil.example"}, {"Host": f"evil.example:{self.port}"},
                        {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors"},
                        {"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "no-cors"}):
            with self.subTest(headers=headers):
                self.assertEqual(request(self.port, "POST", "/api/unknown", "{}", **headers)[0], 403)
                self.assertEqual(request(self.port, **headers)[0], 403)
        # The panel itself, and the .command that asks a running server to stop.
        for headers in ({"Origin": f"http://{local}"}, {}, {"Host": f"localhost:{self.port}"},
                        {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors"}):
            with self.subTest(headers=headers):
                self.assertEqual(request(self.port, "POST", "/api/unknown", "{}", **headers)[0], 404)
                self.assertEqual(request(self.port, **headers)[0], 200)
        # Following a link from another site opens the page.
        link = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}
        self.assertEqual(request(self.port, **link)[0], 200)

    def test_other_sites_cannot_embed_the_api(self):
        self.serve(60)
        frame = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe"}
        self.assertEqual(request(self.port, path="/api/unknown", **frame)[0], 403)

    def test_stops_only_after_being_idle(self):
        self.serve(0.6)
        for _ in range(5):
            time.sleep(0.25)
            self.assertEqual(request(self.port)[0], 200)
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())


    def test_running_requests_are_finished_before_stopping(self):
        class Slow(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                time.sleep(1)
                self.send_response(200)
                self.end_headers()

        self.serve(0.2, Slow)
        self.assertEqual(request(self.port)[0], 200)
        reply = []
        client = threading.Thread(target=lambda: reply.append(request(self.port)[0]))
        client.start()
        time.sleep(0.1)
        self.server.shutdown()
        self.server.finish_active(5)
        client.join(1)
        self.assertEqual(reply, [200])

    def test_real_servers_offer_what_the_launcher_needs(self):
        web = load(SCRIPTS / "web_service.py", "web_service")
        for name, (_, handler, _) in web.SERVICES.items():
            if web.server_script(name):  # 沒有 KnowRepo 時只查掛載管理
                module = load(web.server_script(name), f"real_{name}")
                for needed in (handler, "PORT", "is_port_open", "stop_existing_server"):
                    self.assertTrue(hasattr(module, needed), f"{name}: {needed}")

    def test_only_this_computer_can_connect(self):
        web = load(SCRIPTS / "web_service.py", "web_service")
        plist = web.build_plist("hub", 8766)
        self.assertEqual(plist["Sockets"]["web"], {"SockNodeName": "127.0.0.1", "SockServiceName": "8766"})
        self.assertEqual(plist["EnvironmentVariables"]["PATH"], os.environ["PATH"])


@unittest.skipUnless(sys.platform == "darwin", "launchd only")
class Launchd(unittest.TestCase):
    """用真的 launchd 走一遍，標籤、埠與檔案都是暫時的。"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.capa, know = self.root / "CapaRepo", self.root / "KnowRepo"
        shutil.copytree(SCRIPTS, self.capa / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        (know / "scripts").mkdir(parents=True)
        self.knowledge = know / "scripts" / "serve.py"
        self.knowledge.write_text(KNOWLEDGE, encoding="utf-8")
        (self.capa / ".local.env").write_text(f'PRIVATE_REPO_DIR="{know}"\n', encoding="utf-8")
        self.hub_port, self.know_port = free_port(), free_port()
        env = patch.dict(os.environ, CAPA_HUB_PORT=str(self.hub_port), KNOWLEDGE_PORT=str(self.know_port))
        env.start()
        self.addCleanup(env.stop)
        sys.modules.pop("capa_core", None)
        self.addCleanup(sys.modules.pop, "capa_core", None)
        with patch.object(sys, "path", [str(self.capa / "scripts"), *sys.path]):
            self.web = load(self.capa / "scripts" / "web_service.py", "web_service_copy")
        self.web.AGENTS_DIR = self.root / "agents"
        self.web.LOG_DIR = self.root / "logs"
        self.web.LABEL_PREFIX = f"test.caparepo.{os.getpid()}."
        self.addCleanup(self.web.uninstall)

    def runs(self, name):
        out = self.web.launchctl("print", f"{self.web.DOMAIN}/{self.web.label(name)}").stdout
        return int(next(line.split("=")[1] for line in out.splitlines() if line.strip().startswith("runs =")))

    def start_command(self):
        """等於雙擊 .command，只是不開瀏覽器。"""
        hub = subprocess.Popen(
            [sys.executable, "-B", str(self.capa / "scripts" / "project-hub.py"), "--no-browser"],
            stdout=subprocess.DEVNULL,
        )
        self.addCleanup(hub.wait)
        self.addCleanup(hub.kill)
        for _ in range(60):
            try:
                request(self.hub_port)
                return hub
            except ConnectionRefusedError:
                time.sleep(0.05)
        self.fail(f"the .command did not start, exit code {hub.poll()}")

    def stop_knowledge(self):
        self.web.launchctl("kill", "KILL", f"{self.web.DOMAIN}/{self.web.label('knowledge')}")
        time.sleep(0.3)

    def test_failures_are_explained_in_the_page(self):
        self.assertEqual(self.web.install(), 0)
        core = self.capa / "scripts" / "capa_core.py"
        original = core.read_text(encoding="utf-8")
        for path, text in ((core, "raise ValueError('壞了')"),
                           (self.knowledge, KNOWLEDGE.replace("KnowledgeHandler", "Renamed"))):
            with self.subTest(path=path.name):
                self.stop_knowledge()
                path.write_text(text, encoding="utf-8")
                # 瀏覽器會先開一條沒送資料的連線
                with socket.create_connection(("127.0.0.1", self.know_port)):
                    time.sleep(0.2)
                    self.assertEqual(request(self.know_port, timeout=10)[0], 500)
                core.write_text(original, encoding="utf-8")
                self.knowledge.write_text(KNOWLEDGE, encoding="utf-8")
                self.assertEqual(request(self.know_port), (200, "knowledge"))

    def test_install_takes_over_a_running_command(self):
        running = self.start_command()
        self.assertEqual(self.web.install(), 0)
        self.assertEqual(running.wait(5), 0)
        self.assertEqual(request(self.hub_port)[0], 200)

    def test_a_broken_program_keeps_what_was_installed(self):
        self.assertEqual(self.web.install(), 0)
        for broken in ("project-hub.py", "capa_core.py"):
            with self.subTest(broken=broken):
                (self.capa / "scripts" / broken).write_text("def broken(:", encoding="utf-8")
                sys.modules.pop("capa_core", None)
                self.assertEqual(self.web.install(), 1)
                self.assertEqual(len(list(self.web.AGENTS_DIR.iterdir())), 2)
                self.assertEqual(request(self.know_port), (200, "knowledge"))

    def test_a_restart_lets_running_work_finish(self):
        done = self.root / "done"
        self.knowledge.write_text(KNOWLEDGE.replace("    def do_GET(self):", f"""    def do_POST(self):
        import subprocess, threading
        threading.Timer(0.2, self.server.shutdown).start()
        subprocess.run(["sh", "-c", f"sleep {{self.path[1:]}}; touch '{done}'"])
        self.send_response(200)
        self.end_headers()
    def do_GET(self):"""), encoding="utf-8")
        self.assertEqual(self.web.install(), 0)
        self.assertEqual(request(self.know_port, "POST", "/1")[0], 200)
        done.unlink()
        # 太久的不等，但已經開始的子程序要做完
        with self.assertRaises(http.client.RemoteDisconnected):
            request(self.know_port, "POST", "/7")
        time.sleep(3)
        self.assertTrue(done.exists())

    def test_pages_open_without_the_command_files(self):
        self.assertEqual(self.web.install(), 0)
        self.assertEqual(request(self.know_port), (200, "knowledge"))
        self.assertIn("<html", request(self.hub_port)[1])

        # .command 會先要求舊服務停止再開網頁，停掉之後網址仍然要能開
        self.assertEqual(request(self.hub_port, "POST", "/api/shutdown", "{}")[0], 200)
        self.assertIn("<html", request(self.hub_port)[1])

        # 程式壞掉時說出原因，修好後直接恢復
        self.stop_knowledge()
        self.knowledge.write_text("raise ValueError('壞了')", encoding="utf-8")
        status, text = request(self.know_port)
        self.assertEqual((status, "壞了" in text), (500, True))
        self.knowledge.write_text(KNOWLEDGE, encoding="utf-8")
        self.assertEqual(request(self.know_port), (200, "knowledge"))

        # 外接碟不在時安靜等待，不反覆重啟，接回來就恢復
        self.stop_knowledge()
        self.capa.rename(self.root / "unplugged")
        with self.assertRaises(socket.timeout):
            request(self.know_port, timeout=2)
        before = self.runs("knowledge")
        time.sleep(3)
        self.assertEqual(self.runs("knowledge"), before)
        (self.root / "unplugged").rename(self.capa)
        self.assertEqual(request(self.know_port), (200, "knowledge"))

        self.assertEqual(self.web.install(), 0)
        self.assertEqual(self.web.uninstall(), 0)
        self.assertEqual(list(self.web.AGENTS_DIR.iterdir()), [])
        for port in (self.hub_port, self.know_port):
            with self.assertRaises(ConnectionRefusedError):
                request(port)

    def test_a_server_that_cannot_start_is_not_left_installed(self):
        (self.capa / "scripts" / "project-hub.html").unlink()
        with socket.create_server(("127.0.0.1", self.know_port)):
            self.knowledge.write_text(KNOWLEDGE.replace("return False", "return True") +
                                      "\ndef stop_existing_server(port): pass\n", encoding="utf-8")
            self.assertEqual(self.web.install(), 1)
        self.assertEqual([p for p in self.web.AGENTS_DIR.glob("*")], [])


if __name__ == "__main__":
    unittest.main()
