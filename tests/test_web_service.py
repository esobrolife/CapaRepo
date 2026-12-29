import http.client
import http.server
import importlib.util
import json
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
COMMAND = "開啟專案掛載管理.command"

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
class OnDemand(unittest.TestCase):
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

    def test_launchd_settings(self):
        web = load(SCRIPTS / "web_service.py", "web_service")
        plist = web.build_plist(8766)
        self.assertEqual(plist["Sockets"]["web"], {"SockNodeName": "127.0.0.1", "SockServiceName": "8766"})
        self.assertEqual(plist["EnvironmentVariables"]["PATH"], os.environ["PATH"])
        self.assertEqual(plist["ProcessType"], "Interactive")
        # 改名會讓已經裝好的服務沒有人能移除
        self.assertEqual(plist["Label"], "com.caparepo.hub")

    def test_another_port_never_touches_the_installed_service(self):
        web = load(SCRIPTS / "web_service.py", "web_service")
        for port, called in (("9999", "window"), ("", "install" if sys.platform == "darwin" else "window")):
            with self.subTest(port=port), patch.dict(os.environ, CAPA_HUB_PORT=port), \
                    patch.object(web, "start_in_window", side_effect=SystemExit("window")), \
                    patch.object(web, "open_page", side_effect=SystemExit("install")):
                with self.assertRaises(SystemExit) as done:
                    web.main(["open"])
                self.assertEqual(done.exception.code, called)


@unittest.skipUnless(sys.platform == "darwin", "launchd only")
class Launchd(unittest.TestCase):
    """用真的 launchd 走一遍，標籤、埠與檔案都是暫時的。"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.capa = self.root / "CapaRepo"
        shutil.copytree(SCRIPTS, self.capa / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(SCRIPTS.parent / COMMAND, self.capa / COMMAND)
        self.hub = self.capa / "scripts" / "project-hub.py"
        self.port = free_port()
        # 直接改副本裡的設定，從哪個入口執行都不會碰到真的服務
        self.replace(self.hub, '"CAPA_HUB_PORT", "8766"', f'"CAPA_HUB_PORT", "{self.port}"')
        service = self.capa / "scripts" / "web_service.py"
        self.replace(service, 'LABEL = "com.caparepo.hub"', f'LABEL = "test.caparepo.{os.getpid()}"')
        for name, folder in (("AGENTS_DIR", "agents"), ("OFF_DIR", "off"), ("LOG_DIR", "logs")):
            self.replace(service, f"\n{name} = Path.home()", f"\n{name} = Path({str(self.root / folder)!r})  # ")
        # .command 要用執行測試的這個 Python
        python = self.root / "bin" / "python3"
        python.parent.mkdir()
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
        python.chmod(0o755)
        self.opened, recorder = self.root / "opened", self.root / "browser.py"
        recorder.write_text(f"import sys\nopen({str(self.opened)!r}, 'a').write(sys.argv[1] + '\\n')\n", encoding="utf-8")
        env = patch.dict(os.environ, PATH=f"{python.parent}:{os.environ['PATH']}", PYTHONIOENCODING="utf-8",
                         BROWSER=f'"{sys.executable}" "{recorder}" %s')
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CAPA_HUB_PORT", None)
        sys.modules.pop("capa_core", None)
        self.addCleanup(sys.modules.pop, "capa_core", None)
        with patch.object(sys, "path", [str(self.capa / "scripts"), *sys.path]):
            self.web = load(service, "web_service_copy")
        self.addCleanup(self.web.uninstall)

    def replace(self, path, old, new):
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count(old), 1, old)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def runs(self):
        out = self.web.launchctl("print", f"{self.web.DOMAIN}/{self.web.LABEL}").stdout
        return int(next(line.split("=")[1] for line in out.splitlines() if line.strip().startswith("runs =")))

    def opens(self):
        status, text = request(self.port)
        self.assertEqual((status, "<html" in text), (200, True))

    def start_command(self):
        """等於雙擊 .command，只是不開瀏覽器。"""
        hub = subprocess.Popen(
            [sys.executable, "-B", str(self.hub), "--no-browser"],
            stdout=subprocess.DEVNULL,
        )
        self.addCleanup(hub.wait)
        self.addCleanup(hub.kill)
        for _ in range(60):
            try:
                request(self.port)
                return hub
            except ConnectionRefusedError:
                time.sleep(0.05)
        self.fail(f"the .command did not start, exit code {hub.poll()}")

    def double_click(self):
        """執行真的 .command，瀏覽器換成記錄網址。"""
        self.opened.unlink(missing_ok=True)
        proc = subprocess.Popen(
            ["bash", str(self.capa / COMMAND)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        for _ in range(1000):
            if self.opened.exists() and self.opened.read_text().endswith("\n"):
                self.assertEqual(self.opened.read_text(), f"http://127.0.0.1:{self.port}/\n")
                return proc
            if proc.poll() not in (None, 0):
                break
            time.sleep(0.05)
        proc.kill()
        self.fail(f"no page was opened: {proc.stdout.read()}")

    def auto_start(self):
        return json.loads(request(self.port, path="/api/projects")[1])["autoStart"]

    def switch(self, on):
        """等於在頁面上按開關，要換成由 macOS 代管時等它換好。"""
        status, text = request(self.port, "POST", "/api/auto-start", json.dumps({"on": on}),
                               **{"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"})
        self.assertEqual(status, 200, text)
        state = json.loads(text)["autoStart"]
        deadline = time.monotonic() + 60
        while state["switching"] and time.monotonic() < deadline:
            time.sleep(0.2)
            try:
                state = self.auto_start()
            except (OSError, http.client.HTTPException, ValueError):
                pass
        return state

    def reboot(self):
        """登出再登入：載入的服務都消失，只有 LaunchAgents 裡的會再載入。"""
        self.web.stop()
        for plist in self.web.AGENTS_DIR.glob("*.plist"):
            self.assertEqual(self.web.launchctl("bootstrap", self.web.DOMAIN, str(plist)).returncode, 0)

    def test_the_switch_decides_what_happens_after_a_reboot(self):
        self.double_click()
        self.assertEqual(self.auto_start(), {"supported": True, "on": True, "switching": False, "error": ""})
        self.reboot()
        self.opens()

        # 關掉後開著的頁面照常能用，也能再打開
        runs = self.runs()
        for on in (False, True, False):
            self.assertEqual(self.switch(on)["on"], on)
            self.opens()
        self.assertEqual(self.runs(), runs)
        self.assertEqual(request(self.port, "POST", "/api/shutdown", "{}")[0], 200)
        self.opens()

        # 重新開機後不會啟動，再雙擊能用，而且記得是關的
        self.reboot()
        with self.assertRaises(ConnectionRefusedError):
            request(self.port)
        for _ in range(2):
            self.assertEqual(self.double_click().wait(10), 0)
            self.assertFalse(self.auto_start()["on"])
        self.reboot()
        with self.assertRaises(ConnectionRefusedError):
            request(self.port)

        self.double_click()
        self.assertTrue(self.switch(True)["on"])
        self.reboot()
        self.opens()
        self.assertEqual(list(self.web.OFF_DIR.iterdir()), [])

        # 直接下指令安裝就是要自動啟動，完全移除後不留下設定
        self.switch(False)
        self.assertEqual(self.web.install(), 0)
        self.assertTrue(self.auto_start()["on"])
        self.switch(False)
        self.assertEqual(self.web.uninstall(), 0)
        self.assertEqual([*self.web.AGENTS_DIR.iterdir(), *self.web.OFF_DIR.iterdir()], [])

    def test_a_failed_install_keeps_the_switch_off(self):
        self.double_click()
        self.switch(False)
        self.reboot()
        port = free_port()
        with patch.dict(os.environ, CAPA_HUB_PORT=str(port)), socket.create_server(("127.0.0.1", port)):
            self.assertIn("正被其他程式使用", self.web.try_install(self.web.wants_auto_start())[1])
        self.assertFalse(self.web.wants_auto_start())

    def test_the_switch_works_from_the_window_too(self):
        service = self.capa / "scripts" / "web_service.py"
        broken = "    raise PermissionError(1, 'Operation not permitted')\n    listener = launchd_listener()\n"
        self.replace(service, "    listener = launchd_listener()\n", broken)
        window = self.double_click()
        state = self.auto_start()
        self.assertEqual((state["on"], "檔案與檔案夾" in state["error"]), (False, True))
        # 還沒排除就再試一次，頁面要繼續能用
        state = self.switch(True)
        self.assertEqual((state["on"], state["switching"], "檔案與檔案夾" in state["error"]), (False, False, True))
        self.assertIsNone(window.poll())
        self.opens()

        self.replace(service, broken, "    listener = launchd_listener()\n")
        self.assertEqual(self.switch(True), {"supported": True, "on": True, "switching": False, "error": ""})
        self.assertEqual(window.wait(10), 0)
        self.opens()

    def test_other_sites_cannot_use_the_switch(self):
        self.assertEqual(self.web.install(), 0)
        for headers in ({"Origin": "http://example.com", "Content-Type": "application/json"}, {"Content-Type": "application/json"}):
            self.assertEqual(request(self.port, "POST", "/api/auto-start", '{"on": false}', **headers)[0], 403)
        self.assertTrue(self.auto_start()["on"])

    def test_one_double_click_installs_and_opens_the_page(self):
        first = self.double_click()
        self.assertEqual(first.wait(10), 0)
        self.assertTrue(self.web.is_installed(self.port))
        self.opens()

        # 已經裝好就只重新啟動，不重裝。每次重裝都可能跳出「已加入背景項目」的通知
        installed = self.web.plist_path().stat().st_mtime_ns
        runs = self.runs()
        self.assertEqual(self.double_click().wait(10), 0)
        self.assertEqual(self.web.plist_path().stat().st_mtime_ns, installed)
        self.assertGreater(self.runs(), runs)

        # 搬過資料夾後再雙擊一次就恢復
        moved = self.root / "Moved"
        self.capa.rename(moved)
        self.capa = moved
        self.assertEqual(self.double_click().wait(10), 0)
        self.assertIn(str(moved), self.web.plist_path().read_text(encoding="utf-8"))
        self.opens()

    def test_a_double_click_still_works_when_it_cannot_install(self):
        # launchd 啟動的程式開不了網頁，例如 macOS 不讓它讀這個磁碟
        service = self.capa / "scripts" / "web_service.py"
        text = service.read_text(encoding="utf-8")
        service.write_text(text.replace("    listener = launchd_listener()\n", """    listener = launchd_listener()
    answer_with_error(listener, "沒有權限")
    sys.exit(1)
"""), encoding="utf-8")
        window = self.double_click()
        self.assertFalse(self.web.plist_path().exists())
        self.assertIsNone(window.poll())
        self.opens()
        window.kill()
        self.assertIn("沒有設定成功", window.stdout.read())

    def test_a_denied_folder_is_reported_without_a_long_wait(self):
        service = self.capa / "scripts" / "web_service.py"
        text = service.read_text(encoding="utf-8")
        service.write_text(text.replace("    listener = launchd_listener()\n", """    raise PermissionError(1, "Operation not permitted")
""", 1), encoding="utf-8")
        started = time.monotonic()
        window = self.double_click()
        self.assertLess(time.monotonic() - started, 20)
        self.opens()
        window.kill()
        self.assertIn("檔案與檔案夾", window.stdout.read())

    def test_a_slow_first_start_is_waited_for(self):
        # 例如授權視窗還沒按，或外接碟第一次讀取很慢
        service = self.capa / "scripts" / "web_service.py"
        text = service.read_text(encoding="utf-8")
        service.write_text(text.replace("    listener = launchd_listener()\n", "    time.sleep(8)\n    listener = launchd_listener()\n", 1), encoding="utf-8")
        self.assertEqual(self.web.install(), 0)
        self.opens()

    def test_installing_again_lets_running_work_finish(self):
        text = self.hub.read_text(encoding="utf-8")
        self.hub.write_text(text.replace("    def do_POST(self):", """    def do_POST(self):
        if self.path == "/work":
            time.sleep(2)
            self.send_json(200, {})
            return""", 1), encoding="utf-8")
        self.assertEqual(self.web.install(), 0)
        reply = []
        client = threading.Thread(target=lambda: reply.append(request(self.port, "POST", "/work")[0]))
        client.start()
        time.sleep(0.5)
        self.assertEqual(self.web.install(), 0)
        client.join(5)
        self.assertEqual(reply, [200])

    def stop(self):
        self.web.launchctl("kill", "KILL", f"{self.web.DOMAIN}/{self.web.LABEL}")
        time.sleep(0.3)

    def test_failures_are_explained_in_the_page(self):
        self.assertEqual(self.web.install(), 0)
        core = self.capa / "scripts" / "capa_core.py"
        renamed = self.hub.read_text(encoding="utf-8").replace("HubHandler", "Renamed")
        for path, broken, reason in ((core, "raise ValueError('壞了')", "壞了"), (self.hub, renamed, "HubHandler")):
            with self.subTest(path=path.name):
                original = path.read_text(encoding="utf-8")
                self.stop()
                path.write_text(broken, encoding="utf-8")
                # 瀏覽器會先開一條沒送資料的連線
                with socket.create_connection(("127.0.0.1", self.port)):
                    time.sleep(0.2)
                    status, text = request(self.port, timeout=10)
                self.assertEqual((status, reason in text), (500, True))
                # 修好後直接恢復
                path.write_text(original, encoding="utf-8")
                self.opens()

    def test_install_takes_over_a_running_command(self):
        running = self.start_command()
        self.assertEqual(self.web.install(), 0)
        self.assertEqual(running.wait(5), 0)
        self.opens()

    def test_a_broken_program_keeps_what_was_installed(self):
        self.assertEqual(self.web.install(), 0)
        for path in (self.hub, self.capa / "scripts" / "capa_core.py"):
            with self.subTest(broken=path.name):
                original = path.read_text(encoding="utf-8")
                path.write_text("def broken(:", encoding="utf-8")
                sys.modules.pop("capa_core", None)
                self.assertEqual(self.web.install(), 1)
                self.assertTrue(self.web.plist_path().exists())
                path.write_text(original, encoding="utf-8")
                self.opens()

    def test_a_restart_lets_running_work_finish(self):
        done = self.root / "done"
        text = self.hub.read_text(encoding="utf-8")
        self.hub.write_text(text.replace("    def do_POST(self):", f"""    def do_POST(self):
        if self.path.startswith("/work"):
            threading.Timer(0.2, self.server.shutdown).start()
            subprocess.run(["sh", "-c", f"sleep {{self.path[5:]}}; touch '{done}'"])
            self.send_json(200, {{}})
            return""", 1), encoding="utf-8")
        self.assertEqual(self.web.install(), 0)
        self.assertEqual(request(self.port, "POST", "/work1")[0], 200)
        done.unlink()
        # 太久的不等，但已經開始的子程序要做完
        with self.assertRaises(http.client.RemoteDisconnected):
            request(self.port, "POST", "/work7")
        time.sleep(3)
        self.assertTrue(done.exists())

    def test_the_page_opens_without_the_command_file(self):
        self.assertEqual(self.web.install(), 0)
        self.opens()

        # .command 會先要求舊服務停止再開網頁，停掉之後網址仍然要能開
        self.assertEqual(request(self.port, "POST", "/api/shutdown", "{}")[0], 200)
        self.opens()

        # 改過程式後重新整理就是新版，不必重新啟動
        before = self.runs()
        text = self.hub.read_text(encoding="utf-8")
        self.hub.write_text(text.replace("PRIVATE_URL = ", "raise ValueError('改過了')\nPRIVATE_URL = ", 1), encoding="utf-8")
        self.assertIn("改過了", request(self.port)[1])
        self.hub.write_text(text, encoding="utf-8")
        self.assertNotIn("改過了", request(self.port)[1])
        self.assertEqual(self.runs(), before)

        # 外接碟不在時安靜等待，不反覆重啟，接回來就恢復
        self.stop()
        self.capa.rename(self.root / "unplugged")
        with self.assertRaises(socket.timeout):
            request(self.port, timeout=2)
        before = self.runs()
        time.sleep(3)
        self.assertEqual(self.runs(), before)
        (self.root / "unplugged").rename(self.capa)
        self.opens()

        self.assertEqual(self.web.install(), 0)
        self.assertEqual(self.web.uninstall(), 0)
        self.assertEqual(list(self.web.AGENTS_DIR.iterdir()), [])
        with self.assertRaises(ConnectionRefusedError):
            request(self.port)

    def test_a_server_that_cannot_start_is_not_left_installed(self):
        page = self.capa / "scripts" / "project-hub.html"
        page.rename(page.with_suffix(".off"))
        self.assertEqual(self.web.install(), 1)
        self.assertFalse(self.web.plist_path().exists())
        page.with_suffix(".off").rename(page)
        self.port = free_port()
        with patch.dict(os.environ, CAPA_HUB_PORT=str(self.port)), socket.create_server(("127.0.0.1", self.port)):
            self.assertEqual(self.web.install(), 1)
            self.assertFalse(self.web.plist_path().exists())


if __name__ == "__main__":
    unittest.main()
