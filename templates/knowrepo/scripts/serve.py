#!/usr/bin/env python3
"""
知識庫與便簽板的本機 API，網頁由 CapaRepo 的 project-hub.py 提供：
- handle_api：網頁上讀寫便簽時，由 project-hub.py 轉交到這裡
- 直接執行：更新私人索引，再開啟知識庫（加 --board 只開便簽板，不更新索引）
"""

from __future__ import annotations

import importlib.util
import json
import re
import runpy
import sys
from pathlib import Path
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parent.parent
CAPA_DIR = ROOT.parent / "CapaRepo"
HUB = CAPA_DIR / "scripts" / "project-hub.py"
MAX_NOTES_BODY = 1024 * 1024


def load_module(name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, file_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


builder = load_module("build_index", ROOT / "scripts" / "build-index.py")
notes_store = load_module("notes_store", ROOT / "scripts" / "notes_store.py")
notes = notes_store.NotesStore(ROOT / "00-inbox" / "board")


def handle_api(request, path: str) -> None:
    """回覆一個 API 請求。request 是 project-hub.py 的 HubHandler，已經擋下其他網站的請求。"""
    route = path.split("?", 1)[0]
    if route == "/api/notes" or route.startswith("/api/notes/"):
        handle_notes(request, path)
        return
    try:
        if request.command == "GET" and route == "/api/health":
            reply = {"ok": True}
        else:
            request.send_json(404, {"ok": False, "error": "Unknown API endpoint"})
            return
    except json.JSONDecodeError:
        request.send_json(400, {"ok": False, "error": "Invalid JSON"})
        return
    except Exception as exc:
        request.send_json(500, {"ok": False, "error": str(exc)})
        return
    request.send_json(200, reply)


def read_notes_body(request) -> bytes | None:
    """讀取請求本文，超過上限回傳 None。"""
    try:
        length = max(0, int(request.headers.get("Content-Length") or 0))
    except ValueError:
        length = 0
    if length <= MAX_NOTES_BODY:
        return request.rfile.read(length)
    # 先收掉一部分再回應，否則連線直接重置，瀏覽器看不到錯誤原因
    remaining = min(length, 8 * MAX_NOTES_BODY)
    while remaining > 0:
        chunk = request.rfile.read(min(65536, remaining))
        if not chunk:
            break
        remaining -= len(chunk)
    return None


def handle_notes(request, path: str) -> None:
    method = request.command
    body = b"" if method == "GET" else read_notes_body(request)
    if method != "GET" and request.headers.get_content_type() != "application/json":
        request.send_json(403, {"ok": False, "error": "Content-Type 必須是 application/json"})
        return
    if body is None:
        request.send_json(413, {"ok": False, "error": "內容超過 1 MB"})
        return
    try:
        status, payload = route_notes(method, path, body)
    except notes_store.InvalidInput as exc:
        status, payload = 400, {"ok": False, "error": str(exc)}
    except notes_store.NoteNotFound as exc:
        status, payload = 404, {"ok": False, "error": str(exc)}
    except notes_store.RevConflict as exc:
        status, payload = 409, {"ok": False, "error": "conflict", "note": exc.note}
    except Exception as exc:
        status, payload = 500, {"ok": False, "error": str(exc)}
    request.send_json(status, payload)


def route_notes(method: str, path: str, body: bytes) -> tuple:
    path, _, query = path.partition("?")
    parts = path.split("/")[3:]

    if method == "GET":
        if not parts:
            return list_notes(query)
        if len(parts) == 2 and parts[1] == "detail":
            return 200, {"ok": True, "id": parts[0], "markdown": notes.detail(parts[0])}
        return 404, {"ok": False, "error": "Unknown API endpoint"}

    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        return 400, {"ok": False, "error": "Invalid JSON"}
    if not isinstance(data, dict):
        return 400, {"ok": False, "error": "內容必須是 JSON 物件"}

    if method == "POST" and not parts:
        version, note, created = notes.create(data, "me")
        return 201 if created else 200, {"ok": True, "version": version, "note": note}
    if method == "POST" and parts == ["layout"]:
        return 200, {"ok": True, "version": notes.set_layouts(data.get("items"))}
    if method == "PATCH" and len(parts) == 1:
        rev = data.pop("rev", None)
        if set(data) <= {"layout"}:
            rev = None  # 只搬動位置時後寫者為準
        elif not isinstance(rev, int) or isinstance(rev, bool):
            return 400, {"ok": False, "error": "修改內容必須附上 rev"}
        version, note = notes.update(parts[0], data, "me", rev=rev)
        return 200, {"ok": True, "version": version, "note": note}
    return 404, {"ok": False, "error": "Unknown API endpoint"}


def list_notes(query: str) -> tuple:
    since = parse_qs(query).get("since", [""])[0]
    if since and not re.fullmatch(r"[0-9]{1,18}", since):
        return 400, {"ok": False, "error": "since 必須是數字"}
    state = notes.read()
    if since and int(since) == state["version"]:
        return 200, {"ok": True, "version": state["version"], "unchanged": True}
    return 200, {"ok": True, "version": state["version"], "notes": state["notes"]}


def main() -> None:
    if not HUB.is_file():
        sys.exit(f"網頁由 CapaRepo 提供，請先把它放在 KnowRepo 旁邊：{HUB.parent.parent}")
    board = "--board" in sys.argv
    if not board:
        builder.main()
    options = ["--no-browser"] if "--no-browser" in sys.argv else []
    sys.argv = [str(HUB), "--page", "board" if board else "knowledge", *options]
    runpy.run_path(str(HUB), run_name="__main__")


if __name__ == "__main__":
    main()
