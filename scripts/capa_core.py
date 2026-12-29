#!/usr/bin/env python3
"""
CapaRepo 共用核心模組（零外部依賴，供 setup_links.py 與 project-hub.py 共用）：
- 讀取 .local.env 與 PRIVATE_REPO_DIR
- 管理與自動遷移專案清單（managed-projects.json）、分組設定（bundles.json）、外部來源清單（external-skills.json）
- 掃描三層平放 Skill 總庫：KnowRepo/private-skills/、CapaRepo/skills/、CapaRepo/.local-skills/
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
CAPA_ROOT = SCRIPT_DIR.parent

BUNDLE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
SCRIPT_EXTENSIONS = {".py", ".sh", ".bash", ".zsh", ".js", ".ts", ".mjs", ".cjs", ".bat", ".ps1", ".rb"}

MIGRATION_LOCK = threading.Lock()
_pending_migration_notices: list[str] = []
_GIT_DATES_CACHE: dict[tuple[str, str, str], dict[str, int]] = {}


def get_local_env_file() -> Path:
    return CAPA_ROOT / ".local.env"


def get_public_skills_dir() -> Path:
    return CAPA_ROOT / "skills"


def get_external_skills_dir() -> Path:
    return CAPA_ROOT / ".local-skills"


def get_public_bundles_file() -> Path:
    return CAPA_ROOT / "bundles.json"


def get_local_projects_file() -> Path:
    return CAPA_ROOT / ".local-projects.json"


def get_local_bundles_file() -> Path:
    return CAPA_ROOT / ".local-bundles.json"


def get_local_external_file() -> Path:
    return CAPA_ROOT / ".local-external-skills.json"


def load_local_env() -> dict[str, str]:
    env_file = get_local_env_file()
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


def get_private_skills_dir() -> Path | None:
    priv = get_private_dir()
    return (priv / "private-skills") if priv else None


def get_projects_config_path() -> Path:
    priv = get_private_dir()
    if priv:
        cfg = priv / "private-config" / "managed-projects.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        return cfg
    return get_local_projects_file()


def get_bundles_config_path() -> Path:
    priv = get_private_dir()
    if priv:
        cfg = priv / "private-config" / "bundles.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        return cfg
    return get_local_bundles_file()


def get_external_manifest_path() -> Path:
    priv = get_private_dir()
    if priv:
        cfg = priv / "private-config" / "external-skills.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        return cfg
    return get_local_external_file()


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


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _read_json_dict(path: Path) -> dict | None:
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("JSON 根節點不是物件")
    return data


def _record_notice(msg: str) -> None:
    _pending_migration_notices.append(msg)
    print(f"✓ {msg}")


def consume_migration_notices() -> list[str]:
    with MIGRATION_LOCK:
        notices = list(_pending_migration_notices)
        _pending_migration_notices.clear()
        return notices


def _archive_migrated(path: Path) -> None:
    # Reconnecting after a period without KnowRepo must preserve previous backups.
    backup = path.with_suffix(path.suffix + ".migrated")
    index = 1
    while os.path.lexists(backup):
        backup = path.with_suffix(path.suffix + f".migrated.{index}")
        index += 1
    path.rename(backup)


def _migrate_projects_locked(priv: Path) -> None:
    local_file = get_local_projects_file()
    if not local_file.is_file():
        return
    try:
        local_data = _read_json_dict(local_file)
    except Exception as exc:
        print(f"警告：無法解析 {local_file}，略過自動遷移：{exc}", file=sys.stderr)
        return
    local_items = _normalize_project_items((local_data or {}).get("projects", []))

    private_cfg = priv / "private-config" / "managed-projects.json"
    private_items: list[dict] = []
    if private_cfg.is_file():
        try:
            private_data = _read_json_dict(private_cfg)
        except Exception as exc:
            print(f"警告：無法解析 {private_cfg}，略過自動遷移：{exc}", file=sys.stderr)
            return
        private_items = _normalize_project_items((private_data or {}).get("projects", []))

    existing_keys = {_project_path_key(item["path"]) for item in private_items}
    added: list[dict] = []
    for item in local_items:
        key = _project_path_key(item["path"])
        if key not in existing_keys:
            existing_keys.add(key)
            private_items.append(item)
            added.append(item)

    if added:
        _write_json(private_cfg, {"projects": private_items})
    _archive_migrated(local_file)
    if added:
        _record_notice(f"已自動從 .local-projects.json 繼承 {len(added)} 個專案至 {private_cfg}")


def _normalize_bundles_dict(raw_bundles) -> dict[str, dict]:
    result: dict[str, dict] = {}
    if isinstance(raw_bundles, dict):
        for bid, cfg in raw_bundles.items():
            key = str(bid).strip()
            if not key or not isinstance(cfg, dict):
                continue
            raw_skills = cfg.get("skills", [])
            skills: list[str] = []
            if isinstance(raw_skills, list):
                for s in raw_skills:
                    sid = str(s).strip()
                    if sid and sid not in skills:
                        skills.append(sid)
            result[key] = {
                "label": str(cfg.get("label") or key).strip() or key,
                "description": str(cfg.get("description") or "").strip(),
                "skills": skills,
            }
    if "default" not in result:
        result = {
            "default": {
                "label": "通用",
                "description": "所有專案預設必含的通用規則與日常 Skills",
                "skills": [],
            },
            **result,
        }
    return result


def _migrate_bundles_locked(priv: Path) -> None:
    local_file = get_local_bundles_file()
    if not local_file.is_file():
        return
    try:
        local_data = _read_json_dict(local_file)
    except Exception as exc:
        print(f"警告：無法解析 {local_file}，略過自動遷移：{exc}", file=sys.stderr)
        return
    local_bundles = _normalize_bundles_dict((local_data or {}).get("bundles", {}))

    private_cfg = priv / "private-config" / "bundles.json"
    if not private_cfg.is_file():
        _write_json(private_cfg, {"bundles": local_bundles})
        _archive_migrated(local_file)
        _record_notice(f"已自動將 .local-bundles.json 繼承至 {private_cfg}")
        return

    try:
        private_data = _read_json_dict(private_cfg)
    except Exception as exc:
        print(f"警告：無法解析 {private_cfg}，略過自動遷移：{exc}", file=sys.stderr)
        return
    private_bundles = _normalize_bundles_dict((private_data or {}).get("bundles", {}))
    added_count = 0
    for bid, cfg in local_bundles.items():
        if bid not in private_bundles:
            private_bundles[bid] = cfg
            added_count += 1
        else:
            existing_skills = private_bundles[bid]["skills"]
            for s in cfg["skills"]:
                if s not in existing_skills:
                    existing_skills.append(s)
                    added_count += 1
    if added_count:
        _write_json(private_cfg, {"bundles": private_bundles})
    _archive_migrated(local_file)
    if added_count:
        _record_notice(f"已自動將 .local-bundles.json 合併繼承至 {private_cfg}")


def _migrate_external_locked(priv: Path) -> None:
    local_file = get_local_external_file()
    if not local_file.is_file():
        return
    try:
        local_data = _read_json_dict(local_file)
    except Exception as exc:
        print(f"警告：無法解析 {local_file}，略過自動遷移：{exc}", file=sys.stderr)
        return
    local_skills = (local_data or {}).get("skills", {})
    if not isinstance(local_skills, dict):
        return

    private_cfg = priv / "private-config" / "external-skills.json"
    private_skills: dict[str, dict] = {}
    if private_cfg.is_file():
        try:
            private_data = _read_json_dict(private_cfg)
        except Exception as exc:
            print(f"警告：無法解析 {private_cfg}，略過自動遷移：{exc}", file=sys.stderr)
            return
        if isinstance((private_data or {}).get("skills"), dict):
            private_skills = dict(private_data["skills"])

    added = 0
    for sid, meta in local_skills.items():
        if sid not in private_skills and isinstance(meta, dict):
            private_skills[sid] = meta
            added += 1
    if added:
        _write_json(private_cfg, {"skills": private_skills})
    _archive_migrated(local_file)
    if added:
        _record_notice(f"已自動將 .local-external-skills.json 中的 {added} 筆外部 Skill 紀錄繼承至 {private_cfg}")


def migrate_all_local_configs_if_needed() -> None:
    with MIGRATION_LOCK:
        priv = get_private_dir()
        if not priv:
            return
        _migrate_projects_locked(priv)
        _migrate_bundles_locked(priv)
        _migrate_external_locked(priv)


def read_projects() -> list[dict]:
    migrate_all_local_configs_if_needed()
    cfg = get_projects_config_path()
    if not cfg.is_file():
        return []
    try:
        data = _read_json_dict(cfg)
        return _normalize_project_items((data or {}).get("projects", []))
    except Exception:
        return []


def save_projects(items: list[dict]) -> None:
    migrate_all_local_configs_if_needed()
    _write_json(get_projects_config_path(), {"projects": items})


def load_public_bundles() -> dict[str, dict]:
    pub = get_public_bundles_file()
    if not pub.is_file():
        return _normalize_bundles_dict({})
    try:
        data = _read_json_dict(pub)
        return _normalize_bundles_dict((data or {}).get("bundles", {}))
    except Exception:
        return _normalize_bundles_dict({})


def load_bundles() -> dict[str, dict]:
    migrate_all_local_configs_if_needed()
    personal = get_bundles_config_path()
    if personal.is_file():
        try:
            data = _read_json_dict(personal)
            return _normalize_bundles_dict((data or {}).get("bundles", {}))
        except Exception:
            pass
    return load_public_bundles()


def get_active_bundles_path() -> Path:
    migrate_all_local_configs_if_needed()
    personal = get_bundles_config_path()
    if personal.is_file():
        return personal
    return get_public_bundles_file()


def save_bundles(bundles: dict[str, dict]) -> Path:
    migrate_all_local_configs_if_needed()
    normalized = _normalize_bundles_dict(bundles)
    cfg = get_bundles_config_path()
    _write_json(cfg, {"bundles": normalized})
    return cfg


def load_external_manifest() -> dict[str, dict]:
    migrate_all_local_configs_if_needed()
    cfg = get_external_manifest_path()
    if not cfg.is_file():
        return {}
    try:
        data = _read_json_dict(cfg)
        skills = (data or {}).get("skills", {})
        return skills if isinstance(skills, dict) else {}
    except Exception:
        return {}


def save_external_manifest(skills_map: dict[str, dict]) -> Path:
    migrate_all_local_configs_if_needed()
    cfg = get_external_manifest_path()
    _write_json(cfg, {"skills": skills_map})
    return cfg


def parse_skill_meta(skill_md: Path) -> tuple[str, str]:
    name, desc, _ = _skill_metadata(skill_md)
    return name, desc


def _skill_metadata(skill_md: Path) -> tuple[str, str, bool]:
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", text, re.DOTALL)
    name = skill_md.parent.name
    desc = ""
    declared_custom = False
    if m:
        in_metadata = False
        lines = m.group(1).splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if not line or line.startswith("#") or ":" not in line:
                i += 1
                continue
            k, v = line.split(":", 1)
            k = k.strip().lower()
            v = v.strip()
            if not lines[i][0].isspace():
                in_metadata = k == "metadata" and not v
            elif in_metadata and k == "origin":
                declared_custom = v.strip("'\"") == "custom"
            if k == "name" and v:
                name = v.strip("'\"")
            elif k == "description":
                if v in ("|", ">", ">-", "|-"):
                    buf = []
                    i += 1
                    while i < len(lines) and (
                        lines[i].startswith(" ") or lines[i].startswith("\t") or not lines[i].strip()
                    ):
                        if lines[i].strip():
                            buf.append(lines[i].strip())
                        i += 1
                    desc = " ".join(buf)
                    continue
                else:
                    desc = v.strip("'\"")
            i += 1
    return name, desc, declared_custom


def detect_has_scripts(skill_dir: Path) -> bool:
    if (skill_dir / "scripts").is_dir():
        return True
    skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv"}
    for cur_root, dirnames, filenames in os.walk(skill_dir):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        for fn in filenames:
            if Path(fn).suffix.lower() in SCRIPT_EXTENSIONS:
                return True
    return False


def parse_source_md(source_md: Path) -> dict | None:
    if not source_md.is_file():
        return None
    text = source_md.read_text(encoding="utf-8", errors="replace")
    info: dict[str, str] = {}

    def extract(patterns: list[str]) -> str:
        for pat in patterns:
            m = re.search(pat, text, re.IGNORECASE | re.MULTILINE)
            if m:
                return m.group(1).strip().strip("`").strip()
        return ""

    repo_url = extract([
        r"[-*]\s*\*\*Repository\*\*\s*[:：]\s*(https?://[^\s)\]>\"']+)",
        r"Repository\s*[:：]\s*(https?://[^\s)\]>\"']+)",
    ])
    if not repo_url:
        m = re.search(r"https?://github\.com/[^\s)\]>\"']+", text)
        if m:
            repo_url = m.group(0).rstrip(".,;:")
    if repo_url:
        info["repoUrl"] = repo_url.removesuffix(".git").rstrip("/")

    subpath = extract([
        r"[-*]\s*\*\*Path\*\*\s*[:：]\s*`?([^`\n]+)`?",
        r"Path\s*[:：]\s*`?([^`\n]+)`?",
    ])
    if subpath:
        info["subpath"] = subpath

    branch = extract([
        r"[-*]\s*\*\*Branch\*\*\s*[:：]\s*`?([^`\n]+)`?",
        r"Branch\s*[:：]\s*`?([^`\n]+)`?",
    ])
    if branch:
        info["branch"] = branch

    commit = extract([
        r"[-*]\s*\*\*Commit\*\*\s*[:：]\s*`?([0-9a-fA-F]{6,40})`?",
        r"Commit\s*[:：]\s*`?([0-9a-fA-F]{6,40})`?",
    ])
    if commit:
        info["commit"] = commit

    imported_at = extract([
        r"[-*]\s*\*\*(?:Updated|Imported|收整日期)\*\*\s*[:：]\s*(\d{4}-\d{2}-\d{2})",
    ])
    if imported_at:
        info["importedAt"] = imported_at

    local_mod = extract([
        r"[-*]\s*\*\*(?:Local Modifications|本地修改)\*\*\s*[:：]\s*([^\n]+)",
    ])
    if local_mod:
        info["localModifications"] = local_mod

    return info or None


def _dir_latest_mtime(skill_dir: Path) -> int:
    latest = 0.0
    try:
        latest = skill_dir.stat().st_mtime
        for cur_root, dirnames, filenames in os.walk(skill_dir):
            dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", "__pycache__")]
            for fn in filenames:
                if fn == ".DS_Store":
                    continue
                try:
                    mt = os.stat(os.path.join(cur_root, fn)).st_mtime
                    if mt > latest:
                        latest = mt
                except OSError:
                    pass
    except OSError:
        pass
    return int(latest)


def _get_repo_skill_git_timestamps(repo_dir: Path, rel_root: str, skill_ids: set[str]) -> tuple[dict[str, int], set[str]]:
    """
    取得 Git Repo 中各 Skill 的最後內容提交時間（忽略純搬移 rename），
    並回傳有未提交內容修改的 dirty skill 集合。
    """
    if not skill_ids or not (repo_dir / ".git").exists():
        return {}, set()
    try:
        head_proc = subprocess.run(
            ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        head_sha = head_proc.stdout.strip() if head_proc.returncode == 0 else ""
    except Exception:
        return {}, set()

    cache_key = (str(repo_dir.resolve()), rel_root, head_sha)
    dates = _GIT_DATES_CACHE.get(cache_key)
    if dates is None and head_sha:
        dates = {}
        try:
            proc = subprocess.run(
                ["git", "-C", str(repo_dir), "log", "-M", "--diff-filter=AM", "--format=__TS__%ct", "--name-only", "--", rel_root],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if proc.returncode == 0:
                cur_ts = 0
                for line in proc.stdout.splitlines():
                    if line.startswith("__TS__"):
                        try:
                            cur_ts = int(line[6:])
                        except ValueError:
                            cur_ts = 0
                        continue
                    if not line or not cur_ts:
                        continue
                    parts = line.split("/")
                    for idx in (1, 2):
                        if len(parts) > idx and parts[idx] in skill_ids and parts[idx] not in dates:
                            dates[parts[idx]] = cur_ts
            _GIT_DATES_CACHE[cache_key] = dates
        except Exception:
            dates = {}

    dirty: set[str] = set()
    try:
        st_proc = subprocess.run(
            ["git", "-C", str(repo_dir), "status", "--porcelain", "--", rel_root],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if st_proc.returncode == 0:
            for raw in st_proc.stdout.splitlines():
                if len(raw) < 4:
                    continue
                xy = raw[:2]
                # 純搬移（R  old -> new）且工作樹未修改不算內容變更
                if xy == "R ":
                    continue
                path_part = raw[3:].split(" -> ")[-1].strip().strip('"')
                parts = path_part.split("/")
                for idx in (1, 2):
                    if len(parts) > idx and parts[idx] in skill_ids:
                        dirty.add(parts[idx])
    except Exception:
        pass

    return (dates or {}), dirty


def _parse_installed_ts(val: str) -> int:
    if not val:
        return 0
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(val.strip(), fmt).timestamp())
        except ValueError:
            pass
    return 0


def iter_skill_dirs(root: Path) -> list[Path]:
    """
    列出總庫裡的 Skill。成套的 Skill 可放在同一個套件資料夾，
    套件資料夾自己沒有 SKILL.md，只往下找一層。
    """
    def folders(parent: Path) -> list[Path]:
        return [p for p in sorted(parent.iterdir(), key=lambda p: p.name.lower())
                if p.is_dir() and not p.name.startswith(".")]

    found: list[Path] = []
    for item in folders(root):
        candidates = [item] if (item / "SKILL.md").is_file() else folders(item)
        found.extend(p for p in candidates if (p / "SKILL.md").is_file())
    return found


def is_library_skill(path: Path) -> bool:
    """確認路徑真的是三個總庫之一裡的 Skill，刪除或覆寫前使用。"""
    roots = [get_public_skills_dir(), get_external_skills_dir(), get_private_skills_dir()]
    return any(path.resolve() == p.resolve() for root in roots if root and root.is_dir() for p in iter_skill_dirs(root))


def collect_skills() -> tuple[list[dict], dict[str, Path]]:
    """
    掃描三個總庫（優先權：private > public > external），含套件資料夾裡的 Skill。
    回傳 (skills_list, skill_path_map)。
    """
    ext_manifest = load_external_manifest()
    roots: list[tuple[str, Path, Path | None, str]] = []
    priv_dir = get_private_dir()
    priv_skills = get_private_skills_dir()
    if priv_dir and priv_skills and priv_skills.is_dir():
        roots.append(("private", priv_skills, priv_dir, "private-skills"))
    pub_skills = get_public_skills_dir()
    if pub_skills.is_dir():
        roots.append(("public", pub_skills, CAPA_ROOT, "skills"))
    ext_skills = get_external_skills_dir()
    if ext_skills.is_dir():
        roots.append(("external", ext_skills, None, ""))

    skills: list[dict] = []
    path_map: dict[str, Path] = {}

    for source_type, root, repo_dir, rel_root in roots:
        dir_items = iter_skill_dirs(root)
        candidate_ids = {item.name for item in dir_items if item.name not in path_map}
        git_dates: dict[str, int] = {}
        dirty_ids: set[str] = set()
        if repo_dir and rel_root and candidate_ids:
            git_dates, dirty_ids = _get_repo_skill_git_timestamps(repo_dir, rel_root, candidate_ids)

        for item in dir_items:
            sid = item.name
            if sid in path_map:
                continue
            skill_md = item / "SKILL.md"
            path_map[sid] = item
            name, desc, declared_custom = _skill_metadata(skill_md)
            has_source_md = (item / "SOURCE.md").is_file()
            authored = sid.startswith("eso-") or (source_type == "private" and declared_custom)
            origin = "custom" if source_type != "external" and authored and not has_source_md else "external"
            source_info = None
            if source_type == "external":
                source_info = ext_manifest.get(sid) or {}
            elif has_source_md:
                source_info = parse_source_md(item / "SOURCE.md")

            if source_type == "external":
                inst_ts = _parse_installed_ts(str((source_info or {}).get("installedAt") or ""))
                fs_ts = _dir_latest_mtime(item)
                updated_ts = max(inst_ts, fs_ts)
            elif sid in dirty_ids or sid not in git_dates:
                updated_ts = _dir_latest_mtime(item)
            else:
                updated_ts = git_dates[sid]

            updated_at = datetime.fromtimestamp(updated_ts).strftime("%Y-%m-%d") if updated_ts > 0 else ""

            skills.append(
                {
                    "id": sid,
                    "name": name,
                    "description": desc,
                    "source": source_type,
                    "origin": origin,
                    "path": str(item),
                    "hasScripts": detect_has_scripts(item),
                    "sourceInfo": source_info,
                    "hasUpstream": bool(source_info and source_info.get("repoUrl")),
                    "updatedAt": updated_at,
                    "updatedTs": updated_ts,
                }
            )

    skills.sort(key=lambda s: (s["id"].lower()))
    return skills, path_map


def resolve_bundle_skill_ids(selected_bundles: list[str], bundles_cfg: dict[str, dict] | None = None) -> list[str]:
    cfg = bundles_cfg if bundles_cfg is not None else load_bundles()
    ordered_bundles = normalize_bundles(selected_bundles)
    resolved: list[str] = []
    for bid in ordered_bundles:
        entry = cfg.get(bid)
        if not entry:
            continue
        for sid in entry.get("skills", []):
            if sid not in resolved:
                resolved.append(sid)
    return resolved
