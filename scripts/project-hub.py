#!/usr/bin/env python3
"""
CapaRepo 專案掛載與 Skills／Bundles 管理面板本機服務（零外部依賴，支援 macOS / Windows / Linux）：
- 所有網頁都在 http://127.0.0.1:8766/，每頁最上方有同一條切換列
- 接上 KnowRepo 時提供 /knowrepo/ 的知識庫與便簽板
- 支援平放三層 Skill 總庫（KnowRepo/private-skills、CapaRepo/skills、CapaRepo/.local-skills）
- 支援 bundles.json 視覺化拖拉分組、GitHub 連結展開挑選外部 Skill、升格收錄至 Repo 與刪除同步清理 symlink
"""

from __future__ import annotations

import argparse
import atexit
import concurrent.futures
import filecmp
import html
import http.client
import importlib.util
import json
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Callable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


from live_server import LiveServer, scripts_state  # 要最先載入，它會關掉 .pyc
import ai_rules
import capa_core as core
import knowrepo_manager
import publishing
import local_audit
import plugin_manager as pm

HTML_FILE = SCRIPT_DIR / "project-hub.html"
PRIVATE_URL = "/knowrepo/"
BOARD = "00-inbox/board/"
# 不查系統的對照表：Windows 的登錄檔可能把它們改成別的類型，樣式和切換列就會失效
TEXT_TYPES = {
    ".html": "text/html",
    ".css": "text/css",
    ".js": "text/javascript",
    ".json": "application/json",
    ".md": "text/markdown",
    ".svg": "image/svg+xml",
}
SETUP_SCRIPT = SCRIPT_DIR / "setup_links.py"
PORT = int(os.environ.get("CAPA_HUB_PORT", "8766"))

SKILL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
COPY_IGNORE = shutil.ignore_patterns(".git", "node_modules", "__pycache__", ".DS_Store", "*.pyc")

INSPECT_LOCK = threading.Lock()
INSPECT_SESSIONS: dict[str, dict] = {}
KEEP_ON_UPDATE = ("INSPECT_SESSIONS",)  # 換成新版時沿用，正在挑選的外部 Skill 才不會過期
INSPECT_TTL_SECONDS = 900
_GH_TOKEN_CACHE: tuple[bool, str] = (False, "")


def get_gh_token() -> str:
    global _GH_TOKEN_CACHE
    loaded, tok = _GH_TOKEN_CACHE
    if loaded:
        return tok
    token = ""
    try:
        proc = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=3)
        if proc.returncode == 0:
            token = proc.stdout.strip()
    except Exception:
        pass
    _GH_TOKEN_CACHE = (True, token)
    return token


def parse_github_owner_repo(repo_url: str) -> tuple[str, str] | None:
    m = re.match(r"^https?://(?:www\.)?github\.com/([^/\s]+)/([^/\s#?]+)", (repo_url or "").strip(), re.IGNORECASE)
    if not m:
        return None
    owner = m.group(1)
    repo = m.group(2).removesuffix(".git")
    return owner, repo


def fetch_upstream_latest_commit(repo_url: str, branch: str = "", subpath: str = "") -> dict:
    """
    查詢上游指定子路徑的最新 commit（針對 GitHub 優先用 commits API ?path= 避免 Monorepo 誤報；
    非 GitHub 退回 git ls-remote）。
    """
    gh_pair = parse_github_owner_repo(repo_url)
    if gh_pair:
        owner, repo = gh_pair
        params: dict[str, str] = {"per_page": "1"}
        if branch and branch != "HEAD":
            params["sha"] = branch
        clean_sp = (subpath or "").strip().strip("/")
        if clean_sp and clean_sp != ".":
            params["path"] = clean_sp
        qs = urllib.parse.urlencode(params)
        api_url = f"https://api.github.com/repos/{owner}/{repo}/commits?{qs}"
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "CapaRepo-ProjectHub",
        }
        tok = get_gh_token()
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        req = urllib.request.Request(api_url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                arr = json.loads(resp.read().decode("utf-8"))
            if isinstance(arr, list) and arr:
                top = arr[0]
                sha = str(top.get("sha") or "")[:12]
                commit_obj = top.get("commit") or {}
                date_str = str((commit_obj.get("committer") or commit_obj.get("author") or {}).get("date") or "")
                short_date = date_str[:10] if len(date_str) >= 10 else ""
                msg = str(commit_obj.get("message") or "").splitlines()[0][:120]
                return {"ok": True, "commit": sha, "date": short_date, "message": msg}
            return {"ok": False, "error": "上游找不到對應路徑的提交紀錄"}
        except Exception as exc:
            return {"ok": False, "error": f"GitHub API 查詢失敗：{exc}"}

    # 非 GitHub 退回 git ls-remote
    clone_url = repo_url if repo_url.endswith(".git") else repo_url.rstrip("/") + ".git"
    ref = f"refs/heads/{branch}" if branch and branch != "HEAD" else "HEAD"
    try:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        proc = subprocess.run(
            ["git", "ls-remote", "--", clone_url, ref],
            capture_output=True,
            text=True,
            env=env,
            timeout=15,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            sha = proc.stdout.strip().split()[0][:12]
            return {"ok": True, "commit": sha, "date": "", "message": ""}
        return {"ok": False, "error": "git ls-remote 查無結果"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def detect_plugin_info(repo_dir: Path, scan_root: Path, display_url: str) -> dict | None:
    """偵測展開的目錄是否屬於 Cursor / Claude Code / Codex / AGY 平台型 Plugin 套件。"""
    markers: list[str] = []
    plugin_name = ""
    plugin_version = ""
    has_agents = False
    has_hooks = False

    check_dirs = [scan_root]
    if scan_root != repo_dir:
        check_dirs.append(repo_dir)

    manifest_candidates = [
        "plugin.json",
        ".cursor-plugin/plugin.json",
        ".claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
        ".agents/plugins/marketplace.json",
    ]
    for base in check_dirs:
        for rel in manifest_candidates:
            f = base / rel
            if f.is_file():
                if rel not in markers:
                    markers.append(rel)
                if not plugin_name and rel.endswith("plugin.json"):
                    try:
                        meta = json.loads(f.read_text(encoding="utf-8"))
                        if isinstance(meta, dict):
                            plugin_name = str(meta.get("name") or "")
                            plugin_version = str(meta.get("version") or "")
                    except Exception:
                        pass
        for extra_dir in ("agents", "hooks", "automations"):
            if (base / extra_dir).is_dir() and f"{extra_dir}/" not in markers:
                markers.append(f"{extra_dir}/")
                if extra_dir == "agents":
                    has_agents = True
                if extra_dir == "hooks":
                    has_hooks = True

    if not markers:
        return None

    gh_pair = parse_github_owner_repo(display_url)
    claude_hint = ""
    if gh_pair:
        owner, repo = gh_pair
        if plugin_name:
            claude_hint = f"claude plugin marketplace add {owner}/{repo} && claude plugin install {plugin_name}@{owner}-{repo}"
        else:
            claude_hint = f"claude plugin marketplace add {owner}/{repo}"

    return {
        "isPlugin": True,
        "name": plugin_name or scan_root.name,
        "version": plugin_version,
        "markers": markers,
        "hasAgents": has_agents,
        "hasHooks": has_hooks,
        "claudeHint": claude_hint,
    }


def cleanup_inspect_sessions(force_all: bool = False) -> None:
    now = time.time()
    with INSPECT_LOCK:
        expired = [
            sid
            for sid, info in INSPECT_SESSIONS.items()
            if force_all or (now - info["createdAt"] > INSPECT_TTL_SECONDS)
        ]
        for sid in expired:
            info = INSPECT_SESSIONS.pop(sid, None)
            if info:
                shutil.rmtree(info["tmpDir"], ignore_errors=True)


atexit.register(cleanup_inspect_sessions, True)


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
                linked_bundles = core.normalize_bundles(m.group(1))
            else:
                m2 = re.search(r"(?m)^profile=(\w+)$", content)
                if m2:
                    linked_bundles = core.normalize_bundles(m2.group(1))
        enriched.append(
            {
                "name": item.get("name") or p.name,
                "path": str(p),
                "bundles": core.normalize_bundles(item.get("bundles")),
                "exists": exists,
                "linked": linked,
                "linkedBundles": linked_bundles,
            }
        )
    return enriched


def run_setup(action: str, project_path: str, bundles: list[str] | None = None) -> str:
    cmd = [sys.executable, str(SETUP_SCRIPT), action, project_path]
    if action == "link" and bundles:
        cmd.append(",".join(core.normalize_bundles(bundles)))
    # Windows 的管線預設不是 UTF-8，setup_links.py 印出 ✓ 時會失敗，明明掛載好了卻回報錯誤
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", env=env)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout).strip() or "setup_links.py 執行失敗")
    return proc.stdout.strip()


def resync_linked_projects(affected_bundles: set[str] | None = None) -> list[str]:
    """重新同步所有（或受指定 bundles 影響的）已掛載專案，避免殘留壞掉的 symlink。"""
    synced: list[str] = []
    for item in core.read_projects():
        p = Path(item["path"])
        manifest = p / ".capa" / "linked-manifest.txt"
        if not (p.is_dir() and manifest.is_file()):
            continue
        ordered_bundles = core.normalize_bundles(item.get("bundles"))
        if affected_bundles is None or (set(ordered_bundles) & affected_bundles):
            try:
                run_setup("link", str(p), ordered_bundles)
                synced.append(item.get("name") or p.name)
            except Exception as exc:
                print(f"警告：重新同步專案 {p} 失敗：{exc}", file=sys.stderr)
    return synced


def parse_git_source_url(raw_url: str) -> tuple[str, str, str | None, str]:
    """
    解析使用者貼上的 GitHub / Git 網址或 owner/repo 簡寫。
    回傳 (clone_url, display_url, branch, subpath)。
    """
    s = raw_url.strip()
    if not s:
        raise ValueError("請輸入 GitHub 連結或 owner/repo")
    if s.startswith("-"):
        raise ValueError("不合法的連結格式")

    # 簡寫：owner/repo 或 owner/repo/subpath
    if re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/.*)?$", s) and "://" not in s:
        parts = s.strip("/").split("/")
        owner, repo = parts[0], parts[1].removesuffix(".git")
        subpath = "/".join(parts[2:])
        if subpath.endswith("/SKILL.md") or subpath == "SKILL.md":
            subpath = str(Path(subpath).parent).replace("\\", "/")
            if subpath == ".":
                subpath = ""
        display = f"https://github.com/{owner}/{repo}"
        return f"{display}.git", display, None, subpath

    parsed = urllib.parse.urlsplit(s)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise ValueError("僅支援 http:// 或 https:// 連結（或 owner/repo 簡寫）")

    host = parsed.netloc.lower()
    path_parts = [p for p in parsed.path.strip("/").split("/") if p]

    if host in ("github.com", "www.github.com"):
        if len(path_parts) < 2:
            raise ValueError("GitHub 連結格式不完整，範例：https://github.com/owner/repo")
        owner = path_parts[0]
        repo = path_parts[1].removesuffix(".git")
        display = f"https://github.com/{owner}/{repo}"
        clone_url = f"{display}.git"
        branch: str | None = None
        subpath = ""
        if len(path_parts) >= 4 and path_parts[2] in ("tree", "blob"):
            branch = urllib.parse.unquote(path_parts[3])
            rest = [urllib.parse.unquote(x) for x in path_parts[4:]]
            if path_parts[2] == "blob" and rest and rest[-1] == "SKILL.md":
                rest = rest[:-1]
            subpath = "/".join(rest)
        return clone_url, display, branch, subpath

    # 其他 HTTPS Git Repo（例如 GitLab 等）
    clean = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))
    clone_url = clean if clean.endswith(".git") else clean + ".git"
    display = clean.removesuffix(".git")
    return clone_url, display, None, ""


def clone_shallow(clone_url: str, dest: Path, branch: str | None = None) -> tuple[str, str]:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    cmd = ["git", "clone", "--depth", "1", "--single-branch"]
    if branch:
        cmd.extend(["--branch", branch])
    cmd.extend(["--", clone_url, str(dest)])
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)
    if proc.returncode != 0 and branch:
        # 若 branch 名稱含斜線導致解析偏差，退回預設分支再找子路徑
        shutil.rmtree(dest, ignore_errors=True)
        cmd2 = ["git", "clone", "--depth", "1", "--single-branch", "--", clone_url, str(dest)]
        proc = subprocess.run(cmd2, capture_output=True, text=True, env=env, timeout=60)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(f"無法抓取儲存庫：{err or 'git clone 失敗'}")

    commit_proc = subprocess.run(
        ["git", "-C", str(dest), "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    branch_proc = subprocess.run(
        ["git", "-C", str(dest), "rev-parse", "--abbrev-ref", "HEAD"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    commit = commit_proc.stdout.strip() if commit_proc.returncode == 0 else ""
    actual_branch = branch_proc.stdout.strip() if branch_proc.returncode == 0 else (branch or "")
    return actual_branch, commit


def scan_repo_skills(repo_dir: Path, subpath: str, default_repo_name: str) -> list[dict]:
    repo_resolved = repo_dir.resolve()
    scan_root = (repo_resolved / subpath).resolve() if subpath else repo_resolved
    if not scan_root.is_relative_to(repo_resolved):
        raise ValueError("連結子路徑不合法")
    if not scan_root.is_dir():
        # 若先前因為含斜線 branch 退回預設分支，試著掃整個 repo
        scan_root = repo_resolved

    _, existing_map = core.collect_skills()
    existing_sources: dict[str, str] = {}
    for s in core.collect_skills()[0]:
        existing_sources[s["id"]] = s["source"]

    skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv"}
    found_dirs: list[Path] = []
    for cur_root, dirnames, filenames in os.walk(scan_root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs and not d.startswith(".git"))
        if "SKILL.md" in filenames:
            found_dirs.append(Path(cur_root))

    # 若父目錄本身是 Skill 且子目錄也誤放範例 SKILL.md，保留所有候選並標註 subpath，由使用者自行勾選
    candidates: list[dict] = []
    used_ids: set[str] = set()
    for skill_dir in sorted(found_dirs, key=lambda p: p.as_posix().lower()):
        rel = skill_dir.relative_to(repo_resolved).as_posix()
        raw_id = default_repo_name if rel == "." else skill_dir.name
        sid = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_id).strip("-.") or "imported-skill"
        if sid in used_ids:
            parent_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", skill_dir.parent.name).strip("-.")
            sid = f"{parent_slug}-{sid}" if parent_slug else f"{sid}-{len(used_ids) + 1}"
        used_ids.add(sid)

        skill_md = skill_dir / "SKILL.md"
        name, desc = core.parse_skill_meta(skill_md)
        preview = skill_md.read_text(encoding="utf-8", errors="replace")[:12000]
        candidates.append(
            {
                "id": sid,
                "name": name,
                "description": desc,
                "subpath": rel,
                "hasScripts": core.detect_has_scripts(skill_dir),
                "alreadyInstalled": existing_sources.get(sid),
                "preview": preview,
            }
        )
    return candidates


def inspect_external_url(raw_url: str) -> dict:
    cleanup_inspect_sessions()
    clone_url, display_url, branch, subpath = parse_git_source_url(raw_url)
    repo_name = display_url.rstrip("/").split("/")[-1].removesuffix(".git") or "skill"

    tmp_dir = Path(tempfile.mkdtemp(prefix="capa_inspect_"))
    repo_dir = tmp_dir / "repo"
    try:
        actual_branch, commit = clone_shallow(clone_url, repo_dir, branch)
        candidates = scan_repo_skills(repo_dir, subpath, repo_name)
        repo_resolved = repo_dir.resolve()
        scan_root = (repo_resolved / subpath).resolve() if subpath else repo_resolved
        if not scan_root.is_relative_to(repo_resolved) or not scan_root.is_dir():
            scan_root = repo_resolved
        plugin_info = detect_plugin_info(repo_resolved, scan_root, display_url)
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise

    session_id = uuid.uuid4().hex
    with INSPECT_LOCK:
        INSPECT_SESSIONS[session_id] = {
            "tmpDir": str(tmp_dir),
            "repoDir": str(repo_dir),
            "cloneUrl": clone_url,
            "repoUrl": display_url,
            "branch": actual_branch,
            "commit": commit,
            "candidates": {c["subpath"]: c for c in candidates},
            "createdAt": time.time(),
        }

    return {
        "ok": True,
        "sessionId": session_id,
        "repoUrl": display_url,
        "branch": actual_branch,
        "commit": commit,
        "pluginInfo": plugin_info,
        "skills": candidates,
    }


def install_from_session(
    session_id: str,
    selected_subpaths: list[str],
    target_bundles: list[str],
    overwrite: bool = False,
) -> dict:
    cleanup_inspect_sessions()
    with INSPECT_LOCK:
        session = INSPECT_SESSIONS.get(session_id)
    if not session:
        raise ValueError("預覽工作階段已過期，請重新展開連結")
    if not selected_subpaths:
        raise ValueError("請至少勾選一個要安裝的 Skill")

    repo_dir = Path(session["repoDir"]).resolve()
    ext_root = core.get_external_skills_dir()
    ext_root.mkdir(parents=True, exist_ok=True)
    ext_manifest = core.load_external_manifest()
    all_skills, _ = core.collect_skills()
    existing_sources = {s["id"]: s["source"] for s in all_skills}

    installed: list[str] = []
    skipped: list[str] = []
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for sp in selected_subpaths:
        cand = session["candidates"].get(sp)
        if not cand:
            continue
        sid = cand["id"]
        if not SKILL_ID_RE.match(sid):
            skipped.append(f"{sid}（名稱格式不合法）")
            continue

        existing_src = existing_sources.get(sid)
        if existing_src in ("public", "private"):
            skipped.append(f"{sid}（已存在於 {existing_src} Repo）")
            continue
        dest = ext_root / sid
        if dest.exists():
            if not overwrite:
                skipped.append(f"{sid}（外部區已安裝）")
                continue
            shutil.rmtree(dest)

        src_dir = (repo_dir / sp).resolve() if sp != "." else repo_dir
        if not src_dir.is_relative_to(repo_dir) or not src_dir.is_dir():
            skipped.append(f"{sid}（找不到來源目錄）")
            continue

        shutil.copytree(src_dir, dest, ignore=COPY_IGNORE)
        # 針對 GitHub 子路徑精準抓出該 Skill 自身的最新 commit，避免日後大 Monorepo 誤報更新
        sp_commit = session["commit"]
        sp_date = ""
        up = fetch_upstream_latest_commit(session["repoUrl"], session["branch"], sp)
        if up.get("ok") and up.get("commit"):
            sp_commit = up["commit"]
            sp_date = up.get("date") or ""
        ext_manifest[sid] = {
            "repoUrl": session["repoUrl"],
            "cloneUrl": session["cloneUrl"],
            "branch": session["branch"],
            "subpath": sp,
            "commit": sp_commit,
            "commitDate": sp_date,
            "installedAt": now_str,
        }
        installed.append(sid)

    if installed:
        core.save_external_manifest(ext_manifest)

    affected_bundles: set[str] = set()
    clean_targets = [b.strip() for b in target_bundles if str(b).strip()]
    if installed and clean_targets:
        bundles_cfg = core.load_bundles()
        changed = False
        for bid in clean_targets:
            if bid in bundles_cfg:
                for sid in installed:
                    if sid not in bundles_cfg[bid]["skills"]:
                        bundles_cfg[bid]["skills"].append(sid)
                        changed = True
                        affected_bundles.add(bid)
        if changed:
            core.save_bundles(bundles_cfg)

    synced = resync_linked_projects(affected_bundles) if affected_bundles else []
    return {"installed": installed, "skipped": skipped, "syncedProjects": synced}


def restore_missing_external_skills() -> dict:
    ext_manifest = core.load_external_manifest()
    _, existing_map = core.collect_skills()
    ext_root = core.get_external_skills_dir()
    ext_root.mkdir(parents=True, exist_ok=True)

    missing_by_repo: dict[tuple[str, str], list[tuple[str, dict]]] = {}
    for sid, meta in ext_manifest.items():
        if sid in existing_map:
            continue
        if not isinstance(meta, dict) or not meta.get("repoUrl"):
            continue
        clone_url = meta.get("cloneUrl") or (meta["repoUrl"].rstrip("/") + ".git")
        branch = str(meta.get("branch") or "")
        missing_by_repo.setdefault((clone_url, branch), []).append((sid, meta))

    if not missing_by_repo:
        return {"restored": [], "failed": [], "syncedProjects": []}

    restored: list[str] = []
    failed: list[str] = []

    for (clone_url, branch), entries in missing_by_repo.items():
        tmp_dir = Path(tempfile.mkdtemp(prefix="capa_restore_"))
        repo_dir = tmp_dir / "repo"
        try:
            clone_shallow(clone_url, repo_dir, branch or None)
            repo_resolved = repo_dir.resolve()
            for sid, meta in entries:
                if not SKILL_ID_RE.match(sid):
                    failed.append(f"{sid}（名稱不合法）")
                    continue
                sp = str(meta.get("subpath") or ".")
                src_dir = (repo_resolved / sp).resolve() if sp != "." else repo_resolved
                if not src_dir.is_relative_to(repo_resolved) or not (src_dir / "SKILL.md").is_file():
                    failed.append(f"{sid}（來源路徑 {sp} 不存在）")
                    continue
                dest = ext_root / sid
                if dest.exists():
                    shutil.rmtree(dest)
                shutil.copytree(src_dir, dest, ignore=COPY_IGNORE)
                restored.append(sid)
        except Exception as exc:
            for sid, _ in entries:
                failed.append(f"{sid}（{exc}）")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    synced = resync_linked_projects() if restored else []
    return {"restored": restored, "failed": failed, "syncedProjects": synced}


def promote_external_skill(skill_id: str, target_repo: str) -> dict:
    if not SKILL_ID_RE.match(skill_id):
        raise ValueError("不合法的 Skill 名稱")
    ext_root = core.get_external_skills_dir().resolve()
    src_dir = (ext_root / skill_id).resolve()
    if not src_dir.is_relative_to(ext_root) or not (src_dir / "SKILL.md").is_file():
        raise ValueError(f"找不到外部安裝區中的 Skill：{skill_id}")

    if target_repo == "public":
        dest_root = core.get_public_skills_dir()
    elif target_repo == "private":
        priv_skills = core.get_private_skills_dir()
        if not priv_skills:
            raise ValueError("尚未設定 PRIVATE_REPO_DIR（KnowRepo），無法收錄至私人 Repo")
        dest_root = priv_skills
    else:
        raise ValueError("目標 Repo 必須為 public 或 private")

    dest_root.mkdir(parents=True, exist_ok=True)
    dest_dir = (dest_root / skill_id).resolve()
    if not dest_dir.is_relative_to(dest_root.resolve()):
        raise ValueError("目標路徑不合法")
    if dest_dir.exists():
        raise ValueError(f"目標 Repo 已存在同名 Skill：{skill_id}")

    ext_manifest = core.load_external_manifest()
    meta = ext_manifest.get(skill_id) or {}

    shutil.copytree(src_dir, dest_dir, ignore=COPY_IGNORE)

    # 非 eso- 自製技能自動產生 SOURCE.md，確保通過 CI 規範檢查
    if not skill_id.startswith("eso-") and not (dest_dir / "SOURCE.md").is_file():
        today = datetime.now().strftime("%Y-%m-%d")
        lines = [
            f"# {skill_id} Source",
            "",
            f"- **Repository**: {meta.get('repoUrl') or 'External import'}",
            f"- **Path**: `{meta.get('subpath') or '.'}`",
        ]
        if meta.get("branch"):
            lines.append(f"- **Branch**: `{meta['branch']}`")
        if meta.get("commit"):
            lines.append(f"- **Commit**: `{meta['commit']}`")
        lines.append(f"- **Imported**: {today}")
        (dest_dir / "SOURCE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 清除外部快取與清單紀錄
    shutil.rmtree(src_dir)
    if skill_id in ext_manifest:
        ext_manifest.pop(skill_id, None)
        core.save_external_manifest(ext_manifest)

    # 若升格為 public，順手將個人 bundles 中同名的公開預設 bundle 同步回公版 bundles.json
    if target_repo == "public":
        personal_bundles = core.load_bundles()
        public_bundles = core.load_public_bundles()
        pub_changed = False
        for bid, cfg in personal_bundles.items():
            if skill_id in cfg.get("skills", []) and bid in public_bundles:
                if skill_id not in public_bundles[bid]["skills"]:
                    public_bundles[bid]["skills"].append(skill_id)
                    pub_changed = True
        if pub_changed:
            core._write_json(core.get_public_bundles_file(), {"bundles": public_bundles})

    synced = resync_linked_projects()
    return {"targetPath": str(dest_dir), "syncedProjects": synced}


def delete_skill_everywhere(skill_id: str) -> dict:
    if not SKILL_ID_RE.match(skill_id):
        raise ValueError("不合法的 Skill 名稱")

    skills, _ = core.collect_skills()
    target_skill = next((s for s in skills if s["id"] == skill_id), None)
    if not target_skill:
        raise ValueError(f"找不到 Skill：{skill_id}")

    source = target_skill["source"]
    skill_path = Path(target_skill["path"]).resolve()

    if not core.is_library_skill(skill_path):
        raise ValueError("安全檢查失敗：目標路徑不在合法的 Skill 總庫內")

    # 1. 刪除實體資料夾
    shutil.rmtree(skill_path)

    # 2. 若為外部 Skill，移出 external-skills.json
    if source == "external":
        ext_manifest = core.load_external_manifest()
        if skill_id in ext_manifest:
            ext_manifest.pop(skill_id, None)
            core.save_external_manifest(ext_manifest)

    # 3. 從個人 bundles.json（若為 public，亦同步從公版 bundles.json）移除參照
    affected_bundles: set[str] = set()
    bundles_cfg = core.load_bundles()
    bundles_changed = False
    for bid, cfg in bundles_cfg.items():
        if skill_id in cfg.get("skills", []):
            cfg["skills"] = [s for s in cfg["skills"] if s != skill_id]
            affected_bundles.add(bid)
            bundles_changed = True
    if bundles_changed:
        core.save_bundles(bundles_cfg)

    if source == "public":
        pub_bundles = core.load_public_bundles()
        pub_changed = False
        for bid, cfg in pub_bundles.items():
            if skill_id in cfg.get("skills", []):
                cfg["skills"] = [s for s in cfg["skills"] if s != skill_id]
                pub_changed = True
        if pub_changed:
            core._write_json(core.get_public_bundles_file(), {"bundles": pub_bundles})

    # 4. 自動重刷所有已掛載專案，確保不留任何指向已刪 Skill 的壞 symlink
    synced = resync_linked_projects(None)
    return {
        "deletedId": skill_id,
        "source": source,
        "removedFromBundles": sorted(affected_bundles),
        "syncedProjects": synced,
    }


def check_skills_updates(skill_ids: list[str] | None = None) -> dict:
    """並發檢查所有具上游網址的 Skills（含外部快取與有 SOURCE.md 的 Repo Skills）。"""
    all_skills, _ = core.collect_skills()
    id_filter = set(skill_ids) if skill_ids else None
    targets = [
        s
        for s in all_skills
        if s.get("hasUpstream") and (id_filter is None or s["id"] in id_filter)
    ]

    def check_one(skill: dict) -> tuple[str, dict]:
        info = skill.get("sourceInfo") or {}
        repo_url = str(info.get("repoUrl") or "")
        branch = str(info.get("branch") or "")
        subpath = str(info.get("subpath") or ".")
        local_commit = str(info.get("commit") or "").strip()
        local_date = str(info.get("commitDate") or info.get("importedAt") or skill.get("updatedAt") or "")

        up = fetch_upstream_latest_commit(repo_url, branch, subpath)
        if not up.get("ok"):
            return skill["id"], {
                "status": "error",
                "error": up.get("error") or "查詢失敗",
                "localCommit": local_commit,
            }

        up_commit = str(up.get("commit") or "")
        up_date = str(up.get("date") or "")
        up_msg = str(up.get("message") or "")

        if local_commit and up_commit:
            same = up_commit.lower().startswith(local_commit.lower()) or local_commit.lower().startswith(up_commit.lower())
            if same:
                has_update = False
            elif up_date and local_date and up_date < local_date:
                # 若 local_commit 為舊版全 Repo HEAD 而該子路徑最後提交早於收錄日，避免誤報
                has_update = False
            else:
                has_update = True
        elif up_date and local_date:
            has_update = up_date > local_date
        else:
            has_update = bool(up_commit and up_commit != local_commit)

        return skill["id"], {
            "status": "update_available" if has_update else "up_to_date",
            "hasUpdate": has_update,
            "localCommit": local_commit,
            "upstreamCommit": up_commit,
            "upstreamDate": up_date,
            "upstreamMessage": up_msg,
            "source": skill["source"],
            "localModifications": str(info.get("localModifications") or ""),
        }

    results: dict[str, dict] = {}
    if targets:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            for sid, res in ex.map(check_one, targets):
                results[sid] = res

    updates_count = sum(1 for r in results.values() if r.get("hasUpdate"))
    return {
        "ok": True,
        "checkedCount": len(results),
        "updatesCount": updates_count,
        "results": results,
    }


UPDATE_LOCK = threading.Lock()


def update_git(root, *args):
    proc = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, timeout=120,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if proc.returncode:
        raise RuntimeError(f"git {args[0]} 失敗，請檢查分支、遠端與權限")
    return proc.stdout.strip()


def update_target(skill):
    if skill["source"] == "external":
        manifest = core.get_external_manifest_path()
        if manifest == core.get_local_external_file():
            return None
        root = manifest.parent.parent
        path = manifest.relative_to(root).as_posix()
        if not (root / ".git").exists() or not update_git(root, "ls-files", "--", path):
            return None
        return root, path
    dest = Path(skill["path"])
    root = next((p for p in dest.parents if (p / ".git").exists()), dest.parent.parent)
    return root, dest.relative_to(root).as_posix()


def prepare_push(root):
    if not (root / ".git").exists():
        raise ValueError("找不到對應的 Git 儲存庫")
    branch = update_git(root, "symbolic-ref", "--short", "HEAD")
    remote = update_git(root, "config", "--get", f"branch.{branch}.remote")
    ref = update_git(root, "config", "--get", f"branch.{branch}.merge")
    head = update_git(root, "rev-parse", "HEAD")
    if head != update_git(root, "rev-parse", "@{upstream}"):
        raise ValueError("分支與上游不同步，請先處理尚未同步的提交")
    return remote, ref, head


def update_skills_from_upstream(ids):
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and SKILL_ID_RE.fullmatch(i) for i in ids):
        raise ValueError("請指定有效的 Skill 名稱")
    if not UPDATE_LOCK.acquire(blocking=False):
        raise ValueError("已有更新正在進行")
    try:
        return run_skill_updates(list(dict.fromkeys(ids)))
    finally:
        UPDATE_LOCK.release()


def run_skill_updates(ids):
    skills = {s["id"]: s for s in core.collect_skills()[0]}
    repos, updated, errors, pushed = {}, [], [], []
    today = datetime.now().strftime("%Y-%m-%d")
    for sid in ids:
        try:
            skill = skills.get(sid)
            if not skill or not skill.get("hasUpstream"):
                raise ValueError("找不到上游來源")
            target = update_target(skill)
            if target:
                root, path = target
                if root not in repos:
                    repos[root] = (prepare_push(root), set(), set())
                _, paths, dates = repos[root]
                if path not in paths and update_git(root, "status", "--porcelain", "--untracked-files=all", "--", path):
                    raise ValueError("有本機變更，已略過以免覆蓋")
            info = skill["sourceInfo"]
            before = (info.get("importedAt") or info.get("installedAt") or skill["updatedAt"])[:10]
            result = update_skill_from_upstream(skill, today)
            updated.append(result)
            if target:
                paths.add(path)
                dates.add(f"{before} → {today}")
        except Exception as exc:
            errors.append(f"{sid}：{exc}")

    for root, ((remote, ref, head), paths, dates) in repos.items():
        if not paths:
            continue
        stage = "已更新本機，未提交"
        try:
            if update_git(root, "rev-parse", "HEAD") != head:
                raise ValueError("更新期間分支已變動")
            if not update_git(root, "status", "--porcelain", "--", *sorted(paths)):
                continue
            update_git(root, "add", "--intent-to-add", "--", *sorted(paths))
            update_git(root, "commit", "--only", "-m", "\n".join(sorted(dates)), "--", *sorted(paths))
            stage = "已提交，未確認推送成功"
            commit = update_git(root, "rev-parse", "HEAD")
            update_git(root, "push", "--", remote, f"{commit}:{ref}")
            pushed.append(root.name)
        except Exception as exc:
            errors.append(f"{root.name} {stage}：{exc}")
    synced = []
    if updated:
        try:
            synced = resync_linked_projects(None)
        except Exception as exc:
            errors.append(f"掛載同步失敗：{exc}")
    return {"updated": updated, "errors": errors, "pushed": pushed, "syncedProjects": synced}


def ignore_other_skills(directory, names):
    ignored = set(COPY_IGNORE(directory, names))
    for name in names:
        if (Path(directory) / name / "SKILL.md").is_file():
            ignored.add(name)
    return ignored


def check_ignored_files(dest: Path, replacement: Path) -> None:
    """只允許更新後仍會原樣保留的忽略檔，包含全域忽略的 .gitignore。"""
    files = subprocess.check_output(
        ["git", "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", "."],
        cwd=dest, timeout=30,
    )
    for raw in files.split(b"\0"):
        if not raw:
            continue
        name = os.fsdecode(raw)
        local, incoming = dest / name, replacement / name
        if (local.is_symlink() or not local.is_file() or not incoming.is_file()
                or not filecmp.cmp(local, incoming, shallow=False)):
            raise ValueError(f"更新會覆蓋或移除本機忽略檔 {name}，已略過")


def update_skill_from_upstream(skill: dict, today: str) -> dict:
    skill_id = skill["id"]
    info = skill.get("sourceInfo") or {}
    repo_url = str(info.get("repoUrl") or "").strip()
    if not repo_url:
        raise ValueError(f"Skill '{skill_id}' 未記錄上游 Repository 網址，無法自動更新")

    source = skill["source"]
    dest_dir = Path(skill["path"]).resolve()
    if Path(skill["path"]).is_symlink() or not core.is_library_skill(dest_dir):
        raise ValueError("安全檢查失敗：目標目錄不在合法總庫內")

    clone_url = str(info.get("cloneUrl") or (repo_url.rstrip("/") + ".git"))
    branch = str(info.get("branch") or "") or None
    subpath = str(info.get("subpath") or ".")
    local_mod = str(info.get("localModifications") or "")

    tmp_dir = Path(tempfile.mkdtemp(prefix="capa_update_"))
    repo_dir = tmp_dir / "repo"
    try:
        actual_branch, head_commit = clone_shallow(clone_url, repo_dir, branch)
        repo_resolved = repo_dir.resolve()
        src_dir = (repo_resolved / subpath).resolve() if subpath != "." else repo_resolved
        if not src_dir.is_relative_to(repo_resolved) or not (src_dir / "SKILL.md").is_file():
            raise ValueError(f"上游儲存庫找不到路徑 '{subpath}/SKILL.md'")

        up = fetch_upstream_latest_commit(repo_url, actual_branch, subpath)
        new_commit = (up.get("commit") if up.get("ok") else "") or head_commit
        new_date = (up.get("date") if up.get("ok") else "") or datetime.now().strftime("%Y-%m-%d")

        if any(p.is_symlink() for p in src_dir.rglob("*")):
            raise ValueError("上游包含符號連結，已略過")
        with tempfile.TemporaryDirectory(dir=dest_dir.parent, prefix=".update-") as work:
            replacement = Path(work) / "new"
            shutil.copytree(src_dir, replacement, ignore=ignore_other_skills)
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            if source == "external":
                ext_manifest = core.load_external_manifest()
                ext_manifest[skill_id] = {
                    "repoUrl": repo_url,
                    "cloneUrl": clone_url,
                    "branch": actual_branch,
                    "subpath": subpath,
                    "commit": new_commit,
                    "commitDate": new_date,
                    "installedAt": now_str,
                }
            else:
                # 更新或補回 SOURCE.md，保留原本的 Local Modifications 備註
                lines = [
                    f"# {skill_id} Source",
                    "",
                    f"- **Repository**: {repo_url}",
                    f"- **Path**: `{subpath}`",
                    f"- **Branch**: `{actual_branch}`",
                    f"- **Commit**: `{new_commit}`",
                    f"- **Updated**: {today}",
                ]
                if local_mod:
                    lines.append(f"- **Local Modifications**: {local_mod}")
                (replacement / "SOURCE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

            if source != "external":
                check_ignored_files(dest_dir, replacement)
            backup = dest_dir.with_name(f".backup-{uuid.uuid4().hex}")
            dest_dir.rename(backup)
            try:
                replacement.rename(dest_dir)
                if source == "external":
                    core.save_external_manifest(ext_manifest)
            except Exception:
                if dest_dir.exists():
                    dest_dir.rename(replacement)
                backup.rename(dest_dir)
                raise
            shutil.rmtree(backup, ignore_errors=True)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return {
        "skillId": skill_id,
        "source": source,
        "commit": new_commit,
        "date": new_date,
    }


def pick_folder_cross_platform() -> str:
    if sys.platform == "darwin":
        proc = subprocess.run(
            ["osascript", "-e", 'POSIX path of (choose folder with prompt "選擇資料夾")'],
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip().rstrip("/") if proc.returncode == 0 else ""

    if sys.platform == "win32":
        ps_cmd = (
            "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$f.Description = '選擇資料夾'; "
            "if ($f.ShowDialog() -eq 'OK') { Write-Output $f.SelectedPath }"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, encoding="utf-8", errors="replace"
        )
        return proc.stdout.strip() if proc.returncode == 0 else ""

    if shutil.which("zenity"):
        proc = subprocess.run(["zenity", "--file-selection", "--directory"], capture_output=True, text=True)
        return proc.stdout.strip() if proc.returncode == 0 else ""
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        selected = filedialog.askdirectory(title="選擇資料夾")
        root.destroy()
        return selected or ""
    except Exception:
        return ""


def get_private_site() -> Path | None:
    """回傳 KnowRepo 的位置。沒有設定或裡面沒有網頁時為 None。"""
    private = core.get_private_dir()
    return private.resolve() if private and (private / "index.html").is_file() else None


def site_pages() -> dict[str, tuple[str, str]]:
    """缺少私人庫時入口仍可用，並記住啟用後要前往的頁面。"""
    private = get_private_site()
    board = private and (private / BOARD / "index.html").is_file()
    return {
        "hub": ("掛載管理", "/"),
        "knowledge": ("知識庫", PRIVATE_URL if private else "/?enable=knowledge"),
        "board": ("便簽板", PRIVATE_URL + BOARD if board else "/?enable=board"),
    }


# 各頁自己的固定頁首用 --site-nav-h 讓出位置，沒有切換列時是 0
SITE_NAV_STYLE = """<style>
:root { --site-nav-h: 40px; }
#siteNav { position: sticky; top: 0; z-index: 50; flex: none; box-sizing: border-box; height: var(--site-nav-h);
  display: flex; align-items: stretch; gap: 4px; padding: 0 12px; background: #0f172a;
  font: 600 14px/1 -apple-system, BlinkMacSystemFont, "PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif; }
#siteNav a { display: flex; align-items: center; padding: 0 12px; color: #b6c2d4; text-decoration: none; white-space: nowrap;
  border-block: 3px solid transparent; }
#siteNav a:hover { color: #fff; }
#siteNav a[aria-current] { color: #fff; border-bottom-color: #60a5fa; }
#siteNav span { margin-left: auto; align-self: center; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  line-height: 1.5; color: #fcd34d; }
#siteNav a:focus-visible { outline: 2px solid #93c5fd; outline-offset: -4px; border-radius: 6px; }
@media print { #siteNav { display: none; } }
</style>"""


def add_site_nav(raw: bytes, url_path: str, notice: str = "") -> bytes:
    """在頁面最上方加上切換列。頁面檔案不必知道有哪些其他頁面，單獨開啟時也不會有失效的連結。"""
    pages = site_pages()
    current = "hub"
    if url_path.startswith(PRIVATE_URL):
        current = "board" if url_path.startswith(PRIVATE_URL + BOARD) else "knowledge"
    links = "".join(
        f'<a href="{path}"{" aria-current=page" if page == current else ""}>{title}</a>'
        for page, (title, path) in pages.items()
    )
    if notice:
        notice = html.escape(notice)
        links += f'<span role="status" title="{notice}">{notice}</span>'
    nav = f'{SITE_NAV_STYLE}<nav id="siteNav" aria-label="切換頁面">{links}</nav>'.encode("utf-8")
    return re.sub(rb"<body\b[^>]*>", lambda match: match.group() + nav, raw, count=1, flags=re.IGNORECASE)


NO_PRIVATE_SITE = "找不到 KnowRepo 的這個網頁。請確認 CapaRepo 的 .local.env 有設定 PRIVATE_REPO_DIR，而且那個資料夾裡有它的 index.html。"
_private_api: dict[Path, tuple[dict, Callable]] = {}
_private_api_lock = threading.Lock()


def load_private_api(private: Path) -> Callable:
    """載入 KnowRepo 的 API，程式改過就重新載入。失敗時不記住，修好後重新整理就能用。"""
    with _private_api_lock:
        state = scripts_state(private / "scripts")
        if _private_api.get(private, (None,))[0] != state:
            spec = importlib.util.spec_from_file_location("knowrepo_api", private / "scripts" / "serve.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            # A local library can live on another disk.
            module.CAPA_DIR = core.CAPA_ROOT
            _private_api[private] = (state, module.handle_api)
        return _private_api[private][1]


def auto_start_state(server) -> dict:
    """頁面上「開機後自動啟動」的開關，只有 macOS 有。"""
    # 指定其他埠時不碰已經裝好的服務。沒有 by_launchd 是啟動程式還沒換成新版，重新啟動後才能用
    if sys.platform != "darwin" or os.environ.get("CAPA_HUB_PORT") or not hasattr(server, "by_launchd"):
        return {"supported": False}
    import web_service

    return {
        "supported": True,
        "on": server.by_launchd and web_service.plist_path(True).exists(),
        "switching": server.switching,
        "error": server.auto_start_error,
    }


def switch_auto_start(server, on: bool) -> dict:
    if not isinstance(on, bool) or not auto_start_state(server)["supported"]:
        raise ValueError("這裡不能切換自動啟動。")
    import web_service

    if server.by_launchd:
        web_service.set_auto_start(on, server.server_port)
    elif on:
        server.switching = True  # 要先讓出埠才能裝，由 main 接手
    return auto_start_state(server)


class HubHandler(BaseHTTPRequestHandler):
    def send_json(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def is_foreign_request(self) -> bool:
        # 擋下其他網站與 DNS rebinding 的請求，否則開著的網頁就能操作這裡，包含公開筆記、推送 GitHub，
        # 以及寫入會被 Agent 當成交辦內容的便簽
        port = self.server.server_port
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0].lower() not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        if any(origin.lower() != f"http://{hosts[0].lower()}" for origin in self.headers.get_all("Origin") or []):
            return True
        # 別站用 <script> 或 <img> 讀取時沒有 Origin，只能靠這兩個標頭分辨。點連結過來的照常開啟，
        # 但 iframe 也算這一種，所以 API 不放行
        site = self.headers.get("Sec-Fetch-Site", "none")
        opens_page = self.headers.get("Sec-Fetch-Mode") == "navigate" and not self.path.startswith(
            ("/api/", PRIVATE_URL + "api/"))
        return site not in ("none", "same-origin") and not opens_page

    def refuse_foreign_request(self) -> bool:
        if not self.is_foreign_request():
            return False
        # 先收掉送來的內容再回應，否則連線直接重置，對方看不到原因
        self.rfile.read(min(max(0, int(self.headers.get("Content-Length") or 0)), 1024 * 1024))
        self.send_json(403, {"ok": False, "error": "請從本機管理面板操作。"})
        return True

    def build_state(self) -> dict:
        items = core.read_projects()
        bundles_cfg = core.load_bundles()
        skills, skill_map = core.collect_skills()
        ext_manifest = core.load_external_manifest()

        # 為每個 Skill 附帶其目前歸屬的 Bundles 清單
        skill_to_bundles: dict[str, list[str]] = {}
        for bid, cfg in bundles_cfg.items():
            for sid in cfg.get("skills", []):
                skill_to_bundles.setdefault(sid, []).append(bid)
        for s in skills:
            s["bundles"] = skill_to_bundles.get(s["id"], [])

        missing_external = [
            sid for sid in ext_manifest if sid not in skill_map
        ]

        # 保留 default 排第一位
        ordered_bundle_ids = ["default"] + [b for b in bundles_cfg if b != "default"]

        # 極速純目錄名盤點（~5ms），讓首頁與按鈕即時顯示待整理徽章
        audit_quick = local_audit.audit_local_skills_summary()

        state = {
            "ok": True,
            "configPath": str(core.get_projects_config_path()),
            "bundlesPath": str(core.get_active_bundles_path()),
            "externalManifestPath": str(core.get_external_manifest_path()),
            "hasPrivateRepo": core.get_private_dir() is not None,
            "hasPrivateSite": get_private_site() is not None,
            "missingPrivate": bool(core.load_local_env().get("PRIVATE_REPO_DIR")) and not get_private_site(),
            "bundles": ordered_bundle_ids,
            "bundlesDetail": bundles_cfg,
            "skills": skills,
            "missingExternalCount": len(missing_external),
            "missingExternalIds": sorted(missing_external),
            "localAuditSummary": audit_quick,
            "projects": enrich_projects(items),
            "aiRules": ai_rules.status(),
            "autoStart": auto_start_state(self.server),
        }
        notices = core.consume_migration_notices()
        if notices:
            state["migrationNotice"] = "；".join(notices)
        return state

    def send_file(self, target: Path, url_path: str, frame_options: str = "SAMEORIGIN") -> None:
        suffix = target.suffix.lower()
        ctype = TEXT_TYPES.get(suffix) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        raw = target.read_bytes()
        if ctype == "text/html":
            raw = add_site_nav(raw, url_path, getattr(self.server, "notice", ""))
        if ctype.startswith("text/") or suffix in TEXT_TYPES:
            ctype = f"{ctype}; charset=utf-8"

        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("X-Frame-Options", frame_options)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def serve_folder(self, root: Path, base_url: str, url_path: str) -> None:
        root = root.resolve()
        parts = urllib.parse.unquote(url_path[len(base_url):]).lstrip("/")
        target = (root / parts).resolve()
        if not target.is_relative_to(root):
            self.send_error(403, "Forbidden")
            return

        if target.is_dir():
            if not url_path.endswith("/"):
                self.send_response(302)
                self.send_header("Location", url_path + "/")
                self.end_headers()
                return
            target = (target / "index.html").resolve()
            if not target.is_relative_to(root):
                self.send_error(403, "Forbidden")
                return

        # 隱藏檔可能有憑證，例如 .git/config
        relative = target.relative_to(root)
        if (not target.is_file() or any(part.startswith(".") for part in relative.parts)
                or relative.parts[0].lower() in ("private-config", "private-skills", "scripts")):
            self.send_error(404, "Not found")
            return
        self.send_file(target, url_path)

    def serve_knowledge(self, url_path: str) -> bool:
        """處理知識庫與便簽板的網址，不是這兩種時回傳 False。"""
        if url_path in ("/knowledge", "/knowledge/", PRIVATE_URL.rstrip("/")):
            self.send_response(302)
            self.send_header("Location", PRIVATE_URL)
            self.end_headers()
            return True
        if url_path.startswith("/knowledge/"):
            self.send_json(404, {"ok": False, "error": "舊版公開區已移除。請從知識庫開啟網站。"})
            return True
        if not url_path.startswith(PRIVATE_URL):
            return False

        private = get_private_site()
        if self.command == "GET" and url_path in (PRIVATE_URL, PRIVATE_URL + BOARD) and (
                not private or (url_path.endswith(BOARD) and not (private / BOARD / "index.html").is_file())):
            self.send_response(302)
            self.send_header("Location", "/?enable=" + ("knowledge" if url_path == PRIVATE_URL else "board"))
            self.end_headers()
        elif not private:
            self.send_json(404, {"ok": False, "error": NO_PRIVATE_SITE})
        elif url_path.startswith(PRIVATE_URL + "api/"):
            # Old libraries wrote public notes into CapaRepo from these endpoints.
            if url_path.split("/")[-1] in ("sync", "publish", "publish-info", "toggle-visibility"):
                self.send_json(410, {"ok": False, "error": "請重新整理知識庫並使用新版發布功能。"})
                return True
            try:
                handle_api = load_private_api(private)
            except Exception as exc:
                self.send_json(500, {"ok": False, "error": f"KnowRepo 的 serve.py 無法載入：{type(exc).__name__}: {exc}"})
                return True
            handle_api(self, self.path[len(PRIVATE_URL) - 1:])
        elif self.command == "GET":
            rel = urllib.parse.unquote(url_path[len(PRIVATE_URL):])
            if rel in ("", "index.html") and (private / "scripts/build-index.py").is_file():
                # Restored libraries may contain the retired dual-push UI.
                reader = core.CAPA_ROOT / "templates/knowrepo/index.html"
                self.send_file(reader if reader.is_file() else private / "index.html", url_path)
            else:
                self.serve_folder(private, PRIVATE_URL, url_path)
        else:
            self.send_json(404, {"ok": False, "error": "Not found"})
        return True

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        url_path = parsed.path

        if self.refuse_foreign_request() or self.serve_knowledge(url_path):
            return

        if url_path in ("/", "/index.html"):
            self.send_file(HTML_FILE, url_path, "DENY")
            return
        if url_path in ("/publishing.js", "/publishing.css"):
            self.send_file(SCRIPT_DIR / url_path[1:], url_path, "DENY")
            return
        if url_path == "/knowrepo-setup.js":
            self.send_file(SCRIPT_DIR / "knowrepo-setup.js", url_path, "DENY")
            return

        if url_path == "/api/projects":
            self.send_json(200, self.build_state())
            return

        if url_path == "/api/skills/readme":
            qs = urllib.parse.parse_qs(parsed.query)
            sid = (qs.get("id") or [""])[0].strip()
            _, skill_map = core.collect_skills()
            skill_dir = skill_map.get(sid)
            if not skill_dir or not (skill_dir / "SKILL.md").is_file():
                self.send_json(404, {"ok": False, "error": f"找不到 Skill：{sid}"})
                return
            content = (skill_dir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
            self.send_json(200, {"ok": True, "id": sid, "content": content})
            return

        if url_path == "/api/plugins":
            qs = urllib.parse.parse_qs(parsed.query)
            tool = (qs.get("tool") or [""])[0].strip() or None
            force = (qs.get("force") or ["0"])[0] == "1"
            try:
                self.send_json(200, pm.list_plugins(tool, force=force))
            except Exception as exc:
                self.send_json(400 if isinstance(exc, ValueError) else 500, {"ok": False, "error": str(exc)})
            return

        if url_path == "/api/audit/local-skills":
            qs = urllib.parse.parse_qs(parsed.query)
            with_plugins = (qs.get("withPlugins") or ["0"])[0] == "1"
            plugin_skill_map: dict[str, list[str]] | None = None
            if with_plugins:
                try:
                    plugin_skill_map = pm.build_enabled_plugin_skill_map(pm.list_plugins())
                except Exception:
                    plugin_skill_map = {}
            self.send_json(200, local_audit.audit_local_skills(plugin_skill_map))
            return

        self.send_json(404, {"ok": False, "error": "Not found"})

    def do_PATCH(self):
        if not self.refuse_foreign_request() and not self.serve_knowledge(urllib.parse.urlsplit(self.path).path):
            self.send_json(404, {"ok": False, "error": "Not found"})

    def do_POST(self):
        url_path = urllib.parse.urlsplit(self.path).path
        if self.refuse_foreign_request() or self.serve_knowledge(url_path):
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self.send_json(400, {"ok": False, "error": "Invalid JSON"})
            return

        try:
            if url_path.startswith(("/api/knowrepo/", "/api/publishing/")) or url_path in (
                    "/api/ai-rules", "/api/auto-start", "/api/skills/update-from-upstream"):
                host = self.headers.get("Host", "")
                port = self.server.server_port
                if (host not in (f"127.0.0.1:{port}", f"localhost:{port}")
                        or self.headers.get("Origin") != f"http://{host}"
                        or self.headers.get_content_type() != "application/json"):
                    self.send_json(403, {"ok": False, "error": "請從本機管理面板操作。"})
                    return
            if url_path.startswith("/api/publishing/"):
                result = publishing.dispatch(url_path.removeprefix("/api/publishing/"), data)
                self.send_json(200, {"ok": True, **result})
                return
            if url_path.startswith("/api/knowrepo/"):
                result = knowrepo_manager.dispatch(url_path.removeprefix("/api/knowrepo/"), data)
                self.send_json(200, {"ok": True, **result})
                return
            if url_path == "/api/ai-rules":
                if not isinstance(data, dict) or set(data) != {"tool", "action"}:
                    raise ValueError("請指定工具及操作。")
                ai_rules.update(data["tool"], data["action"])
                self.send_json(200, {"ok": True, "aiRules": ai_rules.status()})
                return

            if url_path == "/api/auto-start":
                state = switch_auto_start(self.server, data.get("on"))
                self.send_json(200, {"ok": True, "autoStart": state})
                if state["switching"]:
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                return

            # --- 專案掛載管理 ---
            if url_path == "/api/pick-folder":
                selected = pick_folder_cross_platform()
                self.send_json(200, {"ok": True, "path": selected})
                return

            if url_path == "/api/projects/add":
                raw_path = str(data.get("path") or "").strip().rstrip("/")
                if not raw_path:
                    raise ValueError("請提供專案路徑")
                p = Path(raw_path).expanduser().resolve()
                if not p.is_dir():
                    raise ValueError(f"找不到資料夾：{p}")
                bundles = core.normalize_bundles(data.get("bundles"))

                items = core.read_projects()
                if any(Path(x["path"]).resolve() == p for x in items):
                    raise ValueError("此專案已在清單中")
                items.append({"name": p.name, "path": str(p), "bundles": bundles})
                core.save_projects(items)
                self.send_json(200, self.build_state())
                return

            if url_path == "/api/projects/scan-parent":
                parent = str(data.get("parent") or "").strip()
                self.send_json(200, local_audit.scan_parent_for_projects(parent))
                return

            if url_path == "/api/projects/add-batch":
                raw_paths = data.get("paths") or []
                if not isinstance(raw_paths, list) or not raw_paths:
                    raise ValueError("請至少勾選一個專案")
                bundles = core.normalize_bundles(data.get("bundles"))
                items = core.read_projects()
                existing_resolved = {Path(x["path"]).expanduser().resolve() for x in items}
                added = 0
                for rp in raw_paths:
                    s = str(rp or "").strip().rstrip("/")
                    if not s:
                        continue
                    p = Path(s).expanduser().resolve()
                    if not p.is_dir() or p in existing_resolved:
                        continue
                    existing_resolved.add(p)
                    items.append({"name": p.name, "path": str(p), "bundles": bundles})
                    added += 1
                if added:
                    core.save_projects(items)
                res = self.build_state()
                res["addedCount"] = added
                self.send_json(200, res)
                return

            if url_path == "/api/audit/apply":
                trash_paths = data.get("trashPaths") or []
                import_items = data.get("importItems") or []
                target_bundles = data.get("targetBundles") or []
                audit_res = local_audit.apply_local_audit_actions(trash_paths, import_items, target_bundles)
                affected = set(audit_res.get("affectedBundles") or [])
                synced = resync_linked_projects(affected) if affected else []
                audit_res["syncedProjects"] = synced
                res = self.build_state()
                res["auditResult"] = audit_res
                self.send_json(200, res)
                return

            if url_path == "/api/projects/remove":
                target = str(data.get("path") or "").strip()
                items = [x for x in core.read_projects() if x["path"] != target]
                core.save_projects(items)
                self.send_json(200, self.build_state())
                return

            if url_path == "/api/projects/bundles":
                target = str(data.get("path") or "").strip()
                bundles = core.normalize_bundles(data.get("bundles"))
                items = core.read_projects()
                for x in items:
                    if x["path"] == target:
                        x["bundles"] = bundles
                        x.pop("profile", None)
                core.save_projects(items)
                if (Path(target) / ".capa" / "linked-manifest.txt").is_file():
                    run_setup("link", target, bundles)
                self.send_json(200, self.build_state())
                return

            if url_path == "/api/projects/link":
                target = str(data.get("path") or "").strip()
                bundles = core.normalize_bundles(data.get("bundles"))
                items = core.read_projects()
                for x in items:
                    if x["path"] == target:
                        x["bundles"] = bundles
                        x.pop("profile", None)
                core.save_projects(items)
                output = run_setup("link", target, bundles)
                res = self.build_state()
                res["output"] = output
                self.send_json(200, res)
                return

            if url_path == "/api/projects/unlink":
                target = str(data.get("path") or "").strip()
                output = run_setup("unlink", target)
                res = self.build_state()
                res["output"] = output
                self.send_json(200, res)
                return

            if url_path == "/api/projects/resync-all":
                synced = resync_linked_projects(None)
                res = self.build_state()
                res["syncedProjects"] = synced
                self.send_json(200, res)
                return

            # --- Bundles 管理與拖拉異動 ---
            if url_path == "/api/bundles/create":
                bid = str(data.get("id") or "").strip().lower()
                if not core.BUNDLE_ID_RE.match(bid):
                    raise ValueError("Bundle ID 須為小寫英文／數字開頭，僅限 a-z、0-9、-、_（最多 40 字）")
                label = str(data.get("label") or bid).strip() or bid
                desc = str(data.get("description") or "").strip()
                bundles_cfg = core.load_bundles()
                if bid in bundles_cfg:
                    raise ValueError(f"Bundle '{bid}' 已存在")
                raw_skills = data.get("skills") if isinstance(data.get("skills"), list) else []
                bundles_cfg[bid] = {"label": label, "description": desc, "skills": [str(s).strip() for s in raw_skills if str(s).strip()]}
                core.save_bundles(bundles_cfg)
                self.send_json(200, self.build_state())
                return

            if url_path == "/api/bundles/update":
                bid = str(data.get("id") or "").strip()
                bundles_cfg = core.load_bundles()
                if bid not in bundles_cfg:
                    raise ValueError(f"找不到 Bundle：{bid}")
                if "label" in data:
                    bundles_cfg[bid]["label"] = str(data["label"]).strip() or bid
                if "description" in data:
                    bundles_cfg[bid]["description"] = str(data["description"]).strip()
                core.save_bundles(bundles_cfg)
                self.send_json(200, self.build_state())
                return

            if url_path == "/api/bundles/delete":
                bid = str(data.get("id") or "").strip()
                if bid == "default":
                    raise ValueError("預設 Bundle 'default' 不可刪除")
                bundles_cfg = core.load_bundles()
                if bid not in bundles_cfg:
                    raise ValueError(f"找不到 Bundle：{bid}")
                bundles_cfg.pop(bid)
                core.save_bundles(bundles_cfg)

                # 從專案清單移除此 bundle 並重刷受影響的已掛載專案
                projects = core.read_projects()
                proj_changed = False
                for p in projects:
                    if bid in p.get("bundles", []):
                        p["bundles"] = [b for b in p["bundles"] if b != bid]
                        proj_changed = True
                if proj_changed:
                    core.save_projects(projects)
                synced = resync_linked_projects()
                res = self.build_state()
                res["syncedProjects"] = synced
                self.send_json(200, res)
                return

            if url_path == "/api/bundles/add-skill":
                bid = str(data.get("bundleId") or "").strip()
                sid = str(data.get("skillId") or "").strip()
                bundles_cfg = core.load_bundles()
                if bid not in bundles_cfg:
                    raise ValueError(f"找不到 Bundle：{bid}")
                _, skill_map = core.collect_skills()
                if sid not in skill_map:
                    raise ValueError(f"找不到 Skill：{sid}")
                if sid not in bundles_cfg[bid]["skills"]:
                    bundles_cfg[bid]["skills"].append(sid)
                    core.save_bundles(bundles_cfg)
                    synced = resync_linked_projects({bid})
                else:
                    synced = []
                res = self.build_state()
                res["syncedProjects"] = synced
                self.send_json(200, res)
                return

            if url_path == "/api/bundles/move-skill":
                from_b = str(data.get("fromBundle") or "").strip()
                to_b = str(data.get("toBundle") or "").strip()
                sid = str(data.get("skillId") or "").strip()
                bundles_cfg = core.load_bundles()
                if from_b not in bundles_cfg or to_b not in bundles_cfg:
                    raise ValueError("找不到來源或目標 Bundle")
                if from_b == to_b:
                    self.send_json(200, self.build_state())
                    return
                if sid in bundles_cfg[from_b]["skills"]:
                    bundles_cfg[from_b]["skills"] = [s for s in bundles_cfg[from_b]["skills"] if s != sid]
                if sid not in bundles_cfg[to_b]["skills"]:
                    bundles_cfg[to_b]["skills"].append(sid)
                core.save_bundles(bundles_cfg)
                synced = resync_linked_projects({from_b, to_b})
                res = self.build_state()
                res["syncedProjects"] = synced
                self.send_json(200, res)
                return

            if url_path == "/api/bundles/remove-skill":
                bid = str(data.get("bundleId") or "").strip()
                sid = str(data.get("skillId") or "").strip()
                bundles_cfg = core.load_bundles()
                if bid not in bundles_cfg:
                    raise ValueError(f"找不到 Bundle：{bid}")
                if sid in bundles_cfg[bid]["skills"]:
                    bundles_cfg[bid]["skills"] = [s for s in bundles_cfg[bid]["skills"] if s != sid]
                    core.save_bundles(bundles_cfg)
                    synced = resync_linked_projects({bid})
                else:
                    synced = []
                res = self.build_state()
                res["syncedProjects"] = synced
                self.send_json(200, res)
                return

            # --- 外部 Skills 匯入、還原、升格與刪除 ---
            if url_path == "/api/skills/inspect-url":
                url = str(data.get("url") or "").strip()
                info = inspect_external_url(url)
                self.send_json(200, info)
                return

            if url_path == "/api/skills/install-external":
                session_id = str(data.get("sessionId") or "").strip()
                subpaths = data.get("selectedSubpaths") or []
                target_bundles = data.get("targetBundles") or []
                overwrite = bool(data.get("overwrite", False))
                result = install_from_session(session_id, subpaths, target_bundles, overwrite)
                res = self.build_state()
                res["installResult"] = result
                self.send_json(200, res)
                return

            if url_path == "/api/skills/restore-external":
                result = restore_missing_external_skills()
                res = self.build_state()
                res["restoreResult"] = result
                self.send_json(200, res)
                return

            if url_path == "/api/skills/promote":
                sid = str(data.get("skillId") or "").strip()
                target = str(data.get("target") or "public").strip()
                result = promote_external_skill(sid, target)
                res = self.build_state()
                res["promoteResult"] = result
                self.send_json(200, res)
                return

            if url_path == "/api/skills/delete":
                sid = str(data.get("skillId") or "").strip()
                result = delete_skill_everywhere(sid)
                res = self.build_state()
                res["deleteResult"] = result
                self.send_json(200, res)
                return

            if url_path == "/api/skills/check-updates":
                ids = data.get("skillIds")
                result = check_skills_updates(ids if isinstance(ids, list) else None)
                self.send_json(200, result)
                return

            if url_path == "/api/skills/update-from-upstream":
                result = update_skills_from_upstream(data.get("skillIds", [data.get("skillId")]))
                res = self.build_state()
                res["updateResult"] = result
                self.send_json(200, res)
                return

            # --- Plugins 管理（Codex 本機開關，其他工具沿用 CLI） ---
            if url_path == "/api/plugins/action":
                tool = str(data.get("tool") or "").strip()
                action = str(data.get("action") or "").strip()
                target = str(data.get("target") or "").strip()
                res = pm.run_plugin_action(tool, action, target)
                self.send_json(200, res)
                return

            if url_path == "/api/shutdown":
                self.send_json(200, {"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return

            self.send_json(404, {"ok": False, "error": "Unknown endpoint"})
        except Exception as exc:
            self.send_json(400 if isinstance(exc, ValueError) else 500, {"ok": False, "error": str(exc)})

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


def responds(url: str) -> bool:
    try:
        # 由 launchd 代管時，這個請求會順便啟動服務，外接碟第一次讀取比較慢
        with urllib.request.urlopen(url, timeout=30):
            return True
    except (OSError, http.client.HTTPException):
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="啟動管理面板並開啟網頁")
    parser.add_argument("--page", choices=("hub", "knowledge", "board"), default="hub", help="要開啟的頁面")
    parser.add_argument("--no-browser", action="store_true", help="只啟動服務，不開瀏覽器")
    parser.add_argument("--auto-start-error", default="", help=argparse.SUPPRESS)  # web_service.py 沒裝成功的原因
    args = parser.parse_args()
    # KnowRepo 的 .command 才會指定其他頁面，沒接上時不能默默改開公開版
    if args.page != "hub" and (not get_private_site() or site_pages()[args.page][1].startswith("/?")):
        sys.exit(NO_PRIVATE_SITE)
    url = f"http://127.0.0.1:{PORT}{site_pages()[args.page][1]}"
    open_browser = not args.no_browser

    if is_port_open(PORT):
        # 只是要看其他頁面時沿用執行中的服務，不打斷正在進行的操作
        reuse = args.page != "hub" and responds(url)
        if not reuse:
            print(f"↻ 偵測到舊服務正在執行（port {PORT}），自動重新啟動最新版...")
            stop_existing_server(PORT)
        if reuse or is_port_open(PORT):
            if not reuse and not responds(url):
                sys.exit(f"無法啟動：port {PORT} 正被其他程式使用。")
            print(f"✓ 已在執行中：{url}")
            if open_browser:
                webbrowser.open(url)
            return

    server = LiveServer(("127.0.0.1", PORT))
    server.auto_start_error = args.auto_start_error
    print(f"🔗 CapaRepo 專案掛載管理已啟動：{url}")
    print("   （按 Ctrl+C 停止服務）")

    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
        while server.switching:  # 在頁面上打開了自動啟動，改由 macOS 代管，不成功就繼續在這裡執行
            import web_service

            server.server_close()
            url, error = web_service.try_install(True)
            if not error:
                print(f"✓ 之後直接開 {url} 即可，重新開機後也一樣。這個視窗可以關掉。")
                break
            print(f"✗ 沒有設定成功：{error}", file=sys.stderr)
            web_service.wait_for_port(sys.modules[__name__])
            server = LiveServer(("127.0.0.1", PORT))
            server.auto_start_error = error
            server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止專案掛載管理服務。")
    finally:
        cleanup_inspect_sessions(force_all=True)
        server.server_close()


if __name__ == "__main__":
    main()
