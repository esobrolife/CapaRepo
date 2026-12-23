"""Small local stage journal. Run at the project root, never in the skill directory."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

STATES = ("running", "ok", "failed", "blocked", "reused", "skipped")
CAUSES = ("scope", "decision", "dependency", "environment", "design", "code", "test", "tool", "unknown")
RUN = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{8}")


def location(root):
    """Only use workspace storage when Git explicitly ignores the local state."""
    path = root / ".capa" / "product-studio"
    key = hashlib.sha256(os.fsencode(root)).hexdigest()[:20]
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    external = state / "product-studio" / key
    if not external.is_absolute() or external.resolve().is_relative_to(root):
        raise ValueError("外部紀錄目錄須位於專案外")
    if not external.exists() and path.resolve() == path:
        try:
            result = subprocess.run(["git", "check-ignore", "-q", ".capa/product-studio/"],
                                    cwd=root, capture_output=True)
            if result.returncode == 0:
                return path
        except FileNotFoundError:
            pass
    if external.resolve() != external:
        raise ValueError("外部紀錄目錄不可使用連結")
    return external


def short_note(value):
    text = re.sub(r"(?<=\d)/(?=\d)", " ", value or "")
    if not value or len(value) > 48 or not value.isprintable() or re.search(
            r"[:/\\=@`]|[A-Za-z0-9_-]{24}|password|token|secret|bearer|密碼|金鑰", text, re.I):
        raise ValueError("只接受 1 至 48 字去識別短句，省略路徑、指令、金鑰與原文")
    return value


def save(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data["plan"], ensure_ascii=False) + "\n")
            for row in data["attempts"]:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read(path):
    if path.is_symlink() or not path.is_file() or not RUN.fullmatch(path.stem):
        raise ValueError("只讀取受管的本機紀錄")
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) < 2:
        raise ValueError("階段紀錄不完整")
    plan, *attempts = map(json.loads, lines)
    return {"plan": plan, "attempts": attempts}


def mark(data, stage, status, now, note=None, cause=None):
    if stage not in data["plan"]["stages"]:
        raise ValueError("階段不在本次計畫內")
    rows = data["attempts"]
    active = next((r for r in reversed(rows) if r["stage"] == stage and r["status"] == "running"), None)
    if status == "running":
        if active or note or cause:
            raise ValueError("已有進行中紀錄或啟動時夾帶結果")
        rows.append(dict(stage=stage, start=now, status=status))
        return
    if (status in ("failed", "blocked")) != bool(cause):
        raise ValueError("失敗或受阻需用 --cause 標明原因，其他狀態不填")
    if not active and status in ("ok", "failed"):
        raise ValueError("先記錄 running 才能結束實作")
    if not active:
        active = dict(stage=stage, start=now)
        rows.append(active)
    active.update(end=now, status=status, note=short_note(note))
    if cause:
        active["cause"] = cause


def show(path):
    data = read(path)
    print(path.stem, data["plan"]["mode"], "→".join(data["plan"]["stages"]))
    last = {}
    for row in data["attempts"]:
        elapsed = ""
        if "end" in row:
            duration = datetime.fromisoformat(row["end"]) - datetime.fromisoformat(row["start"])
            elapsed = f"{int(duration.total_seconds())}s"
        print(row["start"], row["stage"], row["status"], elapsed, row.get("cause", ""), row.get("note", ""))
        last[row["stage"]] = row["status"]
    pending = [s for s in data["plan"]["stages"] if last.get(s) not in ("ok", "reused", "skipped")]
    if pending:
        print("未結束", *pending)
    return bool(pending)


def report(paths):
    totals = defaultdict(Counter)
    reasons = defaultdict(Counter)
    for path in paths:
        by_stage = defaultdict(list)
        for row in read(path)["attempts"]:
            by_stage[row["stage"]].append(row)
        for stage, rows in by_stage.items():
            states = {r["status"] for r in rows}
            counts = totals[stage]
            counts.update(states)
            counts["runs"] += 1
            counts["retry"] += len([r for r in rows if r["status"] not in ("reused", "skipped")]) > 1
            reasons[stage].update({r["cause"] for r in rows if r.get("cause")})
    print("階段 有紀錄 曾失敗 曾受阻 重試 未結束 沿用 略過 原因（按任務計）")
    for stage, c in totals.items():
        print(stage, *(c[k] for k in ("runs", "failed", "blocked", "retry", "running", "reused", "skipped")),
              *(f"{k}={n}" for k, n in reasons[stage].most_common()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    sub = parser.add_subparsers(dest="action", required=True)
    begin = sub.add_parser("begin")
    begin.add_argument("mode")
    begin.add_argument("stages", nargs="+")
    update = sub.add_parser("mark")
    update.add_argument("run")
    update.add_argument("stage")
    update.add_argument("status", choices=STATES)
    update.add_argument("note", nargs="?")
    update.add_argument("--cause", choices=CAUSES)
    update.add_argument("--next", help="start the next stage now")
    sub.add_parser("show").add_argument("run", nargs="?")
    sub.add_parser("check").add_argument("run")
    sub.add_parser("report")
    sub.add_parser("path")
    args = parser.parse_args()
    root = args.project.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("需要專案目錄")
    folder = location(root)
    now = datetime.now(timezone.utc)
    stamp = now.isoformat(timespec="seconds")
    if args.action == "path":
        print(folder)
    elif args.action == "begin":
        if not all(re.fullmatch("[a-z][a-z-]{0,19}", v) for v in [args.mode, *args.stages]):
            raise ValueError("模式與階段只填短名稱")
        if len(set(args.stages)) != len(args.stages):
            raise ValueError("階段重複")
        rid = now.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(4)
        data = dict(plan=dict(mode=args.mode, stages=args.stages), attempts=[])
        mark(data, args.stages[0], "running", stamp)
        save(folder / (rid + ".jsonl"), data)
        print(rid)
    elif args.action == "report" or not args.run:
        files = [p for p in folder.glob("*.jsonl") if RUN.fullmatch(p.stem)]
        if args.action == "report":
            report(files)
        elif files:
            show(max(files, key=lambda p: p.stat().st_mtime_ns))
        else:
            print("尚無紀錄")
    else:
        if not RUN.fullmatch(args.run):
            raise ValueError("無效的執行識別碼")
        path = folder / (args.run + ".jsonl")
        if args.action == "mark":
            data = read(path)
            mark(data, args.stage, args.status, stamp, args.note, args.cause)
            if args.next:
                mark(data, args.next, "running", stamp)
            save(path, data)
        else:
            incomplete = show(path)
            if incomplete and args.action == "check":
                return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise SystemExit(f"無法讀寫階段紀錄，{exc}")
