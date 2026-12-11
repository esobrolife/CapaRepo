#!/usr/bin/env python3
"""
CapaRepo 本機專案批次掃描與散落 Skills 盤點／納管／安全清理模組（零外部依賴）：
- 掃描母資料夾找出所有 Git 專案（供初次快速建立專案清單）
- 唯讀盤點五大工具全域目錄與已納管專案內的舊 Skills，自動排除 CapaRepo 管理的 symlink
- 依 Skill ID 分組為「與總庫重複（可安全清理）」與「本機獨有（可一鍵納管至 .local-skills/）」
- 清理時絕不永久 rm -rf：symlink 僅解除連結，實體目錄一律移至 macOS ~/.Trash 或 ~/.capa-trash 備份區
"""

from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import capa_core as core

PROJECT_SCAN_SKIP_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "Pods",
    "DerivedData",
    "build",
    "dist",
    "target",
    ".Trash",
    "Library",
}

PROJECT_TOOL_DIRS = (
    (".claude/skills", "Claude"),
    (".agents/skills", "Agents/Codex"),
    (".gemini/skills", "Gemini/agy"),
)

COPY_IGNORE = shutil.ignore_patterns(".git", "node_modules", "__pycache__", ".DS_Store", "*.pyc")


def get_global_skill_roots() -> list[tuple[str, str, Path]]:
    home = Path.home()
    return [
        ("global:claude", "Claude Code 全域 (~/.claude/skills)", home / ".claude" / "skills"),
        ("global:codex", "Codex 全域 (~/.codex/skills)", home / ".codex" / "skills"),
        ("global:gemini", "Gemini / agy 全域 (~/.gemini/skills)", home / ".gemini" / "skills"),
        ("global:gemini-config", "Gemini / agy 設定全域 (~/.gemini/config/skills)", home / ".gemini" / "config" / "skills"),
        ("global:agents", "Agents 全域 (~/.agents/skills)", home / ".agents" / "skills"),
    ]


def _get_managed_skill_roots() -> list[Path]:
    roots = [
        core.get_public_skills_dir().resolve(),
        core.get_external_skills_dir().resolve(),
    ]
    priv_skills = core.get_private_skills_dir()
    if priv_skills:
        roots.append(priv_skills.resolve())
    return roots


def _is_capa_managed_symlink(entry: Path, managed_roots: list[Path]) -> bool:
    if not entry.is_symlink():
        return False
    try:
        resolved = entry.resolve()
    except OSError:
        return False
    return any(resolved.is_relative_to(r) for r in managed_roots)


def _count_unmanaged_project_skills(project_dir: Path, managed_roots: list[Path]) -> int:
    seen_ids: set[str] = set()
    for rel, _ in PROJECT_TOOL_DIRS:
        d = project_dir / rel
        if not d.is_dir():
            continue
        try:
            for item in d.iterdir():
                if item.name.startswith("."):
                    continue
                if _is_capa_managed_symlink(item, managed_roots):
                    continue
                if item.is_dir() and (item / "SKILL.md").is_file():
                    seen_ids.add(item.name)
        except OSError:
            pass
    return len(seen_ids)


def scan_parent_for_projects(parent_dir: str, max_depth: int = 3) -> dict:
    raw = str(parent_dir or "").strip()
    if not raw:
        raise ValueError("請提供要掃描的母資料夾路徑")
    parent = Path(raw).expanduser().resolve()
    if not parent.is_dir():
        raise ValueError(f"找不到資料夾：{parent}")

    excluded_repos: set[Path] = {core.CAPA_ROOT.resolve()}
    priv = core.get_private_dir()
    if priv:
        excluded_repos.add(priv.resolve())

    existing_paths: set[Path] = set()
    for item in core.read_projects():
        try:
            existing_paths.add(Path(item["path"]).expanduser().resolve())
        except Exception:
            pass

    managed_roots = _get_managed_skill_roots()
    found: list[dict] = []

    def walk_dir(cur: Path, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            entries = sorted(cur.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return
        for child in entries:
            if not child.is_dir() or child.is_symlink():
                continue
            name = child.name
            if name.startswith(".") or name in PROJECT_SCAN_SKIP_DIRS:
                continue
            resolved = child.resolve()
            if resolved in excluded_repos:
                continue
            if (child / ".git").exists():
                found.append(
                    {
                        "name": child.name,
                        "path": str(resolved),
                        "relPath": child.relative_to(parent).as_posix(),
                        "localSkillCount": _count_unmanaged_project_skills(resolved, managed_roots),
                        "alreadyAdded": resolved in existing_paths,
                    }
                )
                # 不再往下掃子模組或專案內部
                continue
            walk_dir(child, depth + 1)

    walk_dir(parent, 1)
    found.sort(key=lambda x: (x["alreadyAdded"], -x["localSkillCount"], x["relPath"].lower()))
    return {
        "ok": True,
        "parent": str(parent),
        "projects": found,
    }


def _collect_allowed_cleanup_roots() -> list[tuple[str, str, str, Path]]:
    """回傳所有允許掃描與安全清理的 (scope_type, scope_id, scope_label, dir_path)。"""
    roots: list[tuple[str, str, str, Path]] = []
    seen_real_dirs: set[Path] = set()

    for scope_id, label, d in get_global_skill_roots():
        if d.is_dir():
            rd = d.resolve()
            if rd not in seen_real_dirs:
                seen_real_dirs.add(rd)
                roots.append(("global", scope_id, label, d))

    for proj in core.read_projects():
        p = Path(proj["path"])
        if not p.is_dir():
            continue
        pname = proj.get("name") or p.name
        for rel, tool_label in PROJECT_TOOL_DIRS:
            d = p / rel
            if d.is_dir():
                rd = d.resolve()
                if rd not in seen_real_dirs:
                    seen_real_dirs.add(rd)
                    roots.append(("project", f"project:{pname}:{rel}", f"專案 {pname}（{tool_label}）", d))

    return roots


def audit_local_skills_summary() -> dict:
    """極速統計重複與未納管 Skill 數量（不讀 SKILL.md 內文、不掃 scripts），供首頁即時顯示徽章。"""
    managed_skills, _ = core.collect_skills()
    managed_ids = {s["id"] for s in managed_skills}
    managed_roots = _get_managed_skill_roots()
    scan_roots = _collect_allowed_cleanup_roots()

    dup_ids: set[str] = set()
    unm_ids: set[str] = set()
    for _, _, _, root_dir in scan_roots:
        try:
            children = list(root_dir.iterdir())
        except OSError:
            continue
        for entry in children:
            if entry.name.startswith("."):
                continue
            if _is_capa_managed_symlink(entry, managed_roots):
                continue
            if entry.is_dir() and (entry / "SKILL.md").is_file():
                if entry.name in managed_ids:
                    dup_ids.add(entry.name)
                else:
                    unm_ids.add(entry.name)

    return {
        "duplicatesCount": len(dup_ids),
        "unmanagedCount": len(unm_ids),
        "totalCount": len(dup_ids) + len(unm_ids),
    }


def audit_local_skills(plugin_skill_map: dict[str, list[str]] | None = None) -> dict:
    """
    唯讀盤點本機全域與已納管專案中的舊 Skills，依 Skill ID 分組：
    - duplicates：與 CapaRepo / KnowRepo / .local-skills 同名（重複載入）
    - unmanaged：本機獨有、尚未納管（可勾選匯入至 .local-skills/）
    """
    managed_skills, _ = core.collect_skills()
    managed_by_id = {s["id"]: s for s in managed_skills}
    managed_roots = _get_managed_skill_roots()
    scan_roots = _collect_allowed_cleanup_roots()

    grouped: dict[str, dict] = {}
    scanned_project_count = len([p for p in core.read_projects() if Path(p["path"]).is_dir()])

    for scope_type, scope_id, scope_label, root_dir in scan_roots:
        try:
            children = sorted(root_dir.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue

        for entry in children:
            if entry.name.startswith("."):
                continue
            if _is_capa_managed_symlink(entry, managed_roots):
                continue

            is_sym = entry.is_symlink()
            sym_target = ""
            if is_sym:
                try:
                    sym_target = os.readlink(entry)
                except OSError:
                    sym_target = ""
                # 若為失效 symlink（非 CapaRepo），仍略過或標註；只針對可讀 SKILL.md 的有效目錄
                if not (entry.is_dir() and (entry / "SKILL.md").is_file()):
                    continue
            else:
                if not (entry.is_dir() and (entry / "SKILL.md").is_file()):
                    continue

            sid = entry.name
            if sid not in grouped:
                name, desc = core.parse_skill_meta(entry / "SKILL.md")
                managed = managed_by_id.get(sid)
                grouped[sid] = {
                    "id": sid,
                    "name": name,
                    "description": desc,
                    "category": "duplicate" if managed else "unmanaged",
                    "managedSource": managed["source"] if managed else None,
                    "hasScripts": core.detect_has_scripts(entry),
                    "pluginOverlaps": (plugin_skill_map or {}).get(sid, []),
                    "locations": [],
                }

            grouped[sid]["locations"].append(
                {
                    "path": str(entry),
                    "scopeType": scope_type,
                    "scopeId": scope_id,
                    "scopeLabel": scope_label,
                    "isSymlink": is_sym,
                    "symlinkTarget": sym_target,
                }
            )

    duplicates = sorted(
        [g for g in grouped.values() if g["category"] == "duplicate"],
        key=lambda x: (-len(x["locations"]), x["id"].lower()),
    )
    unmanaged = sorted(
        [g for g in grouped.values() if g["category"] == "unmanaged"],
        key=lambda x: (-len(x["locations"]), x["id"].lower()),
    )

    # 也列出「總庫裡已有的 Skill 跟目前啟用 Plugin 撞名」的清單
    plugin_conflicts: list[dict] = []
    if plugin_skill_map:
        for s in managed_skills:
            overlaps = plugin_skill_map.get(s["id"], [])
            if overlaps:
                plugin_conflicts.append(
                    {
                        "id": s["id"],
                        "source": s["source"],
                        "plugins": overlaps,
                    }
                )

    return {
        "ok": True,
        "scannedProjectCount": scanned_project_count,
        "duplicatesCount": len(duplicates),
        "unmanagedCount": len(unmanaged),
        "totalLocations": sum(len(x["locations"]) for x in grouped.values()),
        "duplicates": duplicates,
        "unmanaged": unmanaged,
        "pluginConflicts": plugin_conflicts,
    }


def _safe_trash_entry(target: Path, allowed_parents: set[Path], ts: str) -> str:
    """安全移除單一舊 Skill：symlink 只 unlink；實體目錄移入系統垃圾桶或 ~/.capa-trash。"""
    parent_resolved = target.parent.resolve()
    if parent_resolved not in allowed_parents:
        raise ValueError(f"安全檢查失敗：不允許清理不在掃描範圍內的路徑 {target}")

    if not target.exists() and not target.is_symlink():
        return "already_gone"

    if target.is_symlink():
        target.unlink()
        return "unlinked_symlink"

    # 實體目錄移至安全垃圾桶（絕不 rm -rf）
    trash_root: Path
    mac_trash = Path.home() / ".Trash"
    if sys.platform == "darwin" and mac_trash.is_dir():
        trash_root = mac_trash
        dest = trash_root / f"{target.name}-capa-{ts}"
        idx = 1
        while dest.exists():
            dest = trash_root / f"{target.name}-capa-{ts}-{idx}"
            idx += 1
    else:
        trash_root = Path.home() / ".capa-trash" / ts
        trash_root.mkdir(parents=True, exist_ok=True)
        dest = trash_root / target.name
        idx = 1
        while dest.exists():
            dest = trash_root / f"{target.name}-{idx}"
            idx += 1

    shutil.move(str(target), str(dest))
    return str(dest)


def apply_local_audit_actions(
    trash_paths: list[str],
    import_items: list[dict],
    target_bundles: list[str],
) -> dict:
    """
    批次執行使用者的整理決定：
    - import_items: [{ "id": "wrangler", "sourcePath": "...", "cleanupPaths": [...] }]
      將選中的本機獨有 Skill 複製納管至 CapaRepo/.local-skills/<id>/，並可選將原散落路徑移入安全垃圾桶
    - trash_paths: 針對重複項目，將指定的舊副本路徑安全移入垃圾桶／解除 symlink
    """
    allowed_parents = {root_dir.resolve() for _, _, _, root_dir in _collect_allowed_cleanup_roots()}
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    ext_root = core.get_external_skills_dir()
    ext_root.mkdir(parents=True, exist_ok=True)
    _, existing_map = core.collect_skills()

    imported: list[str] = []
    trashed: list[str] = []
    skipped: list[str] = []
    errors: list[str] = []

    # 1. 先處理納管匯入（確保先複製成功，再清理舊位置）
    for item in import_items or []:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or "").strip()
        src_str = str(item.get("sourcePath") or "").strip()
        cleanup_paths = item.get("cleanupPaths") or []
        if not sid or not src_str:
            continue
        if "/" in sid or "\\" in sid or ".." in sid:
            errors.append(f"{sid}：名稱不合法")
            continue
        src = Path(src_str)
        if src.parent.resolve() not in allowed_parents:
            errors.append(f"{sid}：來源路徑不在允許的掃描範圍內")
            continue
        real_src = src.resolve()
        if not (real_src.is_dir() and (real_src / "SKILL.md").is_file()):
            errors.append(f"{sid}：找不到有效的 SKILL.md")
            continue
        dest = ext_root / sid
        if sid in existing_map or dest.exists():
            skipped.append(f"{sid}（總庫已存在）")
        else:
            shutil.copytree(real_src, dest, ignore=COPY_IGNORE)
            imported.append(sid)

        # 複製成功（或已存在）才清理指定的舊散落路徑
        for cp in cleanup_paths:
            try:
                res = _safe_trash_entry(Path(str(cp)), allowed_parents, ts)
                if res != "already_gone":
                    trashed.append(str(cp))
            except Exception as exc:
                errors.append(f"清理 {cp} 失敗：{exc}")

    # 2. 處理重複項目的安全清理
    for tp in trash_paths or []:
        p_str = str(tp or "").strip()
        if not p_str:
            continue
        try:
            res = _safe_trash_entry(Path(p_str), allowed_parents, ts)
            if res != "already_gone":
                trashed.append(p_str)
        except Exception as exc:
            errors.append(f"清理 {p_str} 失敗：{exc}")

    # 3. 將新納管的 Skills 加入指定 Bundles（選填）
    affected_bundles: set[str] = set()
    clean_targets = [str(b).strip() for b in (target_bundles or []) if str(b).strip()]
    if imported and clean_targets:
        bundles_cfg = core.load_bundles()
        changed = False
        for bid in clean_targets:
            if bid in bundles_cfg:
                for sid in imported:
                    if sid not in bundles_cfg[bid]["skills"]:
                        bundles_cfg[bid]["skills"].append(sid)
                        changed = True
                        affected_bundles.add(bid)
        if changed:
            core.save_bundles(bundles_cfg)

    trash_hint = "~/.Trash" if sys.platform == "darwin" else "~/.capa-trash"
    return {
        "imported": imported,
        "trashedCount": len(trashed),
        "skipped": skipped,
        "errors": errors,
        "affectedBundles": sorted(affected_bundles),
        "trashLocation": trash_hint,
    }
