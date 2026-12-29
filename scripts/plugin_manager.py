#!/usr/bin/env python3
"""
CapaRepo Plugins 管理橋接模組（零外部依賴）：
透過官方 CLI（claude plugin / agy plugin / codex plugin）查詢與操作各工具 Plugins，
Codex 啟用開關以原子寫入更新所選設定目錄的 config.toml。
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

import ai_rules
import codex_plugins as shared

try:
    import tomllib
except ImportError:  # Python < 3.11 fallback
    tomllib = None

SAFE_ARG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._:/+~-]{0,240}$")
CODEX_BUILTIN_MARKETPLACES = {"openai-primary-runtime", "openai-bundled"}
_PLUGINS_CACHE: dict[tuple[str, Path | None], tuple[float, dict]] = {}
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


def _codex_profiles() -> dict[str, Path]:
    """Use the same local allowlist as AI rules. Never turn a request value into a path."""
    return {key: path.parent.expanduser() for key, path in ai_rules.profiles().items()
            if key == "codex" or key.startswith("codex:")}


def _codex_label(home: Path) -> str:
    if home == Path.home() / ".codex":
        return "Codex（Default）"
    name = re.sub(r"^\.codex[-_. ]+", "", home.name, flags=re.I)
    return f"Codex（{name[:1].upper() + name[1:]}）"


def _validate_tool(val: str, profiles: dict[str, Path]) -> str:
    t = str(val or "").strip()
    if t not in profiles and t not in ("claude", "agy"):
        raise ValueError("不支援的工具或設定目錄已變更，請重新整理。")
    return t


def _run_cli(cmd: list[str], timeout: int = 30, *, codex_home: Path | None = None) -> tuple[int, str, str]:
    env = dict(os.environ, NO_COLOR="1", FORCE_COLOR="0")
    if codex_home is not None:
        env["CODEX_HOME"] = str(codex_home)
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


def _find_codex_cached_plugin_path(home: Path, marketplace: str, name: str) -> str:
    """從所選目錄的 plugins/cache/<marketplace>/<name>/<ver> 找已安裝快取目錄（供讀取版本和 Skills）。"""
    if not all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]*", part) for part in (marketplace, name)):
        return ""
    plug_dir = home / "plugins" / "cache" / marketplace / name
    if not plug_dir.is_dir():
        return ""
    if (plug_dir / "skills").is_dir() or (plug_dir / ".codex-plugin/plugin.json").is_file():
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


def set_codex_plugin_enabled(plugin_id: str, enabled: bool, config_path: Path | None = None) -> Path:
    """
    精準切換所選目錄 config.toml 中 [plugins."<plugin_id>"] 的 enabled 布林值，
    不重排、不動其他段落與註解，寫入前以 tomllib 驗證並原子替換。
    """
    pid = _validate_arg(plugin_id, "Plugin ID")
    if any(ch in pid for ch in ('"', "'", "\\", "[", "]")):
        raise ValueError(f"Plugin ID 含有 TOML 保留字元：{pid}")

    cfg = config_path or _codex_profiles()["codex"] / "config.toml"
    if cfg.is_symlink():
        raise ValueError("設定檔是符號連結，請先核對來源。")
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


def _codex_settings(home: Path) -> dict:
    if tomllib is None:
        raise ValueError("請使用 Python 3.11 以上版本讀取 Codex 設定。")
    try:
        with (home / "config.toml").open("rb") as config:
            data = tomllib.load(config)
    except FileNotFoundError:
        # A new profile can have no config until its first installation.
        return {}
    for section in ("plugins", "marketplaces"):
        values = data.get(section, {})
        if not isinstance(values, dict) or not all(isinstance(v, dict) for v in values.values()):
            raise ValueError(f"config.toml 的 {section} 格式錯誤。")
    return data


def _codex_marketplaces(home: Path, settings: dict) -> list[dict]:
    """Only configured sources and the local curated catalog, never a remote directory scan."""
    items = []
    for name, meta in settings.get("marketplaces", {}).items():
        # Do not expose Git URLs that might carry credentials to the browser.
        location = meta.get("source", "") if meta.get("source_type") == "local" else ""
        items.append({"name": name, "location": location, "builtin": name in CODEX_BUILTIN_MARKETPLACES})
    curated = home / ".tmp" / "plugins"
    if ("openai-curated" not in settings.get("marketplaces", {})
            and (curated / ".agents/plugins/marketplace.json").is_file()):
        items.append({"name": "openai-curated", "location": str(curated), "builtin": True})
    return items


def _cached_version(path: str) -> str:
    if not path:
        return ""
    try:
        folder = Path(path)
        file = folder / ".codex-plugin/plugin.json"
        if not file.is_file():
            file = folder / ".claude-plugin/plugin.json"
        manifest = json.loads(file.read_bytes())
    except (OSError, ValueError):
        return ""
    version = manifest.get("version") if isinstance(manifest, dict) else None
    return version if isinstance(version, str) else ""


def _list_codex(home: Path) -> dict:
    # Configuration determines membership. The cache may also contain stale or remote-only entries.
    available = bool(shutil.which("codex"))
    error = ""
    plugins = []
    marketplaces = []
    warning = ""
    try:
        data = shared.info()
    except (OSError, ValueError) as exc:
        data = {}
        warning = f"無法核對共用設定，僅顯示本機資料。{exc}"
    managed = home.parent == Path.home() and home.name in data.get("profiles", [])
    try:
        settings = _codex_settings(home)
        marketplaces = _codex_marketplaces(home, settings)
        for pid, meta in settings.get("plugins", {}).items():
            name, _, mp = pid.partition("@")
            if not isinstance(meta.get("enabled", True), bool):
                raise ValueError(f"外掛 {pid} 的 enabled 必須為 true 或 false。")
            path = _find_codex_cached_plugin_path(home, mp, name)
            entry = data.get("plugins", {}).get(pid) if managed else None
            flags = {}
            if entry:
                shared.current(entry, home.name, settings, pid)
                flags = {"shared": True, "defaultEnabled": entry["default"],
                         "override": home.name in entry["overrides"],
                         "linked": shared.linked(home, pid)}
            plugins.append({
                **flags, "id": pid, "name": name, "marketplace": mp, "scope": "user",
                "version": _cached_version(path), "enabled": meta.get("enabled", True),
                "path": path, "updatedAt": "", "skills": _scan_skills_under(path),
                "mcpServers": [], "builtin": mp in CODEX_BUILTIN_MARKETPLACES,
            })
        if managed:
            missing = set(data["plugins"]) - set(settings.get("plugins", {}))
            if missing:
                warning = "缺少共用設定，請核對 " + ", ".join(sorted(missing))
    except (OSError, ValueError) as exc:
        error = f"無法讀取 Codex 本機設定。{exc}"
    plugins.sort(key=lambda x: (x["builtin"], x["id"].lower()))
    return {
        "tool": "codex", "available": available, "error": error, "fromConfig": not error, "warning": warning, "managed": managed,
        "plugins": plugins, "marketplaces": marketplaces,
        "capabilities": {
            "toggle": True, "update": False, "install": True, "uninstall": True,
            "marketplaces": True, "marketplaceUpdate": True, "browseMarketplace": True,
        } if available and not error else {},
    }


def _browse_codex_marketplace(home: Path, name: str) -> list[dict]:
    """Only a deliberate request for a known marketplace may invoke plugin list."""
    name = _validate_arg(name, "Marketplace 名稱")
    if not any(m["name"] == name for m in _codex_marketplaces(home, _codex_settings(home))):
        raise ValueError("此設定目錄沒有這個 Marketplace，請重新掃描。")
    cmd = ["codex", "plugin", "list", "--marketplace", name, "--json", "--available"]
    try:
        rc, out, err = _run_cli(cmd, timeout=15, codex_home=home)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Marketplace「{name}」查詢逾時，請稍後重試。") from exc
    if rc != 0:
        raise RuntimeError(err or f"Marketplace「{name}」查詢失敗。")
    try:
        data = json.loads(out)
    except ValueError as exc:
        raise RuntimeError("Codex 未回傳有效的 Marketplace 清單。") from exc
    if not isinstance(data, dict) or not all(isinstance(data.get(k), list) for k in ("installed", "available")):
        raise RuntimeError("Codex 的 Marketplace 清單格式不符。")
    entries = []
    for group in ("installed", "available"):
        for item in data[group]:
            if not isinstance(item, dict) or item.get("marketplaceName") != name:
                continue
            pid = item.get("pluginId")
            if isinstance(pid, str) and pid.partition("@")[2] == name:
                entries.append({"id": pid, "version": item.get("version") or "", "installed": group == "installed"})
    return entries


def list_plugins(tool: str | None = None, force: bool = False) -> dict:
    profiles = _codex_profiles()
    fetchers = {"claude": _list_claude, "agy": _list_agy}
    keys = [*fetchers, *profiles]

    def get_one(key: str) -> dict:
        home = profiles.get(key)
        cache_key = (key, home)
        cached = _PLUGINS_CACHE.get(cache_key)
        if home is None and not force and cached and time.time() - cached[0] < _PLUGINS_CACHE_TTL:
            return cached[1]
        if home is not None:
            res = _list_codex(home)
            res["label"] = _codex_label(home)
            res["profile"] = home.name
        else:
            res = fetchers[key]()
        _PLUGINS_CACHE[cache_key] = (time.time(), res)
        return res

    if tool:
        key = _validate_tool(tool, profiles)
        return {"ok": True, "tools": {key: get_one(key)}}

    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futures = {ex.submit(get_one, key): key for key in keys}
        for fut in concurrent.futures.as_completed(futures):
            key = futures[fut]
            try:
                results[key] = fut.result()
            except Exception as exc:
                results[key] = {"tool": "codex" if key in profiles else key,
                                "label": _codex_label(profiles[key]) if key in profiles else key,
                                "available": False, "error": str(exc), "plugins": [],
                                "marketplaces": [], "capabilities": {}}
    return {"ok": True, "tools": {key: results[key] for key in keys}}


def build_enabled_plugin_skill_map(plugins_payload: dict | None) -> dict[str, list[str]]:
    """從 list_plugins() 結果彙整所有已啟用 Plugin 提供的 skill_id -> [tool: plugin] 對照表。"""
    skill_map: dict[str, list[str]] = {}
    tools = (plugins_payload or {}).get("tools") or {}
    for key, st in tools.items():
        # Extra profiles are independently managed. They must not mark the current CLI's
        # standalone skills as safe to remove in the local cleanup tool.
        if key.startswith("codex:"):
            continue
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
    profiles = _codex_profiles()
    tools = {key: cached for (key, home), (_, cached) in _PLUGINS_CACHE.copy().items()
             if home == profiles.get(key)}
    return build_enabled_plugin_skill_map({"tools": tools})


def run_plugin_action(tool: str, action: str, target: str = "") -> dict:
    profiles = _codex_profiles()
    key = _validate_tool(tool, profiles)
    home = profiles.get(key)
    t = "codex" if home is not None else key
    act = str(action or "").strip().lower()
    switches = {"enable", "disable", "follow", "default-on", "default-off"}
    if home is not None:
        data = shared.info()
        managed = home.parent == Path.home() and home.name in data.get("profiles", [])
        if managed and act in switches and target in data["plugins"]:
            shared.toggle(home, target, act)
            states = {k: list_plugins(k, force=True)["tools"][k] for k in profiles}
            return {"ok": True, "tool": key, "action": act, "toolState": states[key], "codexStates": states}
        if act in switches:
            if act not in ("enable", "disable") or target not in _codex_settings(home).get("plugins", {}):
                raise ValueError("請先核對該目錄已安裝的外掛。")
        elif managed:
            raise ValueError("請由 Agent 使用 codex_plugins.py 管理共用安裝。")
    if not (home is not None and act in switches) and not shutil.which(t):
        raise ValueError(f"本機未安裝 {t} CLI")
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

    elif home is not None:
        if act == "marketplace-list":
            entries = _browse_codex_marketplace(home, target)
            return {"ok": True, "tool": key, "marketplace": target, "entries": entries}
        if act in ("enable", "disable"):
            arg = _validate_arg(target, "Plugin ID")
            cfg_path = set_codex_plugin_enabled(arg, act == "enable", home / "config.toml")
            refreshed = list_plugins(key, force=True)
            return {
                "ok": True,
                "tool": key,
                "action": act,
                "output": f"已更新 {cfg_path}：[plugins.\"{arg}\"] enabled = {'true' if act == 'enable' else 'false'}",
                "toolState": refreshed["tools"][key],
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

    rc, out, err = _run_cli(cmd, timeout=90, codex_home=home)
    if rc != 0:
        detail = err or out or f"指令結束碼 {rc}"
        raise RuntimeError(f"{' '.join(cmd)} 失敗：{detail}")

    refreshed = list_plugins(key, force=True)
    return {
        "ok": True,
        "tool": key,
        "action": act,
        "output": (out or err or "完成").strip(),
        "toolState": refreshed["tools"][key],
    }
