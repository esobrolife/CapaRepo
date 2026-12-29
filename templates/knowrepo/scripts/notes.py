#!/usr/bin/env python3
"""便簽板命令列，給 Agent 使用。規則見 00-inbox/board/README.md。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from notes_store import COLORS, STATUSES, InvalidInput, NoteNotFound, NotesError, NotesStore

STATUS_LABELS = {"open": "待處理", "doing": "進行中", "done": "完成", "archived": "封存"}
ACTOR_LABELS = {"me": "使用者", "ai": "Agent"}
UPDATE_FIELDS = ("title", "body", "color", "project", "status", "last")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse exits with 2, which this tool reserves for a damaged or locked store.
        self.print_usage(sys.stderr)
        self.exit(1, f"輸入錯誤：{message}\n")


def build_parser() -> Parser:
    parser = Parser(prog="notes.py", description="便簽板命令列")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add", help="新增便簽，第一行輸出 ID")
    add.add_argument("--title", default="", help="標題，最多 60 字")
    add.add_argument("--body", default="", help="便簽上的短內容，最多 2000 字")
    add.add_argument("--project")
    add.add_argument("--color", choices=COLORS)
    add.add_argument("--detail-file", metavar="檔案或 -", help="給 Agent 看的完整內容")

    listing = commands.add_parser("list", help="列出便簽，預設不含完成與封存")
    listing.add_argument("--status", choices=STATUSES)
    listing.add_argument("--project")
    listing.add_argument("--all", action="store_true", help="包含完成與封存")
    listing.add_argument("--json", action="store_true", help="輸出 JSON 陣列")

    show = commands.add_parser("show", help="顯示便簽與完整的詳細內容")
    show.add_argument("id")

    update = commands.add_parser("update", help="更新便簽")
    update.add_argument("id")
    update.add_argument("--title")
    update.add_argument("--body")
    update.add_argument("--color", choices=COLORS)
    update.add_argument("--project")
    update.add_argument("--status", choices=STATUSES)
    update.add_argument("--last", help="最近進度，最多 120 字")
    detail = update.add_mutually_exclusive_group()
    detail.add_argument("--detail-file", metavar="檔案或 -", help="整段取代詳細內容")
    detail.add_argument("--append-file", metavar="檔案或 -", help="接在詳細內容後面")
    return parser


def read_text(source: str | None) -> str | None:
    if source is None:
        return None
    try:
        raw = sys.stdin.buffer.read() if source == "-" else Path(source).read_bytes()
        text = raw.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise InvalidInput(f"無法讀取詳細內容：{exc}") from exc
    if not text.strip():
        # A failed pipe also arrives as empty input and must not wipe the stored detail.
        raise InvalidInput("詳細內容是空的，沒有寫入")
    return text


def stale_warning(note: dict) -> str:
    if note["rev"] <= note["detailRev"]:
        return ""
    revs = f"便簽第 {note['rev']} 版，詳細內容停在第 {note['detailRev']} 版"
    if note["updatedBy"] == "me":
        return f"⚠ 使用者改過便簽，詳細內容可能過期（{revs}）。以便簽上的內容為準。"
    # updatedBy only keeps the last writer, so an earlier user edit may be hidden here.
    return f"⚠ 便簽在詳細內容之後改過，詳細內容可能過期（{revs}）。以便簽上的內容為準。"


def command_add(store: NotesStore, args) -> None:
    data = {"title": args.title, "body": args.body}
    if args.project is not None:
        data["project"] = args.project
    if args.color is not None:
        data["color"] = args.color
    _, note, _ = store.create(data, "ai", detail=read_text(args.detail_file))
    print(note["id"])
    print(f"詳細內容：{store.detail_path(note['id']).resolve()}")


def command_list(store: NotesStore, args) -> None:
    notes = store.read()["notes"]
    if args.status:
        notes = [n for n in notes if n["status"] == args.status]
    elif not args.all:
        notes = [n for n in notes if n["status"] in ("open", "doing")]
    if args.project is not None:
        notes = [n for n in notes if n["project"] == args.project]
    if args.json:
        print(json.dumps(notes, ensure_ascii=False, indent=2))
        return
    if not notes:
        print("沒有符合的便簽")
        return
    for note in notes:
        title = note["title"] or note["body"].strip().splitlines()[0][:60]
        project = f"（{note['project']}）" if note["project"] else ""
        last = f"　進度：{note['last']}" if note["last"] else ""
        print(f"{note['id']}　[{STATUS_LABELS[note['status']]}]　{title}{project}{last}")


def command_show(store: NotesStore, args) -> None:
    note = store.get(args.id)
    path = store.detail_path(args.id).resolve()
    print(f"ID：{note['id']}")
    print(f"標題：{note['title'] or '（無）'}")
    print(f"狀態：{STATUS_LABELS[note['status']]}（{note['status']}）")
    print(f"專案：{note['project'] or '（無）'}")
    print(f"顏色：{note['color']}")
    print(f"最近進度：{note['last'] or '（無）'}")
    print(f"建立：{note['created']}　{ACTOR_LABELS[note['author']]}")
    print(f"更新：{note['updated']}　{ACTOR_LABELS[note['updatedBy']]}")
    print(f"版本：{note['rev']}（詳細內容對應 {note['detailRev']}）")
    print(f"詳細檔：{path}")
    warning = stale_warning(note)
    if warning:
        print(f"\n{warning}")
    print(f"\n===== 便簽內容 =====\n{note['body'] or '（無）'}")
    print("\n===== 詳細檔全文 =====")
    try:
        print(store.detail(args.id))
    except NoteNotFound:
        print("（詳細檔不存在，以上方便簽內容為準）")


def command_update(store: NotesStore, args) -> None:
    data = {name: getattr(args, name) for name in UPDATE_FIELDS if getattr(args, name) is not None}
    detail, append = read_text(args.detail_file), read_text(args.append_file)
    _, note = store.update(args.id, data, "ai", detail=detail, append=append)
    print(f"已更新 {note['id']}（第 {note['rev']} 版，{STATUS_LABELS[note['status']]}）")
    warning = stale_warning(note)
    if warning:
        print(warning)


COMMANDS = {"add": command_add, "list": command_list, "show": command_show, "update": command_update}


def main(argv: list | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # The Windows console default encoding cannot print Chinese.
        stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        COMMANDS[args.command](NotesStore(), args)
    except (InvalidInput, NoteNotFound) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1
    except NotesError as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
