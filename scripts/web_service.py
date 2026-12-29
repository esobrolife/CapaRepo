#!/usr/bin/env python3
"""
讓管理面板、知識庫與便簽板開網址就能用，只要雙擊過一次 .command（僅 macOS）：
- open 由 .command 執行，還沒裝就先裝好再開網頁，裝不上時改在視窗裡啟動
- 頁面上的「開機後自動啟動」只決定下次登入要不要載入，關掉時正在用的服務不受影響
- 裝好後由 launchd 佔住埠，有人連線才啟動伺服器，閒置一段時間自動結束
- 伺服器本身仍是 project-hub.py，這裡只負責啟動

用法：python3 scripts/web_service.py open | install | uninstall
"""

from __future__ import annotations

import ctypes
import importlib.util
import os
import plistlib
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from live_server import LiveServer

AGENTS_DIR = Path.home() / "Library" / "LaunchAgents"
OFF_DIR = Path.home() / "Library" / "Application Support" / "CapaRepo"  # 關閉自動啟動時設定檔放這裡，登入時不會載入
LOG_DIR = Path.home() / "Library" / "Logs" / "CapaRepo"
DOMAIN = f"gui/{os.getuid()}" if sys.platform == "darwin" else ""
LABEL = "com.caparepo.hub"
SOCKET_NAME = "web"
IDLE_SECONDS = 30 * 60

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


def load_hub():
    spec = importlib.util.spec_from_file_location("project_hub", SCRIPT_DIR / "project-hub.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OnDemandServer(LiveServer):
    """接手已經在聽的 socket，閒置後自己結束。"""

    by_launchd = True

    def __init__(self, listener: socket.socket, handler=None, idle_seconds: float = IDLE_SECONDS):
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


def run() -> None:
    listener = launchd_listener()
    try:
        server = OnDemandServer(listener)
    except (Exception, SystemExit) as exc:
        traceback.print_exc()
        answer_with_error(listener, f"{type(exc).__name__}: {exc}")
        sys.exit(1)
    with server:
        # 重新安裝時 launchd 會送 SIGTERM，和一般結束一樣先把處理中的請求做完
        signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown, daemon=True).start())
        server.serve_forever()
        server.finish_active(5)


def plist_path(auto: bool = True) -> Path:
    return (AGENTS_DIR if auto else OFF_DIR) / f"{LABEL}.plist"


def wants_auto_start() -> bool:
    """沒有在頁面上關掉過就是要。"""
    return plist_path(True).exists() or not plist_path(False).exists()


def set_auto_start(auto: bool, port: int) -> None:
    """只搬設定檔。已經載入的服務會用到登出為止，所以開著的頁面不受影響。"""
    plist_path(auto).parent.mkdir(parents=True, exist_ok=True)
    plist_path(auto).write_bytes(plistlib.dumps(build_plist(port)))
    plist_path(not auto).unlink(missing_ok=True)


def log_path() -> Path:
    return LOG_DIR / "hub.log"


def launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def find_python() -> str:
    """和 .command 相同的規則。用 PATH 上的名稱，Homebrew 升級換版本後路徑仍然有效。"""
    for name in ("python3", "python"):
        path = shutil.which(name)
        check = [path, "-c", "import sys; sys.exit(sys.version_info < (3, 9))"]
        if path and subprocess.run(check, capture_output=True).returncode == 0:
            return path
    return sys.executable


def stop() -> None:
    launchctl("bootout", f"{DOMAIN}/{LABEL}")
    for _ in range(100):
        # bootout 會先回來才真的停，太早重裝會失敗。處理中的請求最多等 5 秒
        if launchctl("print", f"{DOMAIN}/{LABEL}").returncode:
            break
        time.sleep(0.1)


def remove() -> bool:
    """停止並移除服務，回傳原本是否裝著。"""
    installed = plist_path(True).exists() or plist_path(False).exists()
    stop()
    plist_path(True).unlink(missing_ok=True)
    plist_path(False).unlink(missing_ok=True)
    return installed


def build_plist(port: int) -> dict:
    return {
        "Label": LABEL,
        "ProgramArguments": [find_python(), "-B", "-c", BOOT, str(Path(__file__).resolve()), "run", "hub"],
        "Sockets": {SOCKET_NAME: {"SockNodeName": "127.0.0.1", "SockServiceName": str(port)}},
        # launchd 的 PATH 很短，少了它會找不到 gh、claude、codex、agy
        "EnvironmentVariables": {k: os.environ[k] for k in ("PATH", "CODEX_HOME") if os.environ.get(k)},
        "StandardErrorPath": str(log_path()),
        "ThrottleInterval": 1,
        # 沒指定時 launchd 會限制 CPU 與磁碟速度，電腦忙碌時開頁面要等十幾秒
        "ProcessType": "Interactive",
        # 重新啟動時不要砍掉執行到一半的 git push 或 plugin 安裝
        "AbandonProcessGroup": True,
    }


def wait_until_ready(url: str, seconds: float = 60) -> str:
    """開一次頁面，成功時回傳空字串，否則回傳原因。"""
    # 第一次讀外接碟或文件資料夾時 macOS 可能跳出授權視窗，留時間給使用者按
    deadline = time.monotonic() + seconds
    while True:
        try:
            with urllib.request.urlopen(url, timeout=3):
                return ""
        except OSError as exc:
            if "Operation not permitted" in log_path().read_text(encoding="utf-8", errors="replace"):
                return "macOS 不讓 Python 讀取這個資料夾，請到「系統設定 → 隱私權與安全性 → 檔案與檔案夾」允許後再試一次"
            if not isinstance(getattr(exc, "reason", exc), socket.timeout) or time.monotonic() > deadline:
                return f"{exc}，詳見 {log_path()}"


def install_hub(auto: bool) -> tuple[str, str]:
    """裝好並實際開一次頁面，回傳網址與錯誤訊息，成功時錯誤為空字串。"""
    hub = load_hub()
    port = hub.PORT
    url = f"http://127.0.0.1:{port}/"
    stop()
    if hub.is_port_open(port):
        hub.stop_existing_server(port)
    if hub.is_port_open(port):
        error = f"port {port} 正被其他程式使用"
    else:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_path().write_text("", encoding="utf-8")
        set_auto_start(auto, port)
        done = launchctl("bootstrap", DOMAIN, str(plist_path(auto)))
        error = (done.stderr.strip() or f"launchctl 結束代碼 {done.returncode}") if done.returncode else wait_until_ready(url)
    if error:
        stop()
        plist_path(True).unlink(missing_ok=True)  # 關閉的那份留著，才記得使用者的選擇
    return url, error


def try_install(auto: bool) -> tuple[str, str]:
    try:
        return install_hub(auto)
    except Exception as exc:
        return "", f"{type(exc).__name__}: {exc}"


def install() -> int:
    url, error = try_install(True)
    if error:
        print(f"✗ 沒有裝上：{error}", file=sys.stderr)
        return 1
    print(f"✓ 之後直接開 {url} 即可，重新開機後也一樣。其他頁面從最上方的切換列進入。")
    return 0


def uninstall() -> int:
    if remove():
        print("✓ 已移除。再雙擊「開啟專案掛載管理」會重新裝上，只想開這一次請執行 python3 scripts/project-hub.py。")
    else:
        print("沒有裝過，不需要移除。")
    return 0


def is_installed(port: int) -> bool:
    """裝著而且設定和現在相同。搬過資料夾或 PATH 變了都要重裝。"""
    try:
        same = plistlib.loads(plist_path(wants_auto_start()).read_bytes()) == build_plist(port)
    except Exception:
        return False  # 沒裝過，或檔案壞了
    return same and launchctl("print", f"{DOMAIN}/{LABEL}").returncode == 0


def wait_for_port(hub, seconds: float = 40) -> None:
    """launchd 用過的埠要等系統釋放，一般程式才能接手。被別的程式佔住時不等。"""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not hub.is_port_open(hub.PORT):
        try:
            HTTPServer(("127.0.0.1", hub.PORT), BaseHTTPRequestHandler).server_close()
            return
        except OSError:
            time.sleep(0.5)


def start_in_window(*args: str) -> None:
    """已經裝好時會重新啟動並開網頁，沒裝時就在這個視窗裡執行。"""
    sys.stdout.flush()
    os.execv(sys.executable, [sys.executable, str(SCRIPT_DIR / "project-hub.py"), *args])


def open_page() -> int:
    hub = load_hub()
    if is_installed(hub.PORT):
        start_in_window()
    auto = wants_auto_start()
    print("正在設定，讓這個網址能直接開…", flush=True)
    url, error = try_install(auto)
    if not error:
        later = "重新開機後也一樣" if auto else "重新開機後要再雙擊一次，因為頁面上的「開機後自動啟動」是關閉的"
        print(f"✓ 之後直接開 {url} 即可，{later}。這個視窗可以關掉。")
        webbrowser.open(url)
        return 0
    print(f"✗ 沒有設定成功：{error}\n  這次先在這個視窗裡執行，關掉視窗就會停止。", file=sys.stderr, flush=True)
    wait_for_port(hub)
    start_in_window(f"--auto-start-error={error}")
    return 0


def main(argv: list[str]) -> int:
    if argv == ["open"]:
        # 指定其他埠多半是臨時或測試用，不能動到已經裝好的服務
        if sys.platform != "darwin" or os.environ.get("CAPA_HUB_PORT"):
            start_in_window()
        return open_page()
    if sys.platform != "darwin":
        sys.exit("僅支援 macOS，其他系統請使用 .bat 或直接執行 project-hub.py。")
    if argv == ["install"]:
        return install()
    if argv == ["uninstall"]:
        return uninstall()
    if argv == ["run", "hub"]:
        run()
        return 0
    sys.exit("用法：python3 scripts/web_service.py open | install | uninstall")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
