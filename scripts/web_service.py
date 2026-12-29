#!/usr/bin/env python3
"""
讓掛載管理與知識庫／便簽板開網址就能用，不必先執行 .command（僅 macOS）：
- install 一次後，由 launchd 佔住兩個埠，有人連線才啟動對應的伺服器
- 閒置一段時間自動結束，下次開啟會載入最新程式
- 伺服器本身仍是 project-hub.py 與 KnowRepo 的 serve.py，這裡只負責啟動

用法：python3 scripts/web_service.py install | uninstall
"""

from __future__ import annotations

import ctypes
import importlib.util
import os
import plistlib
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

AGENTS_DIR = Path.home() / "Library" / "LaunchAgents"
LOG_DIR = Path.home() / "Library" / "Logs" / "CapaRepo"
DOMAIN = f"gui/{os.getuid()}" if sys.platform == "darwin" else ""
LABEL_PREFIX = "com.caparepo."
SOCKET_NAME = "web"
IDLE_SECONDS = 30 * 60
SERVICES = {
    "hub": ("掛載管理", "HubHandler", ("/",)),
    "knowledge": ("知識庫與便簽板", "KnowledgeHandler", ("/", "/00-inbox/board/")),
}

# 有連線在等時，launchd 會不停重啟結束的程式。外接碟還沒掛上就等它，其他錯誤先停一下再結束
BOOT = """
import os, runpy, sys, time, traceback
sys.argv = sys.argv[1:]
if not os.path.exists(sys.argv[0]):
    print("waiting for", sys.argv[0], file=sys.stderr, flush=True)
while not os.path.exists(sys.argv[0]):
    time.sleep(2)
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
except Exception:
    traceback.print_exc()
    time.sleep(10)
"""


def server_script(name: str) -> Path | None:
    """回傳伺服器程式的位置。沒有設定 KnowRepo 時沒有知識庫。"""
    if name == "hub":
        return SCRIPT_DIR / "project-hub.py"
    # 用到才載入，它壞掉時 run 才來得及把原因顯示在網頁上
    import capa_core as core

    private = core.get_private_dir()
    script = private / "scripts" / "serve.py" if private else None
    return script if script and script.is_file() else None


def load_server(name: str):
    script = server_script(name)
    if not script:
        raise FileNotFoundError(f"找不到 {name} 的伺服器程式，請確認 .local.env 的 PRIVATE_REPO_DIR")
    spec = importlib.util.spec_from_file_location(f"capa_web_{name}", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OnDemandServer(ThreadingHTTPServer):
    """接手已經在聽的 socket，閒置後自己結束。"""

    def __init__(self, listener: socket.socket, handler, idle_seconds: float = IDLE_SECONDS):
        super().__init__(listener.getsockname()[:2], handler, bind_and_activate=False)
        self.socket.close()
        self.socket = listener
        self.server_name, self.server_port = self.server_address
        self.idle_seconds = idle_seconds
        self.last_used = time.monotonic()
        self.active = 0
        self.active_lock = threading.Lock()

    def process_request(self, request, client_address):
        with self.active_lock:
            self.active += 1
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self.active_lock:
                self.active -= 1
                self.last_used = time.monotonic()

    def finish_active(self, seconds: float) -> None:
        """結束前等處理中的請求回覆完，超過時間就不等，免得沒關的視窗擋住重新啟動。"""
        deadline = time.monotonic() + seconds
        while self.active and time.monotonic() < deadline:
            time.sleep(0.02)

    def service_actions(self):
        if not self.active and time.monotonic() - self.last_used > self.idle_seconds:
            # shutdown 會等 serve_forever 結束，在同一條執行緒呼叫會卡死
            threading.Thread(target=self.shutdown, daemon=True).start()


def launchd_listener() -> socket.socket:
    lib = ctypes.CDLL(None)
    fds = ctypes.POINTER(ctypes.c_int)()
    count = ctypes.c_size_t()
    code = lib.launch_activate_socket(SOCKET_NAME.encode(), ctypes.byref(fds), ctypes.byref(count))
    if code or not count.value:
        raise RuntimeError("run 只能由 launchd 啟動，請改用 install")
    listener = socket.socket(fileno=fds[0])
    lib.free(fds)
    return listener


def answer_with_error(listener: socket.socket, message: str) -> None:
    """回覆等待中的那個請求就結束，修好後重新整理即可。"""

    class ErrorHandler(BaseHTTPRequestHandler):
        timeout = 2  # 瀏覽器會先開沒送資料的連線，不能一直等它

        def do_GET(self):
            raw = f"無法啟動服務：{message}\n".encode("utf-8")
            self.send_response(500)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_POST = do_PATCH = do_GET

    with OnDemandServer(listener, ErrorHandler) as server:
        server.daemon_threads = False  # 結束前等回覆送完
        server.handle_request()


def run(name: str) -> None:
    listener = launchd_listener()
    try:
        module = load_server(name)
        handler = getattr(module, SERVICES[name][1])
        if name == "hub":
            module.core.migrate_all_local_configs_if_needed()
    except Exception as exc:
        traceback.print_exc()
        answer_with_error(listener, f"{type(exc).__name__}: {exc}")
        sys.exit(1)
    with OnDemandServer(listener, handler) as server:
        server.serve_forever()
        server.finish_active(5)


def label(name: str) -> str:
    return LABEL_PREFIX + name


def plist_path(name: str) -> Path:
    return AGENTS_DIR / f"{label(name)}.plist"


def launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def remove(name: str) -> bool:
    """停止並移除一個服務，回傳原本是否裝著。"""
    installed = plist_path(name).exists()
    launchctl("bootout", f"{DOMAIN}/{label(name)}")
    for _ in range(50):
        # bootout 會先回來才真的停，太早重裝會失敗
        if launchctl("print", f"{DOMAIN}/{label(name)}").returncode:
            break
        time.sleep(0.1)
    plist_path(name).unlink(missing_ok=True)
    return installed


def build_plist(name: str, port: int) -> dict:
    return {
        "Label": label(name),
        # 用 PATH 上的 python3，Homebrew 升級換版本後路徑仍然有效
        "ProgramArguments": [
            shutil.which("python3") or sys.executable, "-B", "-c", BOOT, str(Path(__file__).resolve()), "run", name,
        ],
        "Sockets": {SOCKET_NAME: {"SockNodeName": "127.0.0.1", "SockServiceName": str(port)}},
        # launchd 的 PATH 很短，少了它會找不到 gh、claude、codex、agy
        "EnvironmentVariables": {k: os.environ[k] for k in ("PATH", "CODEX_HOME") if os.environ.get(k)},
        "StandardErrorPath": str(LOG_DIR / f"{name}.log"),
        "ThrottleInterval": 1,
        # 重新啟動時不要砍掉執行到一半的 git push 或 plugin 安裝
        "AbandonProcessGroup": True,
    }


def install_one(name: str) -> str:
    """裝好並實際開一次頁面，回傳錯誤訊息，成功時為空字串。"""
    module = load_server(name)
    port = module.PORT
    remove(name)
    if module.is_port_open(port):
        module.stop_existing_server(port)
    if module.is_port_open(port):
        return f"port {port} 正被其他程式使用"

    AGENTS_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = LOG_DIR / f"{name}.log"
    log.write_text("", encoding="utf-8")
    plist_path(name).write_bytes(plistlib.dumps(build_plist(name, port)))
    done = launchctl("bootstrap", DOMAIN, str(plist_path(name)))
    error = done.stderr.strip() if done.returncode else ""
    if not error:
        try:
            # 第一次讀外接碟時 macOS 可能跳出授權視窗，留時間給使用者按
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=60):
                pass
        except OSError as exc:
            error = f"{exc}，詳見 {log}"
            if "Operation not permitted" in log.read_text(encoding="utf-8", errors="replace"):
                error = "macOS 不讓 python3 讀取這個磁碟，請到「系統設定 → 隱私權與安全性 → 檔案與檔案夾」允許後重裝"
    if error:
        remove(name)
        return error
    for path in SERVICES[name][2]:
        print(f"   http://127.0.0.1:{port}{path}")
    return ""


def install() -> int:
    failed = False
    for name, (title, _, _) in SERVICES.items():
        try:
            if not server_script(name):
                remove(name)
                print(f"－ {title}：沒有設定 KnowRepo，略過")
                continue
            print(title)
            error = install_one(name)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        if error:
            failed = True
            print(f"✗ {title}沒有裝上：{error}", file=sys.stderr)
    if not failed:
        print("✓ 之後直接開上面的網址即可，重新開機後也一樣。")
    return int(failed)


def uninstall() -> int:
    removed = [SERVICES[name][0] for name in SERVICES if remove(name)]
    if removed:
        # launchd 用過的埠要等系統釋放，一般程式才能接手
        print(f"✓ 已移除：{'、'.join(removed)}。剛用過的話，約 30 秒後 .command 才能啟動。")
    else:
        print("沒有裝過，不需要移除。")
    return 0


def main(argv: list[str]) -> int:
    if sys.platform != "darwin":
        sys.exit("僅支援 macOS，其他系統請使用 .bat 或直接執行 project-hub.py。")
    if argv == ["install"]:
        return install()
    if argv == ["uninstall"]:
        return uninstall()
    if len(argv) == 2 and argv[0] == "run" and argv[1] in SERVICES:
        run(argv[1])
        return 0
    sys.exit("用法：python3 scripts/web_service.py install | uninstall")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
