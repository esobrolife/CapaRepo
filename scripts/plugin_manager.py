#!/usr/bin/env python3
"""
CapaRepo Plugins 管理橋接模組（零外部依賴）：
透過官方 CLI（claude plugin / agy plugin / codex plugin）查詢與操作各工具 Plugins，
絕不直接修改工具內部設定檔，避免與官方更新器產生衝突。
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

ALLOWED_TOOLS = ("claude", "agy", "codex")
SAFE_ARG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._:/+~-]{0,240}$")
CODEX_BUILTIN_MARKETPLACES = {"openai-primary-runtime", "openai-bundled"}


def _validate_arg(val: str, label: str) -> str:
    s = str(val or "").strip()
    if not s:
        raise ValueError(f"請提供 {label}")
    if s.startswith("-") or "\n" in s or "\r" in s or "\x00" in s:
        raise ValueError(f"{label} 格式不合法")
    if not SAFE_ARG_RE.match(s):
        raise ValueError(f"{label} 包含不支援的字元：{s}")
    return s


def _validate_tool(tool: str) -> str:
    t = str(tool or "").strip().lower()
    if t not in ALLOWED_TOOLS:
        raise ValueError(f"不支援的工具：{tool}")
    return t


def _run_cli(cmd: list[str], timeout: int = 30) -> tuple[int, str, str]:
    env = dict(os.environ, NO_COLOR="1", FORCE_COLOR="0")
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def _scan_skills_under(plugin_path: str) -> list[str]:
    if not plugin_path:
        return []
    p = Path(plugin_path)
    skills_dir = p / "skills"
    if not skills_dir.is_dir():
        return []
    found = []
    try:
        for child in sorted(skills_dir.iterdir(), key=lambda x: x.name.lower()):
            if child.is_dir() and (child / "SKILL.md").is_file():
                found.append(child.name)
    except OSError:
        pass
    return found


def _short_date(iso_str: str) -> str:
    s = str(iso_str or "").strip()
    return s[:10] if len(s) >= 10 and s[4:5] == "-" else ""


def _list_claude() -> dict:
    if not shutil.which("claude"):
        return {"tool": "claude", "label": "Claude Code", "available": False, "plugins": [], "marketplaces": [], "capabilities": {}}

    plugins: list[dict] = []
    marketplaces: list[dict] = []
    error = ""

    try:
        rc, out, err = _run_cli(["claude", "plugin", "list", "--json"], timeout=20)
        if rc == 0 and out:
            raw_list = json.loads(out)
            if isinstance(raw_list, list):
                for item in raw_list:
                    if not isinstance(item, dict):
                        continue
                    pid = str(item.get("id") or "")
                    name, mp = (pid.split("@", 1) + [""])[:2] if "@" in pid else (pid, "")
                    install_path = str(item.get("installPath") or "")
                    mcp_servers = list((item.get("mcpServers") or {}).keys()) if isinstance(item.get("mcpServers"), dict) else []
                    plugins.append(
                        {
                            "id": pid,
                            "name": name,
                            "marketplace": mp,
                            "version": str(item.get("version") or ""),
                            "scope": str(item.get("scope") or "user"),
                            "enabled": bool(item.get("enabled", True)),
                            "path": install_path,
                            "updatedAt": _short_date(item.get("lastUpdated") or item.get("installedAt") or ""),
                            "skills": _scan_skills_under(install_path),
                            "mcpServers": mcp_servers,
                            "builtin": False,
                        }
                    )
        elif rc != 0:
            error = err or out or "claude plugin list 執行失敗"
    except Exception as exc:
        error = str(exc)

    try:
        rc, out, _ = _run_cli(["claude", "plugin", "marketplace", "list", "--json"], timeout=15)
        if rc == 0 and out:
            raw_mp = json.loads(out)
            if isinstance(raw_mp, list):
                for m in raw_mp:
                    if isinstance(m, dict):
                        marketplaces.append(
                            {
                                "name": str(m.get("name") or ""),
                                "source": str(m.get("repo") or m.get("source") or m.get("installLocation") or ""),
                                "location": str(m.get("installLocation") or ""),
                            }
                        )
    except Exception:
        pass

    plugins.sort(key=lambda x: x["id"].lower())
    return {
        "tool": "claude",
        "label": "Claude Code",
        "available": True,
        "error": error,
        "plugins": plugins,
        "marketplaces": marketplaces,
        "capabilities": {
            "toggle": True,
            "update": True,
            "install": True,
            "uninstall": True,
            "marketplaces": True,
            "marketplaceUpdate": True,
        },
    }


def _list_agy() -> dict:
    if not shutil.which("agy"):
        return {"tool": "agy", "label": "Antigravity (agy)", "available": False, "plugins": [], "marketplaces": [], "capabilities": {}}

    plugins: list[dict] = []
    error = ""
    try:
        rc, out, err = _run_cli(["agy", "plugin", "list", "--json"], timeout=20)
        if rc == 0 and out:
            raw_list = json.loads(out)
            if isinstance(raw_list, list):
                for item in raw_list:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or "")
                    skills = item.get("skills") if isinstance(item.get("skills"), list) else []
                    plugins.append(
                        {
                            "id": name,
                            "name": name,
                            "marketplace": str(item.get("source") or ""),
                            "version": str(item.get("version") or ""),
                            "scope": "user",
                            "enabled": bool(item.get("enabled", True)),
                            "path": str(item.get("path") or ""),
                            "updatedAt": "",
                            "skills": [str(s) for s in skills],
                            "mcpServers": [],
                            "builtin": False,
                        }
                    )
        elif rc != 0:
            error = err or out or "agy plugin list 執行失敗"
    except Exception as exc:
        error = str(exc)

    plugins.sort(key=lambda x: x["id"].lower())
    return {
        "tool": "agy",
        "label": "Antigravity (agy)",
        "available": True,
        "error": error,
        "plugins": plugins,
        "marketplaces": [],
        "capabilities": {
            "toggle": True,
            "update": False,
            "install": True,
            "uninstall": True,
            "marketplaces": False,
            "marketplaceUpdate": False,
        },
    }


def _list_codex() -> dict:
    if not shutil.which("codex"):
        return {"tool": "codex", "label": "Codex", "available": False, "plugins": [], "marketplaces": [], "capabilities": {}}

    plugins: list[dict] = []
    marketplaces: list[dict] = []
    error = ""

    try:
        rc, out, err = _run_cli(["codex", "plugin", "list", "--json"], timeout=25)
        if rc == 0 and out:
            payload = json.loads(out)
            raw_list = payload.get("installed", []) if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
            for item in raw_list:
                if not isinstance(item, dict):
                    continue
                pid = str(item.get("pluginId") or item.get("name") or "")
                mp = str(item.get("marketplaceName") or "")
                src_obj = item.get("source") if isinstance(item.get("source"), dict) else {}
                src_path = str(src_obj.get("path") or "")
                plugins.append(
                    {
                        "id": pid,
                        "name": str(item.get("name") or pid),
                        "marketplace": mp,
                        "version": str(item.get("version") or ""),
                        "scope": "user",
                        "enabled": bool(item.get("enabled", True)),
                        "path": src_path,
                        "updatedAt": "",
                        "skills": _scan_skills_under(src_path),
                        "mcpServers": [],
                        "builtin": mp in CODEX_BUILTIN_MARKETPLACES,
                    }
                )
        elif rc != 0:
            error = err or out or "codex plugin list 執行失敗"
    except Exception as exc:
        error = str(exc)

    try:
        rc, out, _ = _run_cli(["codex", "plugin", "marketplace", "list"], timeout=15)
        if rc == 0 and out:
            for line in out.splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("MARKETPLACE"):
                    continue
                parts = stripped.split(None, 1)
                if parts:
                    mp_name = parts[0]
                    mp_root = parts[1].strip() if len(parts) > 1 else ""
                    marketplaces.append(
                        {
                            "name": mp_name,
                            "source": mp_root,
                            "location": mp_root,
                            "builtin": mp_name in CODEX_BUILTIN_MARKETPLACES or mp_name == "openai-curated",
                        }
                    )
    except Exception:
        pass

    plugins.sort(key=lambda x: (x["builtin"], x["id"].lower()))
    return {
        "tool": "codex",
        "label": "Codex",
        "available": True,
        "error": error,
        "plugins": plugins,
        "marketplaces": marketplaces,
        "capabilities": {
            "toggle": False,
            "update": False,
            "install": True,
            "uninstall": True,
            "marketplaces": True,
            "marketplaceUpdate": True,
        },
    }


def list_plugins(tool: str | None = None) -> dict:
    fetchers = {"claude": _list_claude, "agy": _list_agy, "codex": _list_codex}
    if tool:
        t = _validate_tool(tool)
        return {"ok": True, "tools": {t: fetchers[t]()}}

    results: dict[str, dict] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        fut_map = {ex.submit(fn): name for name, fn in fetchers.items()}
        for fut in concurrent.futures.as_completed(fut_map):
            name = fut_map[fut]
            try:
                results[name] = fut.result()
            except Exception as exc:
                results[name] = {"tool": name, "label": name, "available": False, "error": str(exc), "plugins": [], "marketplaces": [], "capabilities": {}}

    ordered = {k: results[k] for k in ALLOWED_TOOLS if k in results}
    return {"ok": True, "tools": ordered}


def run_plugin_action(tool: str, action: str, target: str = "") -> dict:
    t = _validate_tool(tool)
    if not shutil.which(t):
        raise ValueError(f"本機未安裝 {t} CLI")

    act = str(action or "").strip().lower()
    cmd: list[str]

    if t == "claude":
        if act in ("enable", "disable", "update", "uninstall"):
            arg = _validate_arg(target, "Plugin ID")
            cmd = ["claude", "plugin", act, arg]
        elif act == "install":
            arg = _validate_arg(target, "Plugin 名稱（plugin@marketplace）")
            cmd = ["claude", "plugin", "install", arg]
        elif act == "marketplace-add":
            arg = _validate_arg(target, "Marketplace 來源（例如 owner/repo）")
            cmd = ["claude", "plugin", "marketplace", "add", arg]
        elif act == "marketplace-remove":
            arg = _validate_arg(target, "Marketplace 名稱")
            cmd = ["claude", "plugin", "marketplace", "remove", arg]
        elif act == "marketplace-update":
            if target.strip():
                arg = _validate_arg(target, "Marketplace 名稱")
                cmd = ["claude", "plugin", "marketplace", "update", arg]
            else:
                cmd = ["claude", "plugin", "marketplace", "update"]
        else:
            raise ValueError(f"Claude Code 不支援操作：{act}")

    elif t == "agy":
        if act in ("enable", "disable", "uninstall"):
            arg = _validate_arg(target, "Plugin 名稱")
            cmd = ["agy", "plugin", act, arg]
        elif act == "install":
            arg = _validate_arg(target, "Plugin 目標（plugin[@marketplace] 或本機目錄）")
            cmd = ["agy", "plugin", "install", arg]
        else:
            raise ValueError(f"Antigravity (agy) 不支援操作：{act}")

    elif t == "codex":
        if act == "install":
            arg = _validate_arg(target, "Plugin 目標（plugin@marketplace）")
            cmd = ["codex", "plugin", "add", arg]
        elif act == "uninstall":
            arg = _validate_arg(target, "Plugin 目標（plugin@marketplace）")
            cmd = ["codex", "plugin", "remove", arg]
        elif act == "marketplace-add":
            arg = _validate_arg(target, "Marketplace 來源")
            cmd = ["codex", "plugin", "marketplace", "add", arg]
        elif act == "marketplace-remove":
            arg = _validate_arg(target, "Marketplace 名稱")
            cmd = ["codex", "plugin", "marketplace", "remove", arg]
        elif act == "marketplace-update":
            cmd = ["codex", "plugin", "marketplace", "upgrade"]
        else:
            raise ValueError(f"Codex 不支援操作：{act}")
    else:
        raise ValueError(f"不支援的工具：{t}")

    rc, out, err = _run_cli(cmd, timeout=90)
    if rc != 0:
        detail = err or out or f"指令結束碼 {rc}"
        raise RuntimeError(f"{' '.join(cmd)} 失敗：{detail}")

    refreshed = list_plugins(t)
    return {
        "ok": True,
        "tool": t,
        "action": act,
        "output": (out or err or "完成").strip(),
        "toolState": refreshed["tools"][t],
    }
