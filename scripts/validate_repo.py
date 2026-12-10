#!/usr/bin/env python3
"""
CapaRepo 自動化規範檢查腳本（供本機與 GitHub Actions CI 共用）。
驗證項目：
  1. Git 追蹤清單中不含禁推雜檔（node_modules、.local.env、.local-projects.json、.DS_Store、__pycache__）
  2. 公開文字檔不含本機絕對路徑（/Volumes/、/Users/、C:\\Users\\）
  3. skills/<bundle>/<skill>/ 符合命名與來源規範：
     - 必含 SKILL.md，且 YAML Frontmatter 含 name 與 description
     - 自製 Skill（eso- 前綴）：Frontmatter name 與資料夾名一致
     - 外部 Skill（非 eso- 前綴）：必含 SOURCE.md
     - 禁止目錄內出現巢狀重複的 SKILL.md
  4. scripts/*.py 語法編譯通過
"""

from __future__ import annotations

import py_compile
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_PATH_PARTS = {"node_modules", "__pycache__"}
FORBIDDEN_FILENAMES = {".local.env", ".local-projects.json", ".local-projects.json.migrated", ".DS_Store"}
LOCAL_PATH_PATTERNS = [
    re.compile(r"/Volumes/(?!<)[^\s\"'`]+"),
    re.compile(r"/Users/(?!<|username|your[-_]?user)[^\s\"'`]+", re.IGNORECASE),
    re.compile(r"[A-Za-z]:\\Users\\(?!<|username|your[-_]?user)[^\s\"'`]+", re.IGNORECASE),
]
TEXT_EXTENSIONS = {
    ".md", ".py", ".sh", ".bat", ".command", ".html", ".css", ".js", ".json", ".yml", ".yaml", ".txt", ".example"
}


def get_tracked_files() -> list[Path]:
    proc = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [ROOT / line.strip() for line in proc.stdout.splitlines() if line.strip()]


def parse_frontmatter(md_text: str) -> dict[str, str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", md_text, re.DOTALL)
    if not m:
        return {}
    data: dict[str, str] = {}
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
        if v in ("|", ">", ">-", "|-"):
            buf = []
            i += 1
            while i < len(lines) and (lines[i].startswith(" ") or lines[i].startswith("\t") or not lines[i].strip()):
                if lines[i].strip():
                    buf.append(lines[i].strip())
                i += 1
            data[k] = " ".join(buf)
            continue
        data[k] = v.strip("'\"")
        i += 1
    return data


def check_tracked_hygiene(tracked: list[Path], errors: list[str]) -> None:
    for p in tracked:
        rel = p.relative_to(ROOT)
        parts = set(rel.parts)
        if parts & FORBIDDEN_PATH_PARTS:
            errors.append(f"[禁推目錄] {rel.as_posix()}")
        if rel.name in FORBIDDEN_FILENAMES:
            errors.append(f"[禁推檔案] {rel.as_posix()}")


def check_local_paths(tracked: list[Path], errors: list[str]) -> None:
    self_path = Path(__file__).resolve()
    for p in tracked:
        if p.resolve() == self_path or not p.is_file():
            continue
        if p.suffix.lower() not in TEXT_EXTENSIONS:
            continue
        if p.name == "chart.umd.min.js":
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = p.relative_to(ROOT).as_posix()
        for pat in LOCAL_PATH_PATTERNS:
            m = pat.search(text)
            if m:
                errors.append(f"[本機絕對路徑外洩] {rel} 包含 '{m.group(0)}'")
                break


def check_skills(errors: list[str]) -> int:
    skills_root = ROOT / "skills"
    if not skills_root.is_dir():
        return 0

    count = 0
    for bundle_dir in sorted(skills_root.iterdir()):
        if not bundle_dir.is_dir() or bundle_dir.name.startswith("."):
            continue
        for skill_dir in sorted(bundle_dir.iterdir()):
            if not skill_dir.is_dir() or skill_dir.name.startswith("."):
                continue
            count += 1
            rel = skill_dir.relative_to(ROOT).as_posix()
            skill_md = skill_dir / "SKILL.md"
            if not skill_md.is_file():
                errors.append(f"[缺少 SKILL.md] {rel}")
                continue

            fm = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
            name = fm.get("name", "").strip()
            desc = fm.get("description", "").strip()
            if not name:
                errors.append(f"[SKILL.md 缺少 name] {rel}/SKILL.md")
            if not desc:
                errors.append(f"[SKILL.md 缺少 description] {rel}/SKILL.md")

            if skill_dir.name.startswith("eso-"):
                if name and name != skill_dir.name:
                    errors.append(f"[自製 Skill 命名不一致] {rel} 目錄為 '{skill_dir.name}' 但 frontmatter name 為 '{name}'")
            else:
                if not (skill_dir / "SOURCE.md").is_file():
                    errors.append(f"[外部 Skill 缺少 SOURCE.md] {rel}")

            # 檢查巢狀重複 SKILL.md
            nested = [p for p in skill_dir.rglob("SKILL.md") if p != skill_md]
            for np in nested:
                errors.append(f"[巢狀重複 SKILL.md] {np.relative_to(ROOT).as_posix()}")

    return count


def check_python_syntax(errors: list[str]) -> int:
    scripts_dir = ROOT / "scripts"
    checked = 0
    if not scripts_dir.is_dir():
        return 0
    for py_file in sorted(scripts_dir.glob("*.py")):
        checked += 1
        try:
            py_compile.compile(str(py_file), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"[Python 語法錯誤] {py_file.relative_to(ROOT).as_posix()}: {exc}")
    return checked


def main() -> None:
    errors: list[str] = []
    tracked = get_tracked_files()

    check_tracked_hygiene(tracked, errors)
    check_local_paths(tracked, errors)
    skill_count = check_skills(errors)
    py_count = check_python_syntax(errors)

    if errors:
        print(f"✗ CapaRepo 規範檢查未通過（共 {len(errors)} 項錯誤）：", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        sys.exit(1)

    print(
        f"✓ CapaRepo 規範檢查全部通過！（已檢查 {len(tracked)} 個追蹤檔、{skill_count} 個 Skills、{py_count} 支 Python 腳本）"
    )


if __name__ == "__main__":
    main()
