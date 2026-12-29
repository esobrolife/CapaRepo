"""
讓管理面板改過程式後不必重新啟動（零外部依賴，macOS / Windows / Linux）：
- 每個請求進來時檢查 scripts/ 的程式有沒有改過，有就載入新版，載入失敗則繼續用原本的版本
- 處理中的請求由原本的版本做完，新舊兩版共用同一組鎖
- 這個檔案本身不會被換掉，檢查寫在這裡，新版出錯時才救得回來
"""

from __future__ import annotations

import importlib
import importlib.util
import socket
import sys
import threading
import traceback
from http.server import ThreadingHTTPServer
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
FIXED = ("live_server.py", "web_service.py")  # 要重新啟動才會換的程式
LOCK_TYPES = (type(threading.Lock()), type(threading.RLock()))

# .pyc 只比對到秒，同一秒內改兩次會載入前一次的內容
sys.dont_write_bytecode = True


def scripts_state(folder: Path) -> dict[str, tuple[int, int]]:
    """資料夾裡每個程式檔的修改時間與大小，用來判斷有沒有改過。"""
    state = {}
    for path in folder.glob("*.py"):
        try:
            info = path.stat()
        except OSError:
            continue  # 剛好被刪掉或換掉
        state[path.name] = (info.st_mtime_ns, info.st_size)
    return state


def loaded_modules() -> dict:
    """目前載入的面板程式，不含固定不換的。"""
    modules = {}
    for name, module in list(sys.modules.items()):
        file = getattr(module, "__file__", None)
        if name != "__main__" and file and Path(file).name not in FIXED and Path(file).resolve().parent == SCRIPT_DIR:
            modules[name] = module
    return modules


def load_handler():
    """載入最新的 project-hub.py 與它用到的模組。失敗時恢復原本載入的那一份。"""
    old = loaded_modules()
    for name in old:
        sys.modules.pop(name, None)
    importlib.invalidate_caches()
    try:
        spec = importlib.util.spec_from_file_location("project_hub", SCRIPT_DIR / "project-hub.py")
        hub = importlib.util.module_from_spec(spec)
        sys.modules["project_hub"] = hub
        spec.loader.exec_module(hub)
        handler = hub.HubHandler
    except BaseException:
        for name in loaded_modules():
            sys.modules.pop(name, None)
        sys.modules.update(old)
        raise
    for name, module in old.items():
        new = vars(sys.modules[name]) if name in sys.modules else {}
        for key, value in vars(module).items():
            if key in new and (isinstance(value, LOCK_TYPES) or key in new.get("KEEP_ON_UPDATE", ())):
                new[key] = value
    return handler


class Connection:
    """記下有沒有開始回覆，出錯時才知道還能不能說明原因。"""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.replied = False

    def __getattr__(self, name: str):
        return getattr(self.sock, name)

    def sendall(self, data) -> None:
        self.replied = True
        self.sock.sendall(data)


class LiveServer(ThreadingHTTPServer):
    """沒有指定 handler 時使用 project-hub.py，並隨時換成最新的版本。"""

    # 頁面上「開機後自動啟動」的開關會用到
    by_launchd = False  # 由 macOS 代管，不是在視窗裡執行
    switching = False  # 正在從視窗換成由 macOS 代管
    auto_start_error = ""  # 上次沒有設定成功的原因

    def __init__(self, address, handler=None, bind_and_activate: bool = True):
        self.live = handler is None
        self.state = scripts_state(SCRIPT_DIR)
        self.started_with = self.state
        self.updating = threading.Lock()
        self.notice = ""  # 顯示在切換列上
        super().__init__(address, handler or load_handler(), bind_and_activate)

    def use_latest(self) -> None:
        with self.updating:
            state = scripts_state(SCRIPT_DIR)
            if not self.live or state == self.state:
                return
            # 先記下再載入，載入途中又改的話，下一個請求會再載入一次
            self.state = state
            self.notice = ""
            try:
                self.RequestHandlerClass = load_handler()
            except (Exception, SystemExit) as exc:
                traceback.print_exc()
                self.notice = f"改過的程式無法載入，仍使用原本的版本。{type(exc).__name__}: {exc}"
                if isinstance(exc, OSError):
                    self.state = None  # 檔案只是暫時讀不到，下一個請求再試
            if any(state.get(name) != self.started_with.get(name) for name in FIXED):
                self.notice = "啟動程式也改過了，請執行「開啟專案掛載管理」重新啟動。"

    def finish_request(self, request, client_address) -> None:
        connection = Connection(request)
        try:
            # 瀏覽器會先開一條還沒送資料的連線，等真的有請求才決定用哪一版
            request.settimeout(self.RequestHandlerClass.timeout)
            if not request.recv(1, socket.MSG_PEEK):
                return
            self.use_latest()
            self.RequestHandlerClass(connection, client_address, self)
        except (ConnectionError, socket.timeout):
            pass  # 瀏覽器先離開，或一直沒送資料
        except (Exception, SystemExit) as exc:
            traceback.print_exc()
            if not connection.replied:
                body = f"處理這個請求時出錯：{type(exc).__name__}: {exc}\n修好程式後重新整理即可。\n".encode("utf-8")
                request.sendall(b"HTTP/1.0 500 Internal Server Error\r\nContent-Type: text/plain; charset=utf-8\r\n"
                                b"Cache-Control: no-store\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
