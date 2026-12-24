#!/usr/bin/env python3
"""
CapaRepo 跨平台專案層級掛載工具（支援 macOS / Linux / Windows）。
依 bundles.json 展開勾選的 Skill Bundles，從三層平放總庫（private / public / external）：
- 維持 Codex / Claude / Gemini 原有 symlink 掛載（.agents/skills、.claude/skills、.gemini/skills）
- 額外為 Antigravity (agy) 建立跨平台實體同步目錄（.agent/skills，macOS 優先 APFS CoW Clone、
  Linux 優先 Reflink、Windows／跨磁碟自動退回實體複製，並以 .capa-managed 標記與指紋差量同步）
- 只寫入目標專案的 .git/info/exclude，保持 .gitignore 與 git status 乾淨。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import capa_core as core

MARKER_START = "# >>> CapaRepo managed links >>>"
MARKER_END = "# <<< CapaRepo managed links <<<"
SYMLINK_TOOL_SKILL_DIRS = [".agents/skills", ".claude/skills", ".gemini/skills"]
AGY_SYNC_SKILL_DIR = ".agent/skills"
CAPA_MANAGED_MARKER = ".capa-managed"
SYNC_SKIP_DIRS = {".git", "node_modules", "__pycache__"}
SYNC_SKIP_FILES = {".DS_Store"}
COPY_IGNORE = shutil.ignore_patterns(".git", "node_modules", "__pycache__", ".DS_Store", "*.pyc")


def resolve_dir(target: str) -> Path:
    p = Path(target).expanduser().resolve()
    if not p.is_dir():
        print(f"錯誤：找不到目錄 {target}", file=sys.stderr)
        sys.exit(1)
    return p


def create_symlink(src: Path, dest: Path) -> None:
    if dest.is_symlink() or dest.is_file():
        dest.unlink()
    elif dest.is_dir():
        raise FileExistsError(f"已存在實體目錄：{dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(src, dest, target_is_directory=src.is_dir())


def _handle_remove_readonly(func, path, _exc) -> None:
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except OSError:
        raise


def safe_rmtree(path: Path) -> None:
    if not path.exists() and not path.is_symlink():
        return
    if path.is_symlink() or path.is_file():
        path.unlink()
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_handle_remove_readonly)
    else:
        shutil.rmtree(path, onerror=_handle_remove_readonly)


def is_capa_managed_copy(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink() and (path / CAPA_MANAGED_MARKER).is_file()


def compute_skill_fingerprint(src: Path) -> str:
    """依來源目錄檔案的相對路徑、大小與 mtime_ns 計算輕量指紋，供差量同步略過未變更項目。"""
    hasher = hashlib.sha256()
    records: list[str] = []
    for cur_root, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if d not in SYNC_SKIP_DIRS)
        rel_dir = Path(cur_root).relative_to(src).as_posix()
        for fn in sorted(filenames):
            if fn in SYNC_SKIP_FILES or fn.endswith(".pyc"):
                continue
            fpath = Path(cur_root) / fn
            try:
                st = fpath.stat()
            except OSError:
                continue
            rel_file = fn if rel_dir == "." else f"{rel_dir}/{fn}"
            records.append(f"{rel_file}|{st.st_size}|{st.st_mtime_ns}")
    hasher.update("\n".join(records).encode("utf-8"))
    return hasher.hexdigest()


def _read_managed_marker(dest: Path) -> dict | None:
    marker = dest / CAPA_MANAGED_MARKER
    if not marker.is_file():
        return None
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _write_managed_marker(dest: Path, src: Path, fingerprint: str) -> None:
    payload = {
        "managedBy": "CapaRepo",
        "skill": src.name,
        "source": str(src),
        "fingerprint": fingerprint,
        "syncedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    (dest / CAPA_MANAGED_MARKER).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _needs_python_copytree(src: Path) -> bool:
    for cur_root, dirnames, filenames in os.walk(src):
        if any(d in SYNC_SKIP_DIRS for d in dirnames):
            return True
        for name in (*dirnames, *filenames):
            if (Path(cur_root) / name).is_symlink():
                return True
    return False


def _cleanup_copied_junk(dest: Path) -> None:
    for cur_root, dirnames, filenames in os.walk(dest, topdown=True):
        for d in list(dirnames):
            if d in SYNC_SKIP_DIRS:
                safe_rmtree(Path(cur_root) / d)
                dirnames.remove(d)
        for fn in filenames:
            if fn in SYNC_SKIP_FILES or fn.endswith(".pyc"):
                try:
                    (Path(cur_root) / fn).unlink()
                except OSError:
                    pass


def _copy_skill_tree(src: Path, dest: Path) -> None:
    """
    跨平台複製 skill 目錄：
    - macOS 同磁碟（APFS）優先使用 `cp -cR`（Copy-on-Write 零額外空間）
    - Linux 同磁碟優先嘗試 `cp -a --reflink=auto`
    - Windows、跨磁碟或來源含略過目錄／內部 symlink 時統一使用 Python 標準庫 `shutil.copytree`
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    same_dev = False
    try:
        same_dev = src.stat().st_dev == dest.parent.stat().st_dev
    except OSError:
        same_dev = False

    if same_dev and not _needs_python_copytree(src):
        if sys.platform == "darwin":
            proc = subprocess.run(["cp", "-cR", str(src), str(dest)], capture_output=True)
            if proc.returncode == 0:
                _cleanup_copied_junk(dest)
                return
            safe_rmtree(dest)
        elif sys.platform.startswith("linux"):
            proc = subprocess.run(["cp", "-a", "--reflink=auto", str(src), str(dest)], capture_output=True)
            if proc.returncode == 0:
                _cleanup_copied_junk(dest)
                return
            safe_rmtree(dest)

    shutil.copytree(src, dest, ignore=COPY_IGNORE)


def sync_agy_skill(src: Path, dest: Path) -> bool:
    """
    將單一 Skill 同步至專案的 `.agent/skills/<skill>`（專給 Antigravity / agy）：
    - 若目標已存在非 CapaRepo 管理的實體目錄，保護略過並回傳 False。
    - 若已受管且指紋與來源路徑未變更，直接略過複製並回傳 True。
    """
    if dest.exists() and not dest.is_symlink() and not is_capa_managed_copy(dest):
        print(f"略過（已存在實體目錄/檔案）：{dest}")
        return False

    fingerprint = compute_skill_fingerprint(src)
    if is_capa_managed_copy(dest):
        meta = _read_managed_marker(dest)
        if (
            meta
            and meta.get("fingerprint") == fingerprint
            and meta.get("source") == str(src)
            and (dest / "SKILL.md").is_file()
        ):
            return True
        safe_rmtree(dest)
    elif dest.is_symlink() or dest.is_file():
        dest.unlink()

    _copy_skill_tree(src, dest)
    _write_managed_marker(dest, src, fingerprint)
    return True


def _remove_managed_entry(target: Path) -> None:
    if target.is_symlink():
        target.unlink()
    elif is_capa_managed_copy(target):
        safe_rmtree(target)


def _prune_empty_agy_dirs(project_dir: Path) -> None:
    for rel in (AGY_SYNC_SKILL_DIR, ".agent"):
        d = project_dir / rel
        if d.is_dir() and not d.is_symlink():
            try:
                next(d.iterdir())
            except StopIteration:
                try:
                    d.rmdir()
                except OSError:
                    pass
            except OSError:
                pass


def _read_manifest_entries(project_dir: Path) -> list[str]:
    manifest = project_dir / ".capa" / "linked-manifest.txt"
    if not manifest.is_file():
        return []
    entries: list[str] = []
    for raw in manifest.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("profile=") or line.startswith("bundles="):
            continue
        entries.append(line)
    return entries


def remove_exclude_block(project_dir: Path) -> None:
    exclude_file = project_dir / ".git" / "info" / "exclude"
    if not exclude_file.is_file():
        return
    lines = exclude_file.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    in_block = False
    for line in lines:
        if line == MARKER_START:
            in_block = True
            continue
        if line == MARKER_END:
            in_block = False
            continue
        if not in_block:
            out.append(line)
    while out and out[-1] == "":
        out.pop()
    exclude_file.write_text("\n".join(out) + ("\n" if out else ""), encoding="utf-8")


def write_exclude_block(project_dir: Path, entries: list[str]) -> None:
    git_dir = project_dir / ".git"
    if not git_dir.exists() or not git_dir.is_dir():
        print(f"提示：{project_dir} 不是標準 Git 儲存庫，略過寫入 .git/info/exclude。")
        return

    info_dir = git_dir / "info"
    info_dir.mkdir(parents=True, exist_ok=True)
    exclude_file = info_dir / "exclude"
    if not exclude_file.exists():
        exclude_file.write_text("", encoding="utf-8")

    remove_exclude_block(project_dir)
    existing = exclude_file.read_text(encoding="utf-8")
    block = "\n".join([MARKER_START, *entries, MARKER_END]) + "\n"
    sep = "\n" if existing and not existing.endswith("\n\n") else ""
    if existing and not existing.endswith("\n"):
        sep = "\n\n"
    exclude_file.write_text(existing + sep + block, encoding="utf-8")


def link_single_skill(skill_path: Path, project_dir: Path, linked: list[str]) -> None:
    skill_name = skill_path.name

    # 1. Codex / Claude / Gemini：維持原本 symlink 作法不變
    for tool_dir in SYMLINK_TOOL_SKILL_DIRS:
        dest = project_dir / tool_dir / skill_name
        if dest.exists() and not dest.is_symlink():
            print(f"略過（已存在實體目錄/檔案）：{dest}")
            continue
        create_symlink(skill_path, dest)
        rel = f"{tool_dir}/{skill_name}"
        if rel not in linked:
            linked.append(rel)

    # 2. Antigravity (agy)：於 .agent/skills/<skill> 採跨平台受管實體同步，避開外部 symlink 邊界限制
    agy_dest = project_dir / AGY_SYNC_SKILL_DIR / skill_name
    if sync_agy_skill(skill_path, agy_dest):
        agy_rel = f"{AGY_SYNC_SKILL_DIR}/{skill_name}"
        if agy_rel not in linked:
            linked.append(agy_rel)


def cmd_unlink(project_dir: Path, quiet: bool = False) -> None:
    for rel in _read_manifest_entries(project_dir):
        _remove_managed_entry(project_dir / rel)

    _prune_empty_agy_dirs(project_dir)

    capa_dir = project_dir / ".capa"
    if capa_dir.is_dir():
        safe_rmtree(capa_dir)

    remove_exclude_block(project_dir)
    if not quiet:
        print(f"✓ 已從 {project_dir} 移除 CapaRepo 掛載與 .git/info/exclude 紀錄。")


def mark_external_tracking(capa_dir: Path, managed_elsewhere: bool) -> None:
    """已有自己管理流程的專案放一個標記檔，進度追蹤工具看到就不另建計畫。"""
    marker = capa_dir / "external-tracking"
    if managed_elsewhere:
        marker.write_text("此專案已有指定的管理流程。\n", encoding="utf-8")
    elif marker.is_file():
        marker.unlink()


def cmd_link(project_dir: Path, bundles_arg: str | None = None) -> None:
    bundles = core.normalize_bundles(bundles_arg)
    private_dir = core.get_private_dir()
    bundles_cfg = core.load_bundles()
    _, skill_map = core.collect_skills()

    old_entries = _read_manifest_entries(project_dir)

    # 1. 重建 .capa/rules/ 與本機私有路徑設定（.capa/ 已寫入 .git/info/exclude）
    capa_dir = project_dir / ".capa"
    rules_dir = capa_dir / "rules"
    if rules_dir.is_dir():
        safe_rmtree(rules_dir)
    rules_dir.mkdir(parents=True, exist_ok=True)
    exclude_entries = [".capa/"]

    create_symlink(core.CAPA_ROOT / "docs" / "rules" / "base.md", rules_dir / "base.md")
    create_symlink(core.CAPA_ROOT / "docs" / "coding-standards.md", rules_dir / "coding-standards.md")
    local_env = core.get_local_env_file()
    local_env_link = capa_dir / ".local.env"
    if local_env.is_file():
        create_symlink(local_env, local_env_link)
    elif local_env_link.is_symlink() or local_env_link.is_file():
        local_env_link.unlink()

    # 2. 若包含 company bundle，連結公司補充規則
    company_rule = (
        private_dir / "private-config" / "rules" / "company.md" if private_dir else None
    )
    if "company" in bundles and company_rule and company_rule.is_file():
        create_symlink(company_rule, rules_dir / "company.md")
    mark_external_tracking(capa_dir, "company" in bundles)

    # 3. 依 bundles.json 展開 Skill 名稱，更新 symlink 與 agy 受管實體同步目錄
    skill_ids = core.resolve_bundle_skill_ids(bundles, bundles_cfg)
    linked_skills: list[str] = []
    missing_skills: list[str] = []
    synced_skill_count = 0
    for sid in skill_ids:
        src = skill_map.get(sid)
        if not src:
            missing_skills.append(sid)
            continue
        link_single_skill(src, project_dir, linked_skills)
        synced_skill_count += 1

    # 4. 清理本次已不再掛載的舊項目（保留仍需且未變更的 .agent/skills 實體同步目錄）
    new_set = set(linked_skills)
    for old_rel in old_entries:
        if old_rel not in new_set:
            _remove_managed_entry(project_dir / old_rel)
    _prune_empty_agy_dirs(project_dir)

    bundles_str = ",".join(bundles)
    manifest = capa_dir / "linked-manifest.txt"
    manifest.write_text(
        "\n".join([f"bundles={bundles_str}", *linked_skills]) + "\n", encoding="utf-8"
    )

    exclude_entries.extend(linked_skills)
    write_exclude_block(project_dir, exclude_entries)

    print(f"✓ 已掛載 CapaRepo 至：{project_dir}（bundles: {bundles_str}）")
    print(f"  - 規則連結位置：{rules_dir}")
    print(f"  - 已掛載 Skills 數：{synced_skill_count} 個（Codex/Claude/Gemini 軟連結 + agy .agent/skills 實體同步）")
    if missing_skills:
        print(f"  - 略過本機尚未安裝的 Skills：{', '.join(missing_skills)}")
    print("  - 已寫入 .git/info/exclude（未改動 .gitignore）")


def cmd_resync_all() -> None:
    projects = core.read_projects()
    synced = 0
    failed = 0
    for item in projects:
        p = Path(item["path"])
        manifest = p / ".capa" / "linked-manifest.txt"
        if not (p.is_dir() and manifest.is_file()):
            continue
        bundles = core.normalize_bundles(item.get("bundles"))
        try:
            cmd_link(p, ",".join(bundles))
            synced += 1
        except Exception as exc:
            failed += 1
            print(f"✗ 同步失敗 {p}：{exc}", file=sys.stderr)
    print(f"✓ 全部已掛載專案同步完成：成功 {synced} 個" + (f"，失敗 {failed} 個" if failed else ""))
    if failed:
        sys.exit(1)


def cmd_status(project_dir: Path) -> None:
    manifest = project_dir / ".capa" / "linked-manifest.txt"
    if not manifest.is_file():
        print(f"未掛載：{project_dir}")
        return
    print(f"已掛載專案：{project_dir}")
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if line.strip():
            print(" ", line)


def usage() -> None:
    print(
        "用法：\n"
        "  python3 scripts/setup_links.py link <專案路徑> [bundle1,bundle2,...]\n"
        "  python3 scripts/setup_links.py unlink <專案路徑>\n"
        "  python3 scripts/setup_links.py status <專案路徑>\n"
        "  python3 scripts/setup_links.py resync-all\n\n"
        "範例：\n"
        "  python3 scripts/setup_links.py link /path/to/project\n"
        "  python3 scripts/setup_links.py link /path/to/project default,marketing\n"
        "  python3 scripts/setup_links.py link /path/to/company-project company\n"
        "  python3 scripts/setup_links.py resync-all"
    )


def main() -> None:
    if len(sys.argv) < 2:
        usage()
        sys.exit(1)
    action = sys.argv[1]
    if action == "resync-all":
        cmd_resync_all()
        return

    if len(sys.argv) < 3:
        usage()
        sys.exit(1)
    project_dir = resolve_dir(sys.argv[2])
    bundles_arg = sys.argv[3] if len(sys.argv) >= 4 else None

    if action == "link":
        cmd_link(project_dir, bundles_arg)
    elif action == "unlink":
        cmd_unlink(project_dir)
    elif action == "status":
        cmd_status(project_dir)
    else:
        usage()
        sys.exit(1)


if __name__ == "__main__":
    main()
