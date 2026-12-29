"""Build one immutable website from selected changes and the last verified site."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import runpy
import secrets
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

import knowrepo_manager as manager

TEMPLATE = Path(__file__).resolve().parents[1] / "templates/knowrepo"
MANIFEST = "knowledge/manifest.js"
SNAPSHOT = "published-site.zip"
MAX_BYTES = 95 * 1024 * 1024  # Keep the private backup below GitHub's single Git file limit.
ASSETS = {".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif", ".avif", ".css", ".js", ".woff", ".woff2"}
FIELDS = ("id", "title", "category", "categoryLabel", "tags", "updated", "summary", "interactive", "visibility", "htmlPath")
PREFIX = "window.KNOWLEDGE_MANIFEST = "


def digest(data):
    return hashlib.sha256(data).hexdigest()


def serialize(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True).encode()


def atomic(path, raw):
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError("請先核對設定檔與目錄連結。")
    path.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as tmp:
        tmp.write(raw)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def config_path(root, name):
    path = root / "private-config" / name
    if path.resolve() != path:
        raise ValueError("私人設定不可指向其他位置。")
    return path


def valid_path(name):
    p = PurePosixPath(name)
    return (p.parts and not p.is_absolute() and p.as_posix() == name
            and not any(s.startswith(".") for s in p.parts)
            and not re.search(r'[\\?#%:\x00-\x1f]', name))


def check_id(key, builder):
    if (not valid_path(key) or "/" not in key or key.split("/")[0] not in builder["CATEGORY_LABELS"]
            or key == "00-inbox/board" or key.startswith("00-inbox/board/")):
        raise ValueError("文章路徑無效或屬於便簽板。")


def read_index(root, rebuild=False):
    # Use the bundled builder, including for older libraries with a legacy publisher.
    builder = runpy.run_path(str(TEMPLATE / "scripts/build-index.py"))
    items = builder["collect_entries"](root)
    if rebuild:
        for name in ("manifest.js", "_index.md"):
            if (root / name).is_symlink():
                raise ValueError("請先核對索引檔連結。")
        builder["write_manifest_js"](items, root)
        builder["write_index_md"](items, root)
    return items, builder


def refresh_index(root):
    """Bring generated indexes up to date for an offline restore without timestamp-only edits."""
    content = (root / "manifest.js").read_text(encoding="utf-8")
    try:
        data = json.loads(content.split(PREFIX, 1)[1].strip().removesuffix(";"))
        if data["mode"] != "private" or not isinstance(data["items"], list):
            raise ValueError
    except (ValueError, TypeError, IndexError, KeyError):
        raise ValueError("私人索引格式異常，請先核對 manifest.js 再重建索引。") from None
    items, _ = read_index(root)
    if items != data["items"]:
        read_index(root, rebuild=True)


def change_visibility(root, key, visibility):
    if visibility not in ("private", "public") or not isinstance(key, str):
        raise ValueError("無效的文章或公開設定。")
    items, builder = read_index(root)
    check_id(key, builder)
    file = root / key / "note.md"
    if key not in {entry["id"] for entry in items} or file.resolve() != file:
        raise ValueError("找不到原始筆記。")
    content = file.read_text(encoding="utf-8")
    match = re.match(r"^---[ \t]*\n(.*?)^---[ \t]*(?:\n|$)", content, re.S | re.M)
    header = match[1] if match else ""
    header = re.sub(r"(?m)^visibility[ \t]*:.*(?:\n|$)", "", header)
    text = f"---\n{header}visibility: {visibility}\n---\n" + (content[match.end():] if match else content)
    if builder["parse_frontmatter"](text).get("visibility") != visibility:
        raise ValueError("請先修正筆記的 visibility 欄位。")
    atomic(file, text.encode())
    read_index(root, rebuild=True)


def web_entry(item, files):
    entry = {key: item[key] for key in FIELDS}
    entry["files"] = {name: digest(data) for name, data in files.items()}
    return entry


def article(root, item):
    folder = root / item["id"]
    note = folder / "note.md"
    if note.resolve() != note or not item["htmlPath"]:
        raise ValueError("缺少 index.html 或文章含有連結。")
    front = re.match(r"^---[ \t]*\n(.*?)^---[ \t]*(?:\n|$)", note.read_text(encoding="utf-8"), re.S | re.M)
    flags = re.findall(r"(?m)^[ \t]*visibility[ \t]*:(.*)$", front[1]) if front else []
    if len(flags) != 1 or flags[0].strip().strip("'\u0022") != "public":
        raise ValueError("請核對筆記的公開標記。")
    assets = folder / "assets"
    if assets.is_symlink() or any(assets.rglob("note.md")):
        raise ValueError("請將巢狀筆記移出 assets，並移除附件目錄連結。")
    files = {}
    for src in [folder / "index.html", *sorted(assets.rglob("*"))]:
        if src.is_symlink():
            raise ValueError("公開附件不可為連結。")
        if not src.is_file():
            continue
        name = src.relative_to(folder).as_posix()
        if name != "index.html" and (not valid_path(name) or src.suffix.lower() not in ASSETS):
            continue
        if src.stat().st_size > MAX_BYTES:
            raise ValueError("網站附件過大。")
        files[name] = src.read_bytes()
    return web_entry(item, files), files


def parse_manifest(raw):
    try:
        body = raw.decode().split(PREFIX, 1)[1].strip().removesuffix(";")
        value = json.loads(body)
        if value["mode"] != "public" or not isinstance(value["items"], list):
            raise ValueError
        return value
    except (ValueError, KeyError, IndexError, TypeError):
        raise ValueError("公開網站索引格式不符，已停止以免覆蓋其他網站。") from None


def previous(raw, get_file):
    """Reassemble only listed public article files, never arbitrary members of a ZIP."""
    data = parse_manifest(raw)
    builder = runpy.run_path(str(TEMPLATE / "scripts/build-index.py"))
    articles = {}
    for item in data["items"]:
        key = item["id"]
        check_id(key, builder)
        if (item["visibility"] != "public" or item["htmlPath"] != key + "/index.html"
                or key in articles):
            raise ValueError("網站索引含有不符的文章。")
        hashes = item.get("files")
        if not hashes and data.get("edition"):
            raise ValueError("缺少已發布的網站檔案清單。")
        files = {}
        for name in hashes or ["index.html"]:
            if name != "index.html" and not (valid_path(name) and name.startswith("assets/")
                                             and PurePosixPath(name).suffix.lower() in ASSETS):
                raise ValueError("已發布的附件位置不正確。")
            body = get_file("knowledge/" + key + "/" + name)
            if body is None or (hashes and digest(body) != hashes[name]):
                raise ValueError("網站檔案與索引不一致，請稍後重新檢查。")
            files[name] = body
        if "index.html" not in files:
            raise ValueError("缺少已發布的文章。")
        articles[key] = web_entry(item, files), files
    return articles


def load_snapshot(root):
    path = config_path(root, SNAPSHOT)
    if not path.exists():
        return {}, ""
    try:
        with zipfile.ZipFile(path) as site:
            if sum(f.file_size for f in site.infolist()) > MAX_BYTES:
                raise ValueError("網站快照過大。")
            raw = site.read(MANIFEST)
            return previous(raw, site.read), digest(raw)
    except (KeyError, OSError, zipfile.BadZipFile):
        raise ValueError("上次發布快照不完整，請重新連接網站。") from None


def build(articles, manifest=None):
    """The archive is both the preview and the deployment payload."""
    builder = runpy.run_path(str(TEMPLATE / "scripts/build-index.py"))
    files = {"index.html": b'<!doctype html><meta http-equiv="refresh" content="0; url=knowledge/">'}
    for name in manager.READER:
        files["knowledge/" + name] = (TEMPLATE / name).read_bytes()
    entries = sorted((entry for entry, _ in articles.values()), key=lambda e: (e["updated"], e["title"]), reverse=True)
    if manifest is None:
        payload = {"mode": "public", "edition": secrets.token_hex(16), "items": entries,
                   "categories": [{"key": k, "label": v} for k, v in builder["CATEGORY_ORDER"]],
                   "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        manifest = PREFIX.encode() + serialize(payload) + b";\n"
    files[MANIFEST] = manifest
    for key, (_, content) in articles.items():
        for name, data in content.items():
            files["knowledge/" + key + "/" + name] = data
    if sum(map(len, files.values())) > MAX_BYTES:
        raise ValueError("網站超過 95 MiB，請縮小附件以便在私人庫備份。")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zipped:
        for name, data in files.items():
            zipped.writestr(name, data)
    return buffer.getvalue(), digest(manifest)


class Library:
    def __init__(self, root):
        self.items, builder = read_index(root)
        self.live, self.baseline = load_snapshot(root)
        self.local = {}
        self.errors = {}
        self.changes = {}
        for item in self.items:
            key = item["id"]
            if item["visibility"] != "public":
                continue
            try:
                check_id(key, builder)
                self.local[key] = article(root, item)
            except (ValueError, OSError) as exc:
                self.errors[key] = str(exc)
            if key not in self.live:
                self.changes[key] = "add"
            elif key in self.errors or self.live[key][0] != self.local[key][0]:
                self.changes[key] = "update"
        for key in self.live.keys() - self.local.keys() - self.errors.keys():
            self.changes[key] = "remove"
        self.revision = digest(serialize([self.baseline, self.items,
                                          {k: v[0] for k, v in self.local.items()}, self.errors]))

    def status(self):
        seen = {entry["id"] for entry in self.items}
        rows = [*self.items, *(dict(self.live[k][0], deleted=True, visibility="private")
                               for k in sorted(self.live.keys() - seen))]
        return {"items": [dict(item, state=self.changes.get(item["id"],
                          "published" if item["id"] in self.live else "private"),
                          problem=self.errors.get(item["id"])) for item in rows],
                "revision": self.revision, "published": len(self.live)}

    def select(self, selected):
        if not isinstance(selected, list) or not all(isinstance(k, str) and k in self.changes for k in selected):
            raise ValueError("文章清單已變更，請重新選取。")
        result = self.live.copy()
        for key in selected:
            if key in self.errors:
                raise ValueError(self.errors[key])
            if key in self.local:
                result[key] = self.local[key]
            else:
                result.pop(key, None)
        return result
