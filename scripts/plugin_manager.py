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
import tempfile
import time
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python < 3.11 fallback
    tomllib = None

ALLOWED_TOOLS = ("claude", "agy", "codex")
SAFE_ARG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._:/+~-]{0,240}$")
CODEX_BUILTIN_MARKETPLACES = {"openai-primary-runtime", "openai-bundled"}
_PLUGINS_CACHE: dict[str, tuple[float, dict]] = {}
_PLUGINS_CACHE_TTL = 60.0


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


SKILL_SCAN_SKIP_DIRS = {".git", "node_modules", "__pycache__", "deprecated", ".out-of-scope"}


def _scan_skills_under(plugin_path: str, max_depth: int = 3) -> list[str]:
    """遞迴掃描 Plugin 下的 skills/ 目錄（最多 3 層，支援分類子資料夾如 skills/productivity/<skill>/SKILL.md）。"""
    if not plugin_path:
        return []
    p = Path(plugin_path)
    skills_dir = p / "skills"
    if not skills_dir.is_dir():
        return []
    found: set[str] = set()

    def walk(cur: Path, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            children = sorted(cur.iterdir(), key=lambda x: x.name.lower())
        except OSError:
            return
        for child in children:
            if not child.is_dir():
                continue
            if child.name.startswith(".") or child.name in SKILL_SCAN_SKIP_DIRS:
                continue
            if (child / "SKILL.md").is_file():
                found.add(child.name)
                continue
            walk(child, depth + 1)

    walk(skills_dir, 1)
    return sorted(found, key=str.lower)


def _find_codex_cached_plugin_path(marketplace: str, name: str) -> str:
    """從 ~/.codex/plugins/cache/<marketplace>/<name>/<ver> 找已安裝快取目錄（供降級掃描 skills）。"""
    if not marketplace or not name:
        return ""
    codex_home = os.environ.get("CODEX_HOME")
    base = Path(codex_home).expanduser() if codex_home else (Path.home() / ".codex")
    plug_dir = base / "plugins" / "cache" / marketplace / name
    if not plug_dir.is_dir():
        return ""
    if (plug_dir / "skills").is_dir():
        return str(plug_dir)
    try:
        vers = sorted([c for c in plug_dir.iterdir() if c.is_dir() and not c.name.startswith(".")], key=lambda x: x.stat().st_mtime, reverse=True)
        if vers:
            return str(vers[0])
    except OSError:
        pass
    return ""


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


def _get_codex_config_path() -> Path:
    codex_home = os.environ.get("CODEX_HOME")
    base = Path(codex_home).expanduser() if codex_home else (Path.home() / ".codex")
    return base / "config.toml"


def set_codex_plugin_enabled(plugin_id: str, enabled: bool, config_path: Path | None = None) -> Path:
    """
    精準切換 ~/.codex/config.toml 中 [plugins."<plugin_id>"] 的 enabled 布林值，
    不重排、不動其他段落與註解，寫入前以 tomllib 驗證並原子替換。
    """
    pid = _validate_arg(plugin_id, "Plugin ID")
    if any(ch in pid for ch in ('"', "'", "\\", "[", "]")):
        raise ValueError(f"Plugin ID 含有 TOML 保留字元：{pid}")

    cfg = config_path or _get_codex_config_path()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    orig_text = cfg.read_text(encoding="utf-8") if cfg.is_file() else ""
    lines = orig_text.splitlines(keepends=True)

    target_headers = {f'[plugins."{pid}"]', f"[plugins.'{pid}']"}
    val_str = "true" if enabled else "false"
    section_re = re.compile(r"^\s*\[.*\]\s*(?:#.*)?$")
    enabled_re = re.compile(r"^(\s*enabled\s*=\s*)(true|false)(.*)$")

    in_target = False
    found_section = False
    updated_key = False
    insert_idx: int | None = None

    for idx, line in enumerate(lines):
        stripped = line.strip()
        if section_re.match(stripped):
            if in_target and not updated_key:
                insert_idx = idx
                in_target = False
            header_only = stripped.split("#", 1)[0].strip()
            if header_only in target_headers:
                in_target = True
                found_section = True
            else:
                in_target = False
            continue

        if in_target:
            m = enabled_re.match(line.rstrip("\r\n"))
            if m:
                eol = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
                lines[idx] = f"{m.group(1)}{val_str}{m.group(3)}{eol}"
                updated_key = True
                in_target = False

    if found_section and not updated_key:
        if insert_idx is not None:
            lines.insert(insert_idx, f"enabled = {val_str}\n")
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] = lines[-1] + "\n"
            lines.append(f"enabled = {val_str}\n")
    elif not found_section:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] = lines[-1] + "\n"
        if lines and lines[-1].strip() != "":
            lines.append("\n")
        lines.append(f'[plugins."{pid}"]\n')
        lines.append(f"enabled = {val_str}\n")

    new_text = "".join(lines)
    if tomllib is not None:
        try:
            tomllib.loads(new_text)
        except Exception as exc:
            raise RuntimeError(f"TOML 語法檢查未通過，已中止寫入 config.toml：{exc}")

    # 原子寫入避免中斷毀損檔案
    fd, tmp_name = tempfile.mkstemp(prefix=".config.toml.", dir=str(cfg.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new_text)
        os.replace(tmp_name, cfg)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return cfg


def _fallback_codex_from_config() -> list[dict]:
    """當 codex plugin list 因遠端目錄逾時時，降級從本機 ~/.codex/config.toml 讀取已設定 Plugins。"""
    cfg = _get_codex_config_path()
    if not cfg.is_file() or tomllib is None:
        return []
    try:
        data = tomllib.loads(cfg.read_text(encoding="utf-8"))
    except Exception:
        return []
    raw_plugins = data.get("plugins") if isinstance(data, dict) else None
    if not isinstance(raw_plugins, dict):
        return []
    items: list[dict] = []
    for pid, meta in raw_plugins.items():
        if not isinstance(meta, dict):
            continue
        name, mp = (pid.split("@", 1) + [""])[:2] if "@" in pid else (pid, "")
        cached_path = _find_codex_cached_plugin_path(mp, name)
        items.append(
            {
                "id": pid,
                "name": name,
                "marketplace": mp,
                "version": "",
                "scope": "user",
                "enabled": bool(meta.get("enabled", True)),
                "path": cached_path,
                "updatedAt": "",
                "skills": _scan_skills_under(cached_path),
                "mcpServers": [],
                "builtin": mp in CODEX_BUILTIN_MARKETPLACES,
            }
        )
    return items


def _list_codex() -> dict:
    if not shutil.which("codex"):
        return {"tool": "codex", "label": "Codex", "available": False, "plugins": [], "marketplaces": [], "capabilities": {}}

    plugins: list[dict] = []
    marketplaces: list[dict] = []
    error = ""

    try:
        rc, out, err = _run_cli(["codex", "plugin", "list", "--json"], timeout=8)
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
                scanned_skills = _scan_skills_under(src_path)
                if not scanned_skills:
                    cached = _find_codex_cached_plugin_path(mp, str(item.get("name") or pid))
                    if cached:
                        scanned_skills = _scan_skills_under(cached)
                        if not src_path:
                            src_path = cached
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
                        "skills": scanned_skills,
                        "mcpServers": [],
                        "builtin": mp in CODEX_BUILTIN_MARKETPLACES,
                    }
                )
        elif rc != 0:
            error = err or out or "codex plugin list 執行失敗"
    except subprocess.TimeoutExpired:
        plugins = _fallback_codex_from_config()
        if not plugins:
            error = "codex plugin list 查詢逾時（遠端目錄回應緩慢）"
    except Exception as exc:
        plugins = _fallback_codex_from_config()
        if not plugins:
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
            "toggle": True,
            "update": False,
            "install": True,
            "uninstall": True,
            "marketplaces": True,
            "marketplaceUpdate": True,
        },
    }


def list_plugins(tool: str | None = None, force: bool = False) -> dict:
    fetchers = {"claude": _list_claude, "agy": _list_agy, "codex": _list_codex}
    now = time.time()

    def get_one(name: str) -> dict:
        if not force and name in _PLUGINS_CACHE:
            ts, cached = _PLUGINS_CACHE[name]
            if now - ts < _PLUGINS_CACHE_TTL:
                return cached
        res = fetchers[name]()
        _PLUGINS_CACHE[name] = (time.time(), res)
        return res

    if tool:
        t = _validate_tool(tool)
        return {"ok": True, "tools": {t: get_one(t)}}

    results: dict[str, dict] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        fut_map = {ex.submit(get_one, name): name for name in fetchers}
        for fut in concurrent.futures.as_completed(fut_map):
            name = fut_map[fut]
            try:
                results[name] = fut.result()
            except Exception as exc:
                results[name] = {"tool": name, "label": name, "available": False, "error": str(exc), "plugins": [], "marketplaces": [], "capabilities": {}}

    ordered = {k: results[k] for k in ALLOWED_TOOLS if k in results}
    return {"ok": True, "tools": ordered}


def build_enabled_plugin_skill_map(plugins_payload: dict | None) -> dict[str, list[str]]:
    """從 list_plugins() 結果彙整所有已啟用 Plugin 提供的 skill_id -> [tool: plugin] 對照表。"""
    skill_map: dict[str, list[str]] = {}
    tools = (plugins_payload or {}).get("tools") or {}
    for st in tools.values():
        if not isinstance(st, dict) or not st.get("available"):
            continue
        tlabel = st.get("label") or st.get("tool") or ""
        for pl in st.get("plugins") or []:
            if not pl.get("enabled"):
                continue
            pname = pl.get("name") or pl.get("id") or ""
            label = f"{tlabel}: {pname}"
            for sk in pl.get("skills") or []:
                lst = skill_map.setdefault(str(sk), [])
                if label not in lst:
                    lst.append(label)
    return skill_map


def get_cached_enabled_plugin_skill_map() -> dict[str, list[str]]:
    """非阻塞讀取目前記憶體快取中已啟用 Plugin 的 Skill 對照表（不觸發外部 CLI）。"""
    if not _PLUGINS_CACHE:
        return {}
    tools = {k: cached for k, (_, cached) in _PLUGINS_CACHE.items()}
    return build_enabled_plugin_skill_map({"tools": tools})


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
        if act in ("enable", "disable"):
            arg = _validate_arg(target, "Plugin ID")
            cfg_path = set_codex_plugin_enabled(arg, act == "enable")
            refreshed = list_plugins(t, force=True)
            return {
                "ok": True,
                "tool": t,
                "action": act,
                "output": f"已更新 {cfg_path}：[plugins.\"{arg}\"] enabled = {'true' if act == 'enable' else 'false'}",
                "toolState": refreshed["tools"][t],
            }
        elif act == "install":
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

    refreshed = list_plugins(t, force=True)
    return {
        "ok": True,
        "tool": t,
        "action": act,
        "output": (out or err or "完成").strip(),
        "toolState": refreshed["tools"][t],
    }
