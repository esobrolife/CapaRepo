#!/usr/bin/env python3
"""
CapaRepo 自動化規範檢查腳本（供本機與 GitHub Actions CI 共用）。
驗證項目：
  1. Git 追蹤清單中不含禁推雜檔（node_modules、.local.env、.local-skills、.local-*.json*、.DS_Store、__pycache__）
  2. 公開文字檔不含本機絕對路徑（/Volumes/、/Users/、C:\\Users\\）
  3. skills/<skill>/ 平放結構符合命名與來源規範：
     - 必含 SKILL.md，且 YAML Frontmatter 含 name 與 description
     - 自製 Skill（eso- 前綴）：Frontmatter name 與資料夾名一致
     - 外部 Skill（非 eso- 前綴）：必含 SOURCE.md
     - 禁止目錄內出現巢狀重複的 SKILL.md
  4. bundles.json 結構合法，且所有參照的 Skill 皆存在於 skills/<skill>/
  5. scripts/*.py 語法編譯通過
"""

from __future__ import annotations

import json
import py_compile
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_PATH_PARTS = {"node_modules", "__pycache__", ".local-skills"}
FORBIDDEN_FILENAMES = {
    ".local.env",
    ".local-projects.json",
    ".local-projects.json.migrated",
    ".local-bundles.json",
    ".local-bundles.json.migrated",
    ".local-external-skills.json",
    ".local-external-skills.json.migrated",
    ".DS_Store",
}
LOCAL_PHOTO_CONFIGS = {
    "skills/config.toml",
    "skills/photo-grader/config.toml",
    "skills/photo-toolkit/config.toml",
}
LOCAL_PATH_PATTERNS = [
    re.compile(r"/Volumes/(?!<)[^\s\"'`]+"),
    re.compile(r"/Users/(?!<|username|your[-_]?user)[^\s\"'`]+", re.IGNORECASE),
    re.compile(r"[A-Za-z]:\\Users\\(?!<|username|your[-_]?user)[^\s\"'`]+", re.IGNORECASE),
]
TEXT_EXTENSIONS = {
    ".md", ".py", ".sh", ".bat", ".command", ".html", ".css", ".js", ".json", ".yml", ".yaml", ".txt", ".example", ".toml"
}


def get_tracked_files() -> list[Path]:
    proc = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [ROOT / name for name in proc.stdout.split("\0") if name]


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
        if rel.name in FORBIDDEN_FILENAMES or rel.as_posix() in LOCAL_PHOTO_CONFIGS:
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
        # TOML 與 JSON 字串可用雙反斜線表示 Windows 路徑。
        text = text.replace("\\\\", "\\")
        for pat in LOCAL_PATH_PATTERNS:
            m = pat.search(text)
            if m:
                line_no = text.count("\n", 0, m.start()) + 1
                errors.append(f"[本機絕對路徑外洩] {rel} 第 {line_no} 行")
                break


def check_skills(errors: list[str]) -> set[str]:
    skills_root = ROOT / "skills"
    found: set[str] = set()
    if not skills_root.is_dir():
        return found

    for skill_dir in sorted(skills_root.iterdir()):
        if not skill_dir.is_dir() or skill_dir.name.startswith("."):
            continue
        rel = skill_dir.relative_to(ROOT).as_posix()
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            errors.append(f"[缺少 SKILL.md] {rel}（skills/ 採平放結構，每個子目錄須為單一 Skill）")
            continue

        found.add(skill_dir.name)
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

        nested = [p for p in skill_dir.rglob("SKILL.md") if p != skill_md]
        for np in nested:
            errors.append(f"[巢狀重複 SKILL.md] {np.relative_to(ROOT).as_posix()}")

    return found


def check_bundles_json(public_skills: set[str], errors: list[str]) -> int:
    bundles_file = ROOT / "bundles.json"
    if not bundles_file.is_file():
        errors.append("[缺少 bundles.json] 根目錄必須提供公版預設 bundles.json")
        return 0
    try:
        data = json.loads(bundles_file.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"[bundles.json 解析失敗] {exc}")
        return 0

    bundles = data.get("bundles") if isinstance(data, dict) else None
    if not isinstance(bundles, dict):
        errors.append("[bundles.json 格式錯誤] 頂層必須包含 bundles 物件")
        return 0
    if "default" not in bundles:
        errors.append("[bundles.json 缺少 default] 必須定義 default bundle")

    for bid, cfg in bundles.items():
        if not isinstance(cfg, dict):
            errors.append(f"[bundles.json 格式錯誤] bundle '{bid}' 須為物件")
            continue
        skills = cfg.get("skills")
        if not isinstance(skills, list):
            errors.append(f"[bundles.json 格式錯誤] bundle '{bid}' 的 skills 須為陣列")
            continue
        for sid in skills:
            if sid not in public_skills:
                errors.append(f"[bundles.json 參照不存在] bundle '{bid}' 參照的 '{sid}' 不在 skills/ 中")
    return len(bundles)


def check_python_syntax(errors: list[str]) -> int:
    scripts_dir = ROOT / "scripts"
    count = 0
    if not scripts_dir.is_dir():
        return 0
    for py in sorted(scripts_dir.glob("*.py")):
        count += 1
        try:
            py_compile.compile(str(py), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"[Python 語法錯誤] {py.relative_to(ROOT).as_posix()}: {exc.msg}")
    return count


def main() -> None:
    errors: list[str] = []
    tracked = get_tracked_files()
    check_tracked_hygiene(tracked, errors)
    check_local_paths(tracked, errors)
    public_skills = check_skills(errors)
    bundle_count = check_bundles_json(public_skills, errors)
    py_count = check_python_syntax(errors)

    if errors:
        print(f"✗ 檢查失敗，共發現 {len(errors)} 項違規：\n", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        sys.exit(1)

    print(
        f"✓ CapaRepo 規範檢查全部通過！"
        f"（已檢查 {len(tracked)} 個追蹤檔、{len(public_skills)} 個 Skills、{bundle_count} 個預設 Bundles、{py_count} 支 Python 腳本）"
    )


if __name__ == "__main__":
    main()
