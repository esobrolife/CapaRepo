#!/usr/bin/env python3
"""
CapaRepo 專案掛載管理面板本機服務（零外部依賴，支援 macOS / Windows / Linux）：
- 預設啟動於 http://127.0.0.1:8766/（與 KnowRepo 8765 錯開，可同時開啟）
- 自動掃描 CapaRepo/skills/* 與 KnowRepo/private-skills/* 的所有 Bundles 與 Skills
- 專案清單自動存於 ${PRIVATE_REPO_DIR}/private-config/managed-projects.json
  （若無 .local.env，則降級存於 CapaRepo/.local-projects.json，絕不進 Public Repo；
   日後若補建 KnowRepo 並設定 .local.env，會自動將 .local-projects.json 合併繼承過去）
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
CAPA_ROOT = SCRIPT_DIR.parent
HTML_FILE = SCRIPT_DIR / "project-hub.html"
PUBLIC_KNOWLEDGE_DIR = CAPA_ROOT / "knowledge"
SETUP_SCRIPT = SCRIPT_DIR / "setup_links.py"
PORT = int(os.environ.get("CAPA_HUB_PORT", "8766"))

BUNDLE_ORDER = ["default", "company", "marketing", "blender", "photo"]
LOCAL_PROJECTS_FILE = CAPA_ROOT / ".local-projects.json"
LOCAL_PROJECTS_BACKUP = CAPA_ROOT / ".local-projects.json.migrated"
MIGRATION_LOCK = threading.Lock()
_pending_migration_notice: str | None = None


def load_local_env() -> dict[str, str]:
    env_file = CAPA_ROOT / ".local.env"
    data: dict[str, str] = {}
    if not env_file.is_file():
        return data
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip().strip("'\"")
    return data


def get_private_dir() -> Path | None:
    env = load_local_env()
    priv = env.get("PRIVATE_REPO_DIR")
    if priv and Path(priv).is_dir():
        return Path(priv)
    return None


def get_config_path() -> Path:
    priv = get_private_dir()
    if priv:
        cfg = priv / "private-config" / "managed-projects.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        return cfg
    return LOCAL_PROJECTS_FILE


def normalize_bundles(raw) -> list[str]:
    bundles = ["default"]
    if isinstance(raw, str):
        parts = raw.split(",")
    elif isinstance(raw, list):
        parts = raw
    else:
        parts = []
    for p in parts:
        name = str(p).strip()
        if name and name not in bundles:
            bundles.append(name)
    return bundles


def _normalize_project_items(raw_items) -> list[dict]:
    items: list[dict] = []
    if not isinstance(raw_items, list):
        return items
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        path_str = str(raw.get("path") or "").strip()
        if not path_str:
            continue
        item = dict(raw)
        item["path"] = path_str
        if "bundles" not in item:
            old_prof = item.get("profile") or "default"
            item["bundles"] = normalize_bundles(old_prof)
            item.pop("profile", None)
        else:
            item["bundles"] = normalize_bundles(item["bundles"])
        items.append(item)
    return items


def _project_path_key(raw_path: str) -> str:
    try:
        return str(Path(raw_path).expanduser().resolve())
    except Exception:
        return os.path.normpath(raw_path)


def _write_projects_file(cfg: Path, items: list[dict]) -> None:
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(
        json.dumps({"projects": items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def migrate_local_projects_if_needed() -> str | None:
    """若已設定 PRIVATE_REPO_DIR 且本機留有 .local-projects.json，自動合併繼承至 KnowRepo。"""
    global _pending_migration_notice
    with MIGRATION_LOCK:
        priv = get_private_dir()
        if not priv or not LOCAL_PROJECTS_FILE.is_file():
            return None

        try:
            local_data = json.loads(LOCAL_PROJECTS_FILE.read_text(encoding="utf-8"))
            if not isinstance(local_data, dict):
                raise ValueError("JSON 根節點不是物件")
        except Exception as exc:
            print(f"警告：無法解析 {LOCAL_PROJECTS_FILE}，略過自動遷移：{exc}", file=sys.stderr)
            return None
        local_items = _normalize_project_items(local_data.get("projects", []))

        private_cfg = priv / "private-config" / "managed-projects.json"
        private_items: list[dict] = []
        if private_cfg.is_file():
            try:
                private_data = json.loads(private_cfg.read_text(encoding="utf-8"))
                if not isinstance(private_data, dict):
                    raise ValueError("JSON 根節點不是物件")
            except Exception as exc:
                print(f"警告：無法解析 {private_cfg}，略過自動遷移：{exc}", file=sys.stderr)
                return None
            private_items = _normalize_project_items(private_data.get("projects", []))

        existing_keys = {_project_path_key(item["path"]) for item in private_items}
        added: list[dict] = []
        for item in local_items:
            key = _project_path_key(item["path"])
            if key not in existing_keys:
                existing_keys.add(key)
                private_items.append(item)
                added.append(item)

        if added:
            _write_projects_file(private_cfg, private_items)

        # 將舊本機檔改名留存備份，避免之後刪除專案又被重新合併回來
        LOCAL_PROJECTS_FILE.replace(LOCAL_PROJECTS_BACKUP)

        if added:
            notice = f"已自動從 .local-projects.json 繼承 {len(added)} 個專案至 {private_cfg}"
            _pending_migration_notice = notice
            print(f"✓ {notice}")
            return notice
        return None


def consume_migration_notice() -> str | None:
    global _pending_migration_notice
    with MIGRATION_LOCK:
        notice = _pending_migration_notice
        _pending_migration_notice = None
        return notice


def read_projects() -> list[dict]:
    migrate_local_projects_if_needed()
    cfg = get_config_path()
    if not cfg.is_file():
        return []
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
        return _normalize_project_items(data.get("projects", []))
    except Exception:
        return []


def save_projects(items: list[dict]) -> None:
    migrate_local_projects_if_needed()
    _write_projects_file(get_config_path(), items)


def parse_skill_meta(skill_md: Path) -> tuple[str, str]:
    text = skill_md.read_text(encoding="utf-8")
    m = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", text, re.DOTALL)
    name = skill_md.parent.name
    desc = ""
    if m:
        lines = m.group(1).splitlines()
        i = 0
        while i < len(lines):
            raw = lines[i]
            line = raw.strip()
            if not line or line.startswith("#") or ":" not in line:
                i += 1
                continue
            k, v = line.split(":", 1)
            k = k.strip().lower()
            v = v.strip()
            if k == "name" and v:
                name = v.strip("'\"")
            elif k == "description":
                if v in ("|", ">", ">-", "|-"):
                    buf = []
                    i += 1
                    while i < len(lines) and (lines[i].startswith(" ") or lines[i].startswith("\t") or not lines[i].strip()):
                        if lines[i].strip():
                            buf.append(lines[i].strip())
                        i += 1
                    desc = " ".join(buf)
                    continue
                else:
                    desc = v.strip("'\"")
            i += 1
    return name, desc


def collect_bundles_and_skills() -> tuple[list[str], list[dict]]:
    priv = get_private_dir()
    bundle_set: set[str] = set()

    pub_root = CAPA_ROOT / "skills"
    if pub_root.is_dir():
        for d in pub_root.iterdir():
            if d.is_dir() and not d.name.startswith("."):
                bundle_set.add(d.name)

    if priv and (priv / "private-skills").is_dir():
        for d in (priv / "private-skills").iterdir():
            if d.is_dir() and not d.name.startswith("."):
                bundle_set.add(d.name)

    ordered_bundles = [b for b in BUNDLE_ORDER if b in bundle_set] + sorted(
        b for b in bundle_set if b not in BUNDLE_ORDER
    )

    skills: list[dict] = []
    for bundle in ordered_bundles:
        sources: list[tuple[Path, str]] = [(pub_root / bundle, "public")]
        if priv:
            sources.append((priv / "private-skills" / bundle, "private"))

        for src_dir, visibility in sources:
            if not src_dir.is_dir():
                continue
            for item in sorted(src_dir.iterdir()):
                skill_md = item / "SKILL.md"
                if item.is_dir() and skill_md.is_file():
                    name, desc = parse_skill_meta(skill_md)
                    has_source = (item / "SOURCE.md").is_file()
                    origin = "custom" if (name.startswith("eso-") and not has_source) else "external"
                    skills.append(
                        {
                            "id": item.name,
                            "name": name,
                            "description": desc,
                            "visibility": visibility,
                            "origin": origin,
                            "bundle": bundle,
                            "path": str(item),
                        }
                    )
    return ordered_bundles, skills


def enrich_projects(items: list[dict]) -> list[dict]:
    enriched = []
    for item in items:
        p = Path(item["path"])
        exists = p.is_dir()
        manifest = p / ".capa" / "linked-manifest.txt"
        linked = exists and manifest.is_file()
        linked_bundles: list[str] = []
        if linked:
            content = manifest.read_text(encoding="utf-8")
            m = re.search(r"(?m)^bundles=(.+)$", content)
            if m:
                linked_bundles = normalize_bundles(m.group(1))
            else:
                m2 = re.search(r"(?m)^profile=(\w+)$", content)
                if m2:
                    linked_bundles = normalize_bundles(m2.group(1))
        enriched.append(
            {
                "name": item.get("name") or p.name,
                "path": str(p),
                "bundles": normalize_bundles(item.get("bundles")),
                "exists": exists,
                "linked": linked,
                "linkedBundles": linked_bundles,
            }
        )
    return enriched


def run_setup(action: str, project_path: str, bundles: list[str] | None = None) -> str:
    cmd = [sys.executable, str(SETUP_SCRIPT), action, project_path]
    if action == "link" and bundles:
        cmd.append(",".join(normalize_bundles(bundles)))
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout).strip() or "setup_links.py 執行失敗")
    return proc.stdout.strip()


def pick_folder_cross_platform() -> str:
    if sys.platform == "darwin":
        proc = subprocess.run(
            ["osascript", "-e", 'POSIX path of (choose folder with prompt "選擇要加入掛載清單的專案資料夾")'],
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip().rstrip("/") if proc.returncode == 0 else ""

    if sys.platform == "win32":
        ps_cmd = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$f.Description = '選擇要加入掛載清單的專案資料夾'; "
            "if ($f.ShowDialog() -eq 'OK') { Write-Output $f.SelectedPath }"
        )
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True)
        return proc.stdout.strip() if proc.returncode == 0 else ""

    proc = subprocess.run(["zenity", "--file-selection", "--directory"], capture_output=True, text=True)
    if proc.returncode == 0:
        return proc.stdout.strip()
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        selected = filedialog.askdirectory(title="選擇要加入掛載清單的專案資料夾")
        root.destroy()
        return selected or ""
    except Exception:
        return ""


class HubHandler(BaseHTTPRequestHandler):
    def send_json(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def build_state(self) -> dict:
        items = read_projects()
        bundles, skills = collect_bundles_and_skills()
        state = {
            "ok": True,
            "configPath": str(get_config_path()),
            "hasPublicKnowledge": (PUBLIC_KNOWLEDGE_DIR / "index.html").is_file(),
            "bundles": bundles,
            "skills": skills,
            "projects": enrich_projects(items),
        }
        notice = consume_migration_notice()
        if notice:
            state["migrationNotice"] = notice
        return state

    def serve_public_knowledge(self, url_path: str) -> None:
        if url_path == "/knowledge":
            self.send_response(302)
            self.send_header("Location", "/knowledge/")
            self.end_headers()
            return

        root = PUBLIC_KNOWLEDGE_DIR.resolve()
        rel_str = urllib.parse.unquote(url_path[len("/knowledge/"):]).lstrip("/")
        target = (root / rel_str).resolve()
        if not target.is_relative_to(root):
            self.send_error(403, "Forbidden")
            return

        if target.is_dir():
            if not url_path.endswith("/"):
                self.send_response(302)
                self.send_header("Location", url_path + "/")
                self.end_headers()
                return
            target = target / "index.html"

        if not target.is_file():
            self.send_error(404, "Not found")
            return

        raw = target.read_bytes()
        ctype, _ = mimetypes.guess_type(str(target))
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in (
            "application/javascript",
            "text/javascript",
            "application/json",
            "image/svg+xml",
        ):
            ctype = f"{ctype}; charset=utf-8"

        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        url_path = urllib.parse.urlsplit(self.path).path

        if url_path in ("/", "/index.html"):
            raw = HTML_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if url_path == "/api/projects":
            self.send_json(200, self.build_state())
            return

        if url_path == "/knowledge" or url_path.startswith("/knowledge/"):
            self.serve_public_knowledge(url_path)
            return

        self.send_json(404, {"ok": False, "error": "Not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self.send_json(400, {"ok": False, "error": "Invalid JSON"})
            return

        try:
            if self.path == "/api/pick-folder":
                selected = pick_folder_cross_platform()
                self.send_json(200, {"ok": True, "path": selected})
                return

            if self.path == "/api/projects/add":
                raw_path = str(data.get("path") or "").strip().rstrip("/")
                if not raw_path:
                    raise ValueError("請提供專案路徑")
                p = Path(raw_path).expanduser().resolve()
                if not p.is_dir():
                    raise ValueError(f"找不到資料夾：{p}")
                bundles = normalize_bundles(data.get("bundles"))

                items = read_projects()
                if any(Path(x["path"]).resolve() == p for x in items):
                    raise ValueError("此專案已在清單中")
                items.append(
                    {
                        "name": p.name,
                        "path": str(p),
                        "bundles": bundles,
                    }
                )
                save_projects(items)
                self.send_json(200, self.build_state())
                return

            if self.path == "/api/projects/remove":
                target = str(data.get("path") or "").strip()
                items = [x for x in read_projects() if x["path"] != target]
                save_projects(items)
                self.send_json(200, self.build_state())
                return

            if self.path == "/api/projects/bundles":
                target = str(data.get("path") or "").strip()
                bundles = normalize_bundles(data.get("bundles"))
                items = read_projects()
                for x in items:
                    if x["path"] == target:
                        x["bundles"] = bundles
                        x.pop("profile", None)
                save_projects(items)
                if (Path(target) / ".capa" / "linked-manifest.txt").is_file():
                    run_setup("link", target, bundles)
                self.send_json(200, self.build_state())
                return

            if self.path == "/api/projects/link":
                target = str(data.get("path") or "").strip()
                bundles = normalize_bundles(data.get("bundles"))
                items = read_projects()
                for x in items:
                    if x["path"] == target:
                        x["bundles"] = bundles
                        x.pop("profile", None)
                save_projects(items)
                output = run_setup("link", target, bundles)
                res = self.build_state()
                res["output"] = output
                self.send_json(200, res)
                return

            if self.path == "/api/projects/unlink":
                target = str(data.get("path") or "").strip()
                output = run_setup("unlink", target)
                res = self.build_state()
                res["output"] = output
                self.send_json(200, res)
                return

            if self.path == "/api/shutdown":
                self.send_json(200, {"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return

            self.send_json(404, {"ok": False, "error": "Unknown endpoint"})
        except Exception as exc:
            self.send_json(500, {"ok": False, "error": str(exc)})

    def log_message(self, format, *args):
        pass


def is_port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def stop_existing_server(port: int) -> None:
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/shutdown", data=b"{}", method="POST")
        with urllib.request.urlopen(req, timeout=1):
            pass
    except Exception:
        return
    for _ in range(20):
        if not is_port_open(port):
            return
        time.sleep(0.1)


def main() -> None:
    open_browser = "--no-browser" not in sys.argv
    url = f"http://127.0.0.1:{PORT}/"

    if is_port_open(PORT):
        print(f"↻ 偵測到舊服務正在執行（port {PORT}），自動重新啟動最新版...")
        stop_existing_server(PORT)
        if is_port_open(PORT):
            print(f"✓ 專案掛載管理面板已在執行中：{url}")
            if open_browser:
                webbrowser.open(url)
            return

    migrate_local_projects_if_needed()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), HubHandler)
    print(f"🔗 CapaRepo 專案掛載管理已啟動：{url}")
    print("   （按 Ctrl+C 停止服務）")

    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止專案掛載管理服務。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
