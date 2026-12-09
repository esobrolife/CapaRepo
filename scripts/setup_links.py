#!/usr/bin/env python3
"""
CapaRepo 跨平台專案層級掛載工具（支援 macOS / Linux / Windows）。
支援多選 Skill Bundles（例如：default、default,company、default,marketing,blender）。
不修改目標專案的 .gitignore，改寫入 .git/info/exclude 保持 git status 乾淨。
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
CAPA_ROOT = SCRIPT_DIR.parent
LOCAL_ENV = CAPA_ROOT / ".local.env"

MARKER_START = "# >>> CapaRepo managed links >>>"
MARKER_END = "# <<< CapaRepo managed links <<<"
TOOL_SKILL_DIRS = [".agents/skills", ".claude/skills", ".gemini/skills"]


def load_local_env() -> dict[str, str]:
    data: dict[str, str] = {}
    if not LOCAL_ENV.is_file():
        return data
    for raw in LOCAL_ENV.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip().strip("'\"")
    return data


def resolve_dir(target: str) -> Path:
    p = Path(target).expanduser().resolve()
    if not p.is_dir():
        print(f"錯誤：找不到目錄 {target}", file=sys.stderr)
        sys.exit(1)
    return p


def normalize_bundles(raw_arg: str | None) -> list[str]:
    """解析逗號分隔的 bundles，確保 default 一定在第一位且去重。"""
    bundles = ["default"]
    if raw_arg:
        for part in raw_arg.split(","):
            name = part.strip()
            if name and name not in bundles:
                bundles.append(name)
    return bundles


def create_symlink(src: Path, dest: Path) -> None:
    if dest.is_symlink() or dest.is_file():
        dest.unlink()
    elif dest.is_dir():
        raise FileExistsError(f"已存在實體目錄：{dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(src, dest, target_is_directory=src.is_dir())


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


def link_skill_dir(src_parent: Path, project_dir: Path, linked: list[str]) -> None:
    if not src_parent.is_dir():
        return
    for skill_path in sorted(src_parent.iterdir()):
        if not skill_path.is_dir() or not (skill_path / "SKILL.md").is_file():
            continue
        skill_name = skill_path.name
        for tool_dir in TOOL_SKILL_DIRS:
            dest = project_dir / tool_dir / skill_name
            if dest.exists() and not dest.is_symlink():
                print(f"略過（已存在實體目錄/檔案）：{dest}")
                continue
            create_symlink(skill_path, dest)
            rel = f"{tool_dir}/{skill_name}"
            if rel not in linked:
                linked.append(rel)


def cmd_unlink(project_dir: Path, quiet: bool = False) -> None:
    manifest = project_dir / ".capa" / "linked-manifest.txt"
    if manifest.is_file():
        for raw in manifest.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("profile=") or line.startswith("bundles="):
                continue
            target = project_dir / line
            if target.is_symlink():
                target.unlink()

    capa_dir = project_dir / ".capa"
    if capa_dir.is_dir():
        shutil.rmtree(capa_dir)

    remove_exclude_block(project_dir)
    if not quiet:
        print(f"✓ 已從 {project_dir} 移除 CapaRepo 掛載與 .git/info/exclude 紀錄。")


def cmd_link(project_dir: Path, bundles_arg: str | None = None) -> None:
    bundles = normalize_bundles(bundles_arg)
    env = load_local_env()
    private_dir = Path(env["PRIVATE_REPO_DIR"]) if env.get("PRIVATE_REPO_DIR") else None

    cmd_unlink(project_dir, quiet=True)

    rules_dir = project_dir / ".capa" / "rules"
    rules_dir.mkdir(parents=True, exist_ok=True)
    exclude_entries = [".capa/"]

    # 1. 連結通用規則與本機私有路徑設定（.capa/ 已寫入 .git/info/exclude）
    create_symlink(CAPA_ROOT / "docs" / "rules" / "base.md", rules_dir / "base.md")
    create_symlink(CAPA_ROOT / "docs" / "coding-standards.md", rules_dir / "coding-standards.md")
    if LOCAL_ENV.is_file():
        create_symlink(LOCAL_ENV, project_dir / ".capa" / ".local.env")

    # 2. 若包含 company bundle，連結公司補充規則
    company_rule = (
        private_dir / "private-config" / "rules" / "company.md" if private_dir else None
    )
    if "company" in bundles and company_rule and company_rule.is_file():
        create_symlink(company_rule, rules_dir / "company.md")

    # 3. 依勾選的 bundles 對稱連結 Public + Private Skills
    linked_skills: list[str] = []
    for bundle in bundles:
        link_skill_dir(CAPA_ROOT / "skills" / bundle, project_dir, linked_skills)
        if private_dir:
            link_skill_dir(private_dir / "private-skills" / bundle, project_dir, linked_skills)

    bundles_str = ",".join(bundles)
    manifest = project_dir / ".capa" / "linked-manifest.txt"
    manifest.write_text(
        "\n".join([f"bundles={bundles_str}", *linked_skills]) + "\n", encoding="utf-8"
    )

    exclude_entries.extend(linked_skills)
    write_exclude_block(project_dir, exclude_entries)

    print(f"✓ 已掛載 CapaRepo 至：{project_dir}（bundles: {bundles_str}）")
    print(f"  - 規則連結位置：{rules_dir}")
    print(f"  - 已掛載 Skills 數：{len(linked_skills) // len(TOOL_SKILL_DIRS)} 個（同步至三家工具）")
    print("  - 已寫入 .git/info/exclude（未改動 .gitignore）")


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
        "  python3 scripts/setup_links.py status <專案路徑>\n\n"
        "範例：\n"
        "  python3 scripts/setup_links.py link /path/to/project\n"
        "  python3 scripts/setup_links.py link /path/to/project default,marketing\n"
        "  python3 scripts/setup_links.py link /path/to/company-project company"
    )


def main() -> None:
    if len(sys.argv) < 3:
        usage()
        sys.exit(1)
    action = sys.argv[1]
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
