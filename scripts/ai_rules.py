"""Opt-in local AI instruction pointers. Never copy project rules into global files."""
from __future__ import annotations

import argparse
import os
import re
import stat
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = {"codex": "Codex", "claude": "Claude Code", "gemini": "Gemini CLI / Antigravity"}
START = "<!-- CapaRepo:rules:start -->"
END = "<!-- CapaRepo:rules:end -->"
LOCK = threading.Lock()
FILENAMES = {"codex": "AGENTS.md", "claude": "CLAUDE.md", "gemini": "GEMINI.md"}
CONFIG_DIRS = {"codex": "CODEX_HOME", "claude": "CLAUDE_CONFIG_DIR"}


def profiles() -> dict[str, Path]:
    """Keep the CLI tool alias for the configured home, plus independent local profiles."""
    home = Path.home()
    result = {}
    for tool, filename in FILENAMES.items():
        default = home / f".{tool}"
        env = CONFIG_DIRS.get(tool)
        directory = Path(os.getenv(env) or default) if env else default
        result[tool] = directory / filename
        if directory != default:
            result[f"{tool}:{default.name}"] = default / filename

    # Only direct children with a profile separator, never helper apps like .codexbar.
    try:
        folders = sorted(home.iterdir())
    except OSError:
        return result
    for folder in folders:
        match = re.fullmatch(r"\.(codex|claude|gemini)[-_. ]+[^/\r\n]+", folder.name, re.I)
        if not match or folder.is_symlink() or not folder.is_dir():
            continue
        tool = match[1].lower()
        path = folder / FILENAMES[tool]
        if path != result[tool]:
            result[f"{tool}:{folder.name}"] = path
    return result


def target(key: str) -> Path:
    # Web requests only select IDs from the current allowlist, never arbitrary file paths.
    paths = profiles()
    if not isinstance(key, str) or key not in paths:
        raise ValueError("不支援的工具或設定目錄已變更，請重新整理。")
    return paths[key]


def pointer(root: str) -> str:
    if any(ch in root for ch in ("`", "\n", "\r", START, END)):
        raise ValueError("總庫路徑含無法安全引用的字元")
    return (
        f"{START}\n"
        f"## CapaRepo 通用規則\n"
        f"本機總庫位於 `{root}`。\n"
        "每個新對話開始專案工作前，讀取總庫的 `docs/rules/base.md` 與 `docs/coding-standards.md`。"
        "若本專案已有 `.capa/rules/`，優先讀取指向該總庫的掛載檔，並核對此專案適用的補充規則。未掛載也要讀取總庫通用規則。\n"
        "每次建立、安裝或更新 Skill，或寫入知識庫前，先重讀總庫現行分流、命名與同步規則，再決定落點。"
        "可用總庫的 `scripts/read_rules.py` 唯讀查核。無法讀取時說明缺口，不自行改用全域技能目錄或公開位置。\n"
        f"{END}\n"
    )


def split(data: bytes) -> tuple[bytes, bytes, bytes]:
    """Preserve the user's pre-existing bytes and anything added after our entry."""
    text = data.decode("utf-8")
    if START not in text and END not in text:
        return data, b"", b""
    if text.count(START) == text.count(END) == 1:
        before, _, rest = text.partition(START)
        body, _, after = rest.partition(END)
        parts = body.split("`", 2)
        if len(parts) == 3 and after.startswith("\n"):
            block = START + body + END + "\n"
            if block == pointer(parts[1]) and before.endswith("\n\n"):
                return before[:-2].encode(), block.encode(), after[1:].encode()
    raise ValueError("管理段落不完整或已被手動修改，請先核對原文。")


def inspect(key: str):
    path = target(key)
    return inspect_path(key.partition(":")[0], path)


def inspect_path(tool: str, path: Path):
    if not path.is_absolute():
        raise ValueError("工具設定目錄必須為絕對路徑")
    if path.parent.is_symlink() or (hasattr(path.parent, "is_junction") and path.parent.is_junction()):
        raise ValueError("設定目錄為連結，請手動核對。")
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink > 1)):
        raise ValueError("指令檔是連結或非一般檔案，請手動核對。")
    if tool == "codex":
        override = path.with_name("AGENTS.override.md")
        if override.is_file() and override.read_bytes().strip():
            raise ValueError("AGENTS.override.md 優先於 AGENTS.md，請先確認使用中的設定。")
    original = path.read_bytes() if path.exists() else None
    before, block, after = split(original or b"")
    expected = pointer(ROOT.as_posix()).encode()
    state = "off" if not block else "on" if block == expected else "moved"
    return path, original, before, after, expected, state


def status() -> list[dict]:
    rows = []
    paths = profiles()
    for tool, label in TOOLS.items():
        entries = [(key, path) for key, path in paths.items() if key.partition(":")[0] == tool]
        for key, path in sorted(entries, key=lambda item: item[1]):
            title = label if len(entries) == 1 else f"{label} · {path.parent.name}"
            row = dict(id=key, label=title, path=str(path))
            try:
                row["state"] = inspect_path(tool, path)[-1]
            except (ValueError, OSError) as exc:
                row.update(state="blocked", message=str(exc))
            rows.append(row)
    return rows


def update(tool: str, action: str) -> None:
    if action not in ("enable", "disable"):
        raise ValueError("只接受啟用或停用")
    with LOCK:
        path, old, before, after, expected, state = inspect(tool)
        if action == "enable":
            for name in ("docs/rules/base.md", "docs/coding-standards.md", "scripts/read_rules.py"):
                if not (ROOT / name).is_file():
                    raise ValueError(f"總庫缺少 {name}")
            updated = before + b"\n\n" + expected + after
        else:
            if state == "off":
                return
            updated = before + after
        if old == updated:
            return
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
        tmp = Path(stream.name)
        try:
            with stream:
                stream.write(updated)
            if inspect(tool)[:2] != (path, old):
                raise ValueError("指令檔已變更，請重新整理後再試。")
            if old is not None:
                tmp.chmod(stat.S_IMODE(path.stat().st_mode))
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status", "enable", "disable"])
    parser.add_argument("tool", nargs="?", choices=[*profiles(), "all"])
    args = parser.parse_args()
    if args.action != "status":
        if not args.tool:
            parser.error("請指定工具或 all")
        for name in profiles() if args.tool == "all" else [args.tool]:
            try:
                update(name, args.action)
            except (ValueError, OSError) as exc:
                parser.exit(1, f"{name} {exc}\n")
    for row in status():
        print(row["label"], row["state"], row["path"], row.get("message", ""), f'[{row["id"]}]')
