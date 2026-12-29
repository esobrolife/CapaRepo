"""Panel commands. Publishing never stages files, and backup never calls Pages."""
from __future__ import annotations

import io
import json
import hashlib
import mimetypes
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import secrets
import time
import zipfile

import knowrepo_manager as manager
import knowledge_site as site
import pages_delivery as delivery

PLANS = {}
PREVIEWS = {}
KEEP_ON_UPDATE = ("PLANS", "PREVIEWS")


def current():
    root = manager.core.get_private_dir()
    if not root or not (root / "index.html").is_file():
        raise ValueError("請先連接 KnowRepo。")
    return root.resolve()


def settings(root):
    path = site.config_path(root, "publishing.json")
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if (data.get("repository") != "CapaRepo" or not data.get("repoId")
            or data.get("siteUrl") != delivery.url(data["owner"]) + "knowledge/"):
        raise ValueError("請核對私人庫的發布設定。")
    return data


def status(root):
    config = settings(root)
    library = site.Library(root)
    return {**library.status(), "siteUrl": config["siteUrl"] if config else "",
            "missingSnapshot": bool(config and not library.baseline),
            "needsRefresh": bool(config and (not config.get("enabled") or not library.baseline))}


def backup_plan(root):
    manager.validate(root)
    owner = manager.account()
    slug = manager.remote_slug(root)
    if not slug or slug.split("/")[0].lower() != owner.lower():
        raise ValueError("請確認 KnowRepo 的 origin 屬於目前登入的 GitHub 帳號。")

    def git(*args):
        return manager.run("git", *args, cwd=root)

    push_url = git("remote", "get-url", "--push", "--all", "origin")
    if push_url != git("remote", "get-url", "origin") or git("branch", "--show-current") != "main":
        raise ValueError("請確認私人庫的推送目標與 origin 相同，且使用 main 分支。")
    repo_id = manager.repository(slug)
    site.refresh_index(root)
    changed = git("status", "--porcelain", "--untracked-files=all")
    # Porcelain alone cannot distinguish two edits to the same file.
    fingerprint = hashlib.sha256(changed.encode())
    fingerprint.update(git("diff", "--cached", "--raw", "--no-abbrev").encode())
    filenames = git("ls-files", "-z", "--modified", "--others", "--exclude-standard")
    for name in sorted(set(filenames.split("\0")) - {""}):
        path = root / name
        fingerprint.update(name.encode() + b"\0")
        if path.is_symlink():
            fingerprint.update(str(path.readlink()).encode())
        elif path.is_file():
            if path.stat().st_size > 100 * 1024 * 1024:
                raise ValueError("備份包含超過 GitHub 單檔限制的檔案，請先整理。")
            fingerprint.update(hashlib.sha256(path.read_bytes()).digest())
    ahead = git("rev-list", "--count", "origin/main..HEAD")
    return {"slug": slug, "owner": owner, "repoId": repo_id, "head": git("rev-parse", "HEAD"),
            "changed": len(changed.splitlines()), "ahead": int(ahead), "state": fingerprint.hexdigest()}


def backup(root, plan):
    if backup_plan(root) != plan:
        raise ValueError("私人庫內容、帳號或目標已變更，請重新確認。")
    if plan["changed"]:
        owner = plan["owner"]
        manager.run("git", "add", "-A", "--", ".", cwd=root)
        manager.run("git", "-c", "user.name=" + owner, "-c", f"user.email={owner}@users.noreply.github.com",
                    "commit", "-m", "Back up KnowRepo", cwd=root)
    if manager.repository(plan["slug"]) != plan["repoId"]:
        raise ValueError("私人庫目標已變更，未推送。")
    manager.git_remote(root, "push", "origin", "main")
    head = manager.run("git", "rev-parse", "HEAD", cwd=root)
    if manager.git_remote(root, "ls-remote", "origin", "refs/heads/main").split()[:1] != [head]:
        raise ValueError("尚未確認遠端版本，請重新核對私人庫。")
    return {"head": head}


def save_plan(root, kind, info):
    token = secrets.token_urlsafe(24)
    stat = root.stat()
    PLANS[token] = (time.monotonic() + 600, root, stat.st_ino, kind, info)
    return token


def start_preview(root, payload):
    # A separate origin keeps untrusted article HTML away from the panel and its API.
    prefix = "/" + secrets.token_urlsafe(24) + "/"

    class Preview(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            if (self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}" or
                    not path.startswith(prefix) or manager.core.get_private_dir() != root):
                self.send_error(404)
                return
            name = urllib.parse.unquote(path[len(prefix):])
            if name.endswith("/"):
                name += "index.html"
            try:
                with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                    raw = archive.read(name)
            except KeyError:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "application/octet-stream")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            if name.endswith(".html"):
                self.send_header("Content-Security-Policy", "sandbox allow-scripts; connect-src 'none'; object-src 'none'; base-uri 'none'")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    def stop(server):
        server.shutdown()
        server.server_close()

    if len(PREVIEWS) >= 4:
        stop(PREVIEWS.pop(next(iter(PREVIEWS))))
    server = ThreadingHTTPServer(("127.0.0.1", 0), Preview)
    PREVIEWS[prefix] = server
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def expire():
        match = PREVIEWS.pop(prefix, None)
        if match:
            stop(match)

    timer = threading.Timer(900, expire)
    timer.daemon = True
    timer.start()
    return f"http://127.0.0.1:{server.server_port}{prefix}knowledge/"


def dispatch(operation, data):
    if not isinstance(data, dict):
        raise ValueError("無效的操作。")
    if not manager.LOCK.acquire(blocking=False):
        raise ValueError("私人庫正在處理其他操作，請稍後重試。")
    try:
        root = current()
        for key, value in list(PLANS.items()):
            if value[0] <= time.monotonic():
                PLANS.pop(key)
        if operation == "status":
            return status(root)
        if operation == "visibility":
            site.change_visibility(root, data.get("id"), data.get("visibility"))
            return status(root)
        if operation in ("setup-review", "backup-review"):
            if operation == "setup-review":
                info = delivery.review()
                existing = settings(root)
                if existing and existing["repoId"] != info["repoId"]:
                    raise ValueError("帳號與既有發布庫不同，請切回原帳號。")
            else:
                info = backup_plan(root)
            return {"plan": info, "confirmation": save_plan(root, operation, info)}
        if operation in ("preview", "review"):
            lib = site.Library(root)
            if data.get("revision") != lib.revision:
                raise ValueError("筆記已變更，請重新整理後再選擇。")
            selected = data.get("selected")
            articles = lib.select(selected)
            if operation == "preview":
                payload, _ = site.build(articles)
                return {"path": start_preview(root, payload)}
            config = settings(root)
            if (not config or not config.get("enabled") or not lib.baseline
                    or not selected or len(set(selected)) != len(selected)):
                raise ValueError("請先連接網站並選取要發布的變更。")
            info = (config, lib.revision, selected)
            return {"siteUrl": config["siteUrl"], "total": len(articles),
                    "confirmation": save_plan(root, operation, info)}
        if operation == "apply":
            token = data.get("confirmation")
            entry = PLANS.pop(token, None) if isinstance(token, str) else None
            if (not entry or entry[0] < time.monotonic() or entry[1:3] != (root, root.stat().st_ino)):
                raise ValueError("確認已過期或私人庫已切換，請重新核對。")
            kind, plan = entry[3:]
            if kind == "backup-review":
                return backup(root, plan)
            if kind == "setup-review":
                if delivery.review() != plan:
                    raise ValueError("網站或帳號已變更，請重新確認。")
                config, archive, warning = delivery.prepare(plan)
                site.atomic(site.config_path(root, "publishing.json"), site.serialize(config))
            else:
                config, revision, selected = plan
                lib = site.Library(root)
                if settings(root) != config or lib.revision != revision:
                    raise ValueError("筆記或發布目標已變更，請重新整理。")
                archive, version = site.build(lib.select(selected))
                warning = delivery.deploy(config, archive, lib.baseline, version)
            site.atomic(site.config_path(root, site.SNAPSHOT), archive)
            return {**status(root), "warning": warning}
        raise ValueError("未知的知識庫操作。")
    except (OSError, KeyError, TypeError, zipfile.BadZipFile):
        raise ValueError("讀取檔案或服務回應失敗，請核對連線、設定與本機權限。") from None
    finally:
        manager.LOCK.release()
