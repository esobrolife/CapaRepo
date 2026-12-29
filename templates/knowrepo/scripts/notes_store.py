#!/usr/bin/env python3
"""
便簽板的唯一寫入者。資料格式與規則見 00-inbox/board/README.md。
網頁 API（serve.py）與命令列（notes.py）都透過這裡讀寫，避免兩邊互相覆蓋。
"""

from __future__ import annotations

import errno
import json
import math
import os
import re
import time
import unicodedata
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

DEFAULT_BOARD_DIR = Path(__file__).resolve().parent.parent / "00-inbox" / "board"

SCHEMA = 1
ACTORS = ("me", "ai")
STATUSES = ("open", "doing", "done", "archived")
COLORS = ("yellow", "pink", "blue", "green", "purple", "gray")
TEXT_LIMITS = {"title": 60, "body": 2000, "project": 120, "last": 120, "clientKey": 200}
CONTENT_FIELDS = ("title", "body", "color", "status", "project", "last")
CREATE_FIELDS = ("title", "body", "color", "project", "layout", "clientKey")
LAYOUT_FIELDS = ("x", "y", "w", "h", "z")
SIZE_RANGE = {"w": (160, 900), "h": (120, 1200)}
DEFAULT_SIZE = {"me": (240, 200), "ai": (280, 220)}
AI_MAX_HEIGHT = 480
MAX_COORDINATE = 2**53 - 1  # largest integer the web page can hold exactly
PLACE_GAP = 24
PLACE_WIDTH = 1280
LOCK_TIMEOUT = 5.0

ID_PATTERN = re.compile(r"N([0-9]{3,})")
DETAIL_FILE = re.compile(r"N([0-9]{3,})\.md")
FRONTMATTER = re.compile(r"\A\ufeff?---[ \t]*\r?\n.*?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
BLOCK_START = re.compile(r"^<!-- board:start -->[ \t]*(?=\r?\n|\Z)", re.MULTILINE)
BLOCK_END = re.compile(r"^<!-- board:end -->[ \t]*(?=\r?\n|\Z)", re.MULTILINE)
DETAIL_HEADING = re.compile(r"^## 詳細內容[ \t]*(?=\r?\n|\Z)", re.MULTILINE)
MARKER_IN_TEXT = re.compile(r"<!--(?=\s*board:)", re.IGNORECASE)
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
SURROGATES = re.compile(r"[\ud800-\udfff]")


class NotesError(Exception):
    """Base class, so callers can tell expected failures from bugs."""


class InvalidInput(NotesError):
    pass


class NoteNotFound(NotesError):
    pass


class RevConflict(NotesError):
    def __init__(self, note: dict):
        super().__init__("conflict")
        self.note = note


class StoreUnavailable(NotesError):
    """Data file is damaged, unreadable, or locked for too long. Nothing was overwritten."""


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# --- input validation -------------------------------------------------------


def _clean_text(name: str, value) -> str:
    if not isinstance(value, str):
        raise InvalidInput(f"{name} 必須是文字")
    if SURROGATES.search(value):
        raise InvalidInput(f"{name} 含有無法儲存的字元")
    if name == "body":
        text = CONTROL_CHARS.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))
    else:
        # Single-line fields end up in frontmatter, where a line break would add keys.
        text = CONTROL_CHARS.sub("", " ".join(value.splitlines())).strip()
    limit = TEXT_LIMITS[name]
    if len(text) > limit:
        raise InvalidInput(f"{name} 最多 {limit} 字，目前 {len(text)} 字")
    return text


def _clean_fields(data: dict, allowed: tuple) -> dict:
    if not isinstance(data, dict):
        raise InvalidInput("內容必須是 JSON 物件")
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise InvalidInput(f"不支援的欄位：{', '.join(unknown)}")
    cleaned = {}
    for name, value in data.items():
        if name == "color":
            if value not in COLORS:
                raise InvalidInput(f"color 只能是 {'、'.join(COLORS)}")
            cleaned[name] = value
        elif name == "status":
            if value not in STATUSES:
                raise InvalidInput(f"status 只能是 {'、'.join(STATUSES)}")
            cleaned[name] = value
        elif name == "layout":
            cleaned[name] = _clean_layout(value)
        else:
            cleaned[name] = _clean_text(name, value)
    return cleaned


def _clean_layout(value) -> dict:
    if not isinstance(value, dict):
        raise InvalidInput("layout 必須是 JSON 物件")
    cleaned = {}
    for name, number in value.items():
        if name not in LAYOUT_FIELDS:
            raise InvalidInput(f"layout 不支援的欄位：{name}")
        if isinstance(number, float) and math.isfinite(number):
            number = round(number)
        if not _is_int(number):
            raise InvalidInput(f"layout.{name} 必須是數字")
        if name in SIZE_RANGE:
            low, high = SIZE_RANGE[name]
            number = max(low, min(high, number))
        elif abs(number) > MAX_COORDINATE:
            raise InvalidInput(f"layout.{name} 超出範圍")
        cleaned[name] = number
    return cleaned


def _require_text(note: dict) -> None:
    if not note["title"].strip() and not note["body"].strip():
        raise InvalidInput("標題與內容至少要有一個有字")


# --- detail markdown --------------------------------------------------------


def _render_block(note: dict) -> str:
    parts = []
    if note["title"]:
        parts.append(f"# {note['title']}")
    if note["project"]:
        parts.append(f"專案：{note['project']}")
    if note["body"]:
        parts.append(note["body"])
    # A marker typed by the user must not close the synced block early.
    text = MARKER_IN_TEXT.sub("&lt;!--", "\n\n".join(parts))
    return f"<!-- board:start -->\n{text}\n<!-- board:end -->"


def _render_markdown(note: dict) -> str:
    # Only values that never change. Everything else belongs in the synced block.
    lines = [
        "---",
        f"id: {note['id']}",
        f"author: {note['author']}",
        f"created: {note['created']}",
        "---",
    ]
    return "\n".join(lines) + "\n\n" + _render_block(note) + "\n"


def _find_block(markdown: str):
    """Return (body offset, block start, block end). Start and end are None without a full pair."""
    front = FRONTMATTER.match(markdown)
    offset = front.end() if front else 0
    start = BLOCK_START.search(markdown, offset)
    end = BLOCK_END.search(markdown, start.end()) if start else None
    if not end:
        return offset, None, None
    return offset, start.start(), end.end()


def _sync_block(markdown: str, note: dict) -> str:
    offset, start, end = _find_block(markdown)
    block = _render_block(note)
    if start is None:
        head = markdown[:offset]
        if head and not head.endswith("\n"):
            head += "\n"
        return f"{head}\n{block}\n\n{markdown[offset:]}"
    return markdown[:start] + block + markdown[end:]


def _has_detail(markdown: str) -> bool:
    _, _, end = _find_block(markdown)
    return bool(DETAIL_HEADING.search(markdown, end or 0))


def _write_detail(markdown: str, text: str, append: bool) -> str:
    """Expects a synced block, so user text inside it is never taken for the heading."""
    _, _, end = _find_block(markdown)
    text = text.strip("\r\n") + "\n"
    heading = DETAIL_HEADING.search(markdown, end)
    if heading and append:
        gap = "\n" if markdown.endswith("\n") else "\n\n"
        return markdown + gap + text
    if not DETAIL_HEADING.match(text):
        text = "## 詳細內容\n\n" + text
    before = markdown[: heading.start()] if heading else markdown
    if not before.endswith("\n"):
        before += "\n"
    if not before.endswith(("\n\n", "\n\r\n")):
        before += "\n"
    return before + text


# --- placement --------------------------------------------------------------


def _wrapped_lines(text: str, width: int, font: int) -> int:
    total = 0
    for line in text.split("\n") if text else []:
        cells = sum(2 if unicodedata.east_asian_width(c) in "WFA" else 1 for c in line)
        total += max(1, math.ceil(cells * font / 2 / (width - 28)))
    return total


def _height_for(note: dict, width: int) -> int:
    """Nobody drags the size of a note written from the command line, so fit it to the text."""
    text = 88 + 22 * (_wrapped_lines(note["title"], width, 16) + _wrapped_lines(note["body"], width, 14) + 1)
    return max(DEFAULT_SIZE["ai"][1], min(AI_MAX_HEIGHT, text))


def _find_free_spot(notes: list, w: int, h: int) -> tuple:
    boxes = [n["layout"] for n in notes if n["status"] != "archived"]
    rows = sorted({0} | {b["y"] + b["h"] + PLACE_GAP for b in boxes if b["y"] + b["h"] + PLACE_GAP > 0})
    for y in rows:
        in_row = [b for b in boxes if b["y"] < y + h + PLACE_GAP and y < b["y"] + b["h"] + PLACE_GAP]
        x = 0
        for box in sorted(in_row, key=lambda b: b["x"]):
            if x + w + PLACE_GAP <= box["x"]:
                break
            x = max(x, box["x"] + box["w"] + PLACE_GAP)
        # A free row at x = 0 always exists below the last note, so this returns.
        if x == 0 or x + w <= PLACE_WIDTH:
            return x, y
    raise AssertionError("no free row")


# --- files ------------------------------------------------------------------


def _atomic_write(path: Path, text: str) -> None:
    temp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temp, "xb") as stream:
            stream.write(text.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(20):
            try:
                os.replace(temp, path)
                return
            except PermissionError:
                # Windows refuses to replace a file while another process is reading it.
                if os.name != "nt" or attempt == 19:
                    raise
                time.sleep(0.05)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def _try_lock(stream) -> bool:
    try:
        if os.name == "nt":
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as exc:
        if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, errno.EDEADLK):
            return False
        raise


def _unlock(stream) -> None:
    if os.name == "nt":
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _check_note(note) -> None:
    texts = ("id", "title", "body", "author", "status", "color", "project", "last")
    texts += ("created", "updated", "updatedBy", "clientKey")
    if not isinstance(note, dict):
        raise ValueError("便簽不是物件")
    for name in texts:
        if not isinstance(note.get(name), str):
            raise ValueError(f"{note.get('id')} 的 {name} 有誤")
    if not ID_PATTERN.fullmatch(note["id"]):
        raise ValueError(f"ID 格式有誤：{note['id']}")
    if note["status"] not in STATUSES or note["color"] not in COLORS:
        raise ValueError(f"{note['id']} 的 status 或 color 有誤")
    if note["author"] not in ACTORS or note["updatedBy"] not in ACTORS:
        raise ValueError(f"{note['id']} 的 author 或 updatedBy 有誤")
    if not _is_int(note.get("rev")) or not _is_int(note.get("detailRev")):
        raise ValueError(f"{note['id']} 的 rev 或 detailRev 有誤")
    layout = note.get("layout")
    if not isinstance(layout, dict) or not all(_is_int(layout.get(k)) for k in LAYOUT_FIELDS):
        raise ValueError(f"{note['id']} 的 layout 有誤")


def _check_state(state) -> None:
    if not isinstance(state, dict):
        raise ValueError("最外層不是物件")
    if state.get("schema") != SCHEMA:
        raise ValueError(f"不支援的 schema：{state.get('schema')}")
    if not _is_int(state.get("version")) or not _is_int(state.get("nextId")):
        raise ValueError("version 或 nextId 有誤")
    if not isinstance(state.get("notes"), list):
        raise ValueError("notes 不是陣列")
    for note in state["notes"]:
        _check_note(note)
    if len({n["id"] for n in state["notes"]}) != len(state["notes"]):
        raise ValueError("有重複的 ID")


def _find(state: dict, note_id) -> dict:
    for note in state["notes"]:
        if note["id"] == note_id:
            return note
    raise NoteNotFound(f"找不到便簽：{note_id}")


class NotesStore:
    def __init__(self, board_dir=DEFAULT_BOARD_DIR, lock_timeout: float = LOCK_TIMEOUT):
        self.board_dir = Path(board_dir)
        self.notes_path = self.board_dir / "notes.json"
        self.details_dir = self.board_dir / "details"
        self.lock_path = self.board_dir / ".notes.lock.tmp"
        self.lock_timeout = lock_timeout

    # Reads take no lock: notes.json is only ever replaced as a whole.

    def read(self) -> dict:
        try:
            raw = self.notes_path.read_bytes()
        except FileNotFoundError:
            return {"schema": SCHEMA, "version": 0, "nextId": 1, "notes": []}
        except OSError as exc:
            raise StoreUnavailable(f"無法讀取 {self.notes_path}：{exc}") from exc
        try:
            state = json.loads(raw.decode("utf-8"))
            _check_state(state)
        except (ValueError, RecursionError) as exc:
            raise StoreUnavailable(f"便簽主檔損壞，已停止寫入，未覆蓋 {self.notes_path}：{exc}") from exc
        return state

    def get(self, note_id: str) -> dict:
        return _find(self.read(), note_id)

    def detail_path(self, note_id: str) -> Path:
        if not isinstance(note_id, str) or not ID_PATTERN.fullmatch(note_id):
            raise NoteNotFound(f"找不到便簽：{note_id}")
        return self.details_dir / f"{note_id}.md"

    def detail(self, note_id: str) -> str:
        self.get(note_id)
        markdown = self._read_markdown(note_id)
        if markdown is None:
            raise NoteNotFound(f"找不到詳細檔：{note_id}.md")
        return markdown

    def create(self, data: dict, actor: str, detail: str | None = None) -> tuple:
        """Return (version, note, created). A repeated clientKey returns the existing note."""
        fields = _clean_fields(data, CREATE_FIELDS)
        layout = fields.pop("layout", {})
        client_key = fields.get("clientKey", "")
        with self._locked():
            state = self.read()
            if client_key:
                for note in state["notes"]:
                    if note["clientKey"] == client_key:
                        return state["version"], note, False

            now = _now()
            note = {
                "id": "",
                "title": "",
                "body": "",
                "author": actor,
                "status": "open",
                "color": "yellow",
                "project": "",
                "last": "",
                "created": now,
                "updated": now,
                "updatedBy": actor,
                "rev": 1,
                "detailRev": 1,
                "clientKey": "",
                **fields,
            }
            _require_text(note)

            width, height = DEFAULT_SIZE[actor]
            width = layout.get("w", width)
            if actor == "ai":
                height = _height_for(note, width)
            height = layout.get("h", height)
            x, y = layout.get("x"), layout.get("y")
            if x is None or y is None:
                free_x, free_y = _find_free_spot(state["notes"], width, height)
                x = free_x if x is None else x
                y = free_y if y is None else y
            top = max((n["layout"]["z"] for n in state["notes"]), default=0) + 1
            note["layout"] = {"x": x, "y": y, "w": width, "h": height, "z": layout.get("z", top)}

            number = self._next_number(state)
            note["id"] = f"N{number:03d}"
            state["nextId"] = number + 1
            state["notes"].append(note)
            markdown = _render_markdown(note)
            if detail is not None:
                markdown = _write_detail(markdown, detail, append=False)
            self._commit(state, note["id"], markdown)
            return state["version"], note, True

    def update(
        self,
        note_id: str,
        data: dict,
        actor: str,
        rev: int | None = None,
        detail: str | None = None,
        append: str | None = None,
    ) -> tuple:
        """Return (version, note). A rev that does not match raises RevConflict before any write."""
        fields = _clean_fields(data, CONTENT_FIELDS + ("layout",))
        layout = fields.pop("layout", None)
        if layout == {}:
            raise InvalidInput("layout 沒有可更新的欄位")
        writes_detail = detail is not None or append is not None
        if not fields and layout is None and not writes_detail:
            raise InvalidInput("沒有要更新的欄位")

        with self._locked():
            state = self.read()
            note = _find(state, note_id)
            if rev is not None and rev != note["rev"]:
                raise RevConflict(note)

            changed = any(note[name] != value for name, value in fields.items())
            moved = layout is not None and any(note["layout"][k] != v for k, v in layout.items())
            if not changed and not moved and not writes_detail:
                return state["version"], note

            markdown = None
            detail_current = note["detailRev"] >= note["rev"]
            text_changed = any(note[k] != fields.get(k, note[k]) for k in ("title", "body"))
            if moved:
                note["layout"].update(layout)
            if changed:
                note.update(fields)
                _require_text(note)
                note["rev"] += 1
            if changed or writes_detail:
                note["updated"] = _now()
                note["updatedBy"] = actor
                current = self._read_markdown(note_id)
                markdown = _render_markdown(note) if current is None else _sync_block(current, note)
            if writes_detail:
                replace = detail is not None
                markdown = _write_detail(markdown, detail if replace else append, append=not replace)
            if markdown is not None:
                # A status change or a progress entry says nothing about whether the detail
                # still matches the note text, so neither may set nor clear the stale state.
                in_step = detail_current and (not text_changed or append is not None)
                if detail is not None or in_step or not _has_detail(markdown):
                    note["detailRev"] = note["rev"]
            self._commit(state, note_id, markdown)
            return state["version"], note

    def set_layouts(self, items) -> int:
        """Apply every layout or none of them, and return the version."""
        if not isinstance(items, list):
            raise InvalidInput("items 必須是陣列")
        cleaned = []
        for item in items:
            if not isinstance(item, dict) or set(item) != {"id", "layout"}:
                raise InvalidInput("items 每一筆都要有 id 與 layout")
            layout = _clean_layout(item["layout"])
            if not layout:
                raise InvalidInput("layout 沒有可更新的欄位")
            cleaned.append((item["id"], layout))
        with self._locked():
            state = self.read()
            moved = False
            for note_id, layout in cleaned:
                current = _find(state, note_id)["layout"]
                moved = moved or any(current[k] != v for k, v in layout.items())
                current.update(layout)
            if moved:
                self._commit(state)
            return state["version"]

    def _next_number(self, state: dict) -> int:
        used = [int(n["id"][1:]) for n in state["notes"]]
        try:
            names = os.listdir(self.details_dir)
        except FileNotFoundError:
            names = []
        except OSError as exc:
            raise StoreUnavailable(f"無法讀取 {self.details_dir}：{exc}") from exc
        matches = (DETAIL_FILE.fullmatch(name) for name in names)
        used += [int(m.group(1)) for m in matches if m]
        return max([state["nextId"], 1] + [n + 1 for n in used])

    def _read_markdown(self, note_id: str) -> str | None:
        path = self.detail_path(note_id)
        try:
            return path.read_bytes().decode("utf-8")
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError) as exc:
            raise StoreUnavailable(f"無法讀取詳細檔，未覆蓋 {path}：{exc}") from exc

    def _commit(self, state: dict, note_id: str | None = None, markdown: str | None = None) -> None:
        state["version"] += 1
        raw = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
        previous = self._read_markdown(note_id) if markdown is not None else None
        write_markdown = markdown is not None and markdown != previous
        try:
            if write_markdown:
                self.details_dir.mkdir(parents=True, exist_ok=True)
                _atomic_write(self.detail_path(note_id), markdown)
            _atomic_write(self.notes_path, raw)
        except OSError as exc:
            if write_markdown and previous is not None:
                # Without this, retrying a failed append would add the text twice.
                try:
                    _atomic_write(self.detail_path(note_id), previous)
                except OSError:
                    pass
            raise StoreUnavailable(f"便簽寫入失敗：{exc}") from exc

    @contextmanager
    def _locked(self):
        try:
            self.board_dir.mkdir(parents=True, exist_ok=True)
            stream = open(self.lock_path, "a+b")
        except OSError as exc:
            raise StoreUnavailable(f"無法建立鎖檔：{exc}") from exc
        with stream:
            deadline = time.monotonic() + self.lock_timeout
            while True:
                try:
                    if _try_lock(stream):
                        break
                except OSError as exc:
                    raise StoreUnavailable(f"無法取得便簽鎖：{exc}") from exc
                if time.monotonic() >= deadline:
                    raise StoreUnavailable("便簽正被其他程式寫入，等候逾時，請稍後再試")
                time.sleep(0.02)
            try:
                yield
            finally:
                _unlock(stream)
