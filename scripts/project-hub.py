#!/usr/bin/env python3
"""
CapaRepo 專案掛載管理面板本機服務（零外部依賴）：
- 預設啟動於 http://127.0.0.1:8766/（與 KnowRepo 8765 錯開，可同時開啟）
- 專案清單自動存於 ${PRIVATE_REPO_DIR}/private-config/managed-projects.json
  （若無 .local.env，則降級存於 CapaRepo/.local-projects.json，絕不進 Public Repo）
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
CAPA_ROOT = SCRIPT_DIR.parent
HTML_FILE = SCRIPT_DIR / "project-hub.html"
SETUP_SCRIPT = SCRIPT_DIR / "setup_links.py"
PORT = int(os.environ.get("CAPA_HUB_PORT", "8766"))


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


def get_config_path() -> Path:
    env = load_local_env()
    priv = env.get("PRIVATE_REPO_DIR")
    if priv and Path(priv).is_dir():
        cfg = Path(priv) / "private-config" / "managed-projects.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        return cfg
    return CAPA_ROOT / ".local-projects.json"


def read_projects() -> list[dict]:
    cfg = get_config_path()
    if not cfg.is_file():
        return []
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
        return data.get("projects", [])
    except Exception:
        return []


def save_projects(items: list[dict]) -> None:
    cfg = get_config_path()
    cfg.write_text(
        json.dumps({"projects": items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def parse_skill_meta(skill_md: Path) -> tuple[str, str]:
    text = skill_md.read_text(encoding="utf-8")
    m = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", text, re.DOTALL)
    name = skill_md.parent.name
    desc = ""
    if m:
        for raw in m.group(1).splitlines():
            line = raw.strip()
            if ":" not in line or line.startswith("#"):
                continue
            k, v = line.split(":", 1)
            k = k.strip().lower()
            v = v.strip().strip("'\"")
            if k == "name" and v:
                name = v
            elif k == "description" and v:
                desc = v
    return name, desc


def collect_skills() -> list[dict]:
    env = load_local_env()
    priv = Path(env["PRIVATE_REPO_DIR"]) if env.get("PRIVATE_REPO_DIR") else None

    sources: list[tuple[Path, str, str]] = [
        (CAPA_ROOT / "skills" / "default", "public", "default"),
        (CAPA_ROOT / "skills" / "company", "public", "company"),
    ]
    if priv and priv.is_dir():
        sources.extend(
            [
                (priv / "private-skills" / "default", "private", "default"),
                (priv / "private-skills" / "company", "private", "company"),
            ]
        )

    skills: list[dict] = []
    for src_dir, visibility, scope in sources:
        if not src_dir.is_dir():
            continue
        for item in sorted(src_dir.iterdir()):
            skill_md = item / "SKILL.md"
            if item.is_dir() and skill_md.is_file():
                name, desc = parse_skill_meta(skill_md)
                skills.append(
                    {
                        "id": item.name,
                        "name": name,
                        "description": desc,
                        "visibility": visibility,
                        "scope": scope,
                        "path": str(item),
                    }
                )
    return skills


def enrich_projects(items: list[dict]) -> list[dict]:
    enriched = []
    for item in items:
        p = Path(item["path"])
        exists = p.is_dir()
        manifest = p / ".capa" / "linked-manifest.txt"
        linked = exists and manifest.is_file()
        linked_profile = ""
        if linked:
            m = re.search(r"(?m)^profile=(\w+)", manifest.read_text(encoding="utf-8"))
            if m:
                linked_profile = m.group(1)
        enriched.append(
            {
                "name": item.get("name") or p.name,
                "group": item.get("group") or "其他",
                "path": str(p),
                "profile": item.get("profile") or "default",
                "exists": exists,
                "linked": linked,
                "linkedProfile": linked_profile,
            }
        )
    return enriched


def run_setup(action: str, project_path: str, profile: str | None = None) -> str:
    cmd = [sys.executable, str(SETUP_SCRIPT), action, project_path]
    if action == "link" and profile:
        cmd.append(profile)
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

    # Linux fallback: zenity -> tkinter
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

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            raw = HTML_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if self.path == "/api/projects":
            items = read_projects()
            self.send_json(
                200,
                {
                    "ok": True,
                    "configPath": str(get_config_path()),
                    "projects": enrich_projects(items),
                    "skills": collect_skills(),
                },
            )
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
                group = str(data.get("group") or "個人")
                profile = str(data.get("profile") or "default")
                if profile not in ("default", "company"):
                    profile = "default"

                items = read_projects()
                if any(Path(x["path"]).resolve() == p for x in items):
                    raise ValueError("此專案已在清單中")
                items.append(
                    {
                        "name": p.name,
                        "group": group,
                        "path": str(p),
                        "profile": profile,
                    }
                )
                save_projects(items)
                self.send_json(200, {"ok": True, "projects": enrich_projects(items)})
                return

            if self.path == "/api/projects/remove":
                target = str(data.get("path") or "").strip()
                items = [x for x in read_projects() if x["path"] != target]
                save_projects(items)
                self.send_json(200, {"ok": True, "projects": enrich_projects(items)})
                return

            if self.path == "/api/projects/profile":
                target = str(data.get("path") or "").strip()
                profile = str(data.get("profile") or "default")
                if profile not in ("default", "company"):
                    raise ValueError("不支援的 profile")
                items = read_projects()
                for x in items:
                    if x["path"] == target:
                        x["profile"] = profile
                save_projects(items)
                # 若該專案目前已掛載，立即以新 profile 重新掛載
                if (Path(target) / ".capa" / "linked-manifest.txt").is_file():
                    run_setup("link", target, profile)
                self.send_json(200, {"ok": True, "projects": enrich_projects(items)})
                return

            if self.path == "/api/projects/link":
                target = str(data.get("path") or "").strip()
                profile = str(data.get("profile") or "default")
                items = read_projects()
                for x in items:
                    if x["path"] == target:
                        x["profile"] = profile
                save_projects(items)
                output = run_setup("link", target, profile)
                self.send_json(200, {"ok": True, "output": output, "projects": enrich_projects(items)})
                return

            if self.path == "/api/projects/unlink":
                target = str(data.get("path") or "").strip()
                output = run_setup("unlink", target)
                items = read_projects()
                self.send_json(200, {"ok": True, "output": output, "projects": enrich_projects(items)})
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


def main() -> None:
    open_browser = "--no-browser" not in sys.argv
    url = f"http://127.0.0.1:{PORT}/"

    if is_port_open(PORT):
        print(f"✓ 專案掛載管理面板已在執行中：{url}")
        if open_browser:
            webbrowser.open(url)
        return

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
