"""Connect a local KnowRepo, or provision one beside CapaRepo after explicit review."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

import capa_core as core

LOCK = threading.Lock()
PLANS = {}
LOGIN = {}
KEEP_ON_UPDATE = ("PLANS", "LOGIN")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
OWNER = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
TEMPLATE = (
    "README.md", "00-inbox/board/index.html", "scripts/build-index.py",
    "scripts/serve.py", "scripts/notes.py", "scripts/notes_store.py",
    "開啟知識庫.command", "開啟知識庫.bat", "開啟便簽板.command", "開啟便簽板.bat",
)
READER = ("index.html", "shared/reader.css", "shared/reader.js", "shared/vendor/chart.umd.min.js")
DIRECTORIES = ("10-areas", "20-projects", "30-resources", "40-archive", "templates",
               "private-skills", "private-config/rules", "00-inbox/board/details")
ENV_KEYS = ("CAPA_REPO_DIR", "PRIVATE_REPO_DIR", "KNOWLEDGE_DIR")


def cli_env():
    return dict(os.environ, GH_HOST="github.com", GH_PROMPT_DISABLED="1", NO_COLOR="1",
                GH_NO_UPDATE_NOTIFIER="1", GIT_TERMINAL_PROMPT="0")


def run(*args, cwd=None, timeout=25, missing=False, input_text=None):
    # Neither the panel nor the logs should receive raw git/gh diagnostics or credentials.
    try:
        p = subprocess.run(args, cwd=cwd, env=cli_env(), input=input_text,
                           stdin=subprocess.DEVNULL if input_text is None else None,
                           capture_output=True, timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        raise ValueError("等待逾時。請檢查網路及 GitHub 上的實際狀態後再試。") from None
    except FileNotFoundError:
        raise ValueError("找不到必要工具，請檢查 Git、GitHub CLI 與目錄位置。") from None
    if p.returncode:
        if missing and "(HTTP 404)" in p.stderr:
            return None
        if args[0] == "gh":
            raise ValueError("GitHub 操作未完成，請檢查網路、登入帳號與儲存庫權限。")
        if args[0] == "git":
            raise ValueError("Git 操作未完成，請檢查本機 Git 設定、網路與存取權。")
        raise ValueError("無法完成本機操作，請檢查檔案與權限。")
    return p.stdout if '\0' in p.stdout else p.stdout.strip()


def start_login():
    # The non-interactive CLI prints a URL instead of opening a browser. Wait for
    # confirmation of a successful copy before inviting the user to paste anything.
    proc = subprocess.Popen(
        ["gh", "auth", "login", "--hostname", "github.com", "--web", "--clipboard"],
        env=cli_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    copied = threading.Event()
    ready = threading.Event()

    def discard_output():
        with proc.stderr:
            for line in proc.stderr:
                if b"copied to clipboard" in line:
                    copied.set()
                    ready.set()
                elif b"Failed to copy" in line:
                    ready.set()
            ready.set()

    threading.Thread(target=discard_output, daemon=True).start()
    if not ready.wait(20) or not copied.is_set():
        proc.kill()
        proc.wait()
        raise ValueError("無法複製授權代碼。請檢查剪貼簿、網路與 GitHub CLI 版本，再重新登入。")
    timer = threading.Timer(300, proc.kill)
    timer.daemon = True
    timer.start()
    LOGIN.update(process=proc, timer=timer)
    threading.Thread(target=webbrowser.open_new_tab, args=("https://github.com/login/device",), daemon=True).start()
    return {"waiting": True}


def login_step(operation):
    proc = LOGIN.get("process")
    if proc and operation == "cancel-login":
        proc.kill()
        proc.wait()
    if proc and proc.poll() is None:
        return {"waiting": True}
    if proc:
        LOGIN.pop("timer").cancel()
        LOGIN.clear()
    if operation == "login":
        return start_login()
    if operation == "cancel-login":
        return {"waiting": False}
    if not proc or proc.returncode:
        raise ValueError("GitHub 尚未完成授權或代碼已過期，請重新登入。")
    return status()


def github(route, *, missing=False):
    raw = run("gh", "api", "--hostname", "github.com", route, missing=missing, timeout=10)
    if raw is None:
        return None
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    raise ValueError("無法確認 GitHub 回應，未繼續。")


def account():
    login = github("user").get("login")
    if not isinstance(login, str) or not OWNER.fullmatch(login):
        raise ValueError("無法確認目前登入的 GitHub 帳號。")
    return login


def repository(slug, *, missing=False):
    data = github("repos/" + slug, missing=missing)
    if data is None:
        return None
    if str(data.get("full_name", "")).lower() != slug.lower() or not data.get("id"):
        raise ValueError("遠端名稱已變更，請重新確認帳號與儲存庫。")
    if data.get("private") is not True or data.get("visibility") != "private":
        raise ValueError("這個儲存庫不是 GitHub Private。請選擇私人儲存庫。")
    return data["id"]


def remote_slug(path):
    try:
        url = run("git", "remote", "get-url", "origin", cwd=path)
    except ValueError:
        return ""
    m = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w-]+)/([\w.-]+?)(?:\.git)?", url, re.ASCII)
    return "/".join(m.groups()) if m else ""


def status():
    path = core.get_private_dir()
    target = core.CAPA_ROOT.parent / "KnowRepo"
    info = {"path": str(path) if path else "", "configured": core.load_local_env().get("PRIVATE_REPO_DIR", ""),
            "target": str(target), "occupied": os.path.lexists(target),
            "git": bool(shutil.which("git")), "gh": bool(shutil.which("gh")),
            "account": "", "remote": "", "visibility": ""}
    if info["gh"]:
        try:
            info["account"] = account()
        except ValueError:
            pass
    if path and info["git"]:
        slug = info["remote"] = remote_slug(path)
        if slug and info["account"]:
            try:
                data = github("repos/" + slug)
                if data.get("full_name", "").lower() == slug.lower():
                    info["visibility"] = data.get("visibility", "")
            except ValueError:
                pass
    return info


def git_remote(folder, *args):
    # Only this command uses gh for HTTPS. Do not change the user's global Git settings.
    return run("git", "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
               *args, cwd=folder, timeout=180)


def validate(path):
    if path == core.CAPA_ROOT or core.CAPA_ROOT in path.parents or path in core.CAPA_ROOT.parents:
        raise ValueError("KnowRepo 需與 CapaRepo 分開，請選擇獨立的資料夾。")
    if not path.is_dir() or not (path / ".git").exists():
        raise ValueError("請選擇 KnowRepo 的 Git 根目錄。")
    required = ("scripts/build-index.py", "scripts/serve.py",
                "scripts/notes_store.py", "00-inbox/board/index.html", "index.html", "manifest.js", "_index.md")
    for name in required:
        item = path / name
        if item.resolve() != item or not item.is_file():
            raise ValueError(f"KnowRepo 結構不完整或路徑異常，請檢查 {name}。")
    for name in ("private-config", "private-skills"):
        item = path / name
        if item.is_symlink() or (item.exists() and not item.is_dir()):
            raise ValueError(f"請核對 {name} 目錄。")
    if Path(run("git", "rev-parse", "--show-toplevel", cwd=path)).resolve() != path:
        raise ValueError("請選擇獨立的 KnowRepo 根目錄。")
    for name, key, kind in (("bundles", "bundles", dict), ("managed-projects", "projects", list),
                            ("external-skills", "skills", dict)):
        cfg = path / "private-config" / (name + ".json")
        if cfg.is_symlink():
            raise ValueError("請先核對私人設定檔的連結。")
        if cfg.exists():
            try:
                data = json.loads(cfg.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or not isinstance(data.get(key), kind):
                    raise ValueError
            except ValueError:
                raise ValueError(f"請先修正 private-config/{cfg.name} 的格式。") from None


def make_initial(folder, login):
    # Copy individual, reviewed assets. Never copy a live KnowRepo, knowledge tree or local bundle.
    template = core.CAPA_ROOT / "templates/knowrepo"
    sources = {key: template / key for key in TEMPLATE}
    sources[".gitignore"] = template / "gitignore.txt"
    sources.update({key: template / key for key in READER})
    for key, src in sources.items():
        if src.resolve() != src or not src.is_file():
            raise ValueError(f"缺少初始化檔案 {key}，請更新 CapaRepo。")
        dest = folder / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        if key.endswith(".command"):
            dest.chmod(0o755)
    files = set(sources)
    for directory in DIRECTORIES:
        dest = folder / directory
        dest.mkdir(parents=True, exist_ok=True)
        (dest / ".gitkeep").touch()
        files.add(directory + "/.gitkeep")
    defaults = {
        "00-inbox/board/notes.json": {"schema": 1, "version": 0, "nextId": 1, "notes": []},
        "private-config/managed-projects.json": {"projects": []},
        "private-config/external-skills.json": {"skills": {}},
        "private-config/bundles.json": {"bundles": core.load_public_bundles()},
    }
    for key, data in defaults.items():
        (folder / key).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    files.update(defaults)
    # Isolated Python ignores PYTHONUTF8. The builder writes Chinese to a pipe.
    run(sys.executable, "-I", "-X", "utf8", "-B", "scripts/build-index.py", cwd=folder)
    files.update(("_index.md", "manifest.js"))
    run("git", "init", "-b", "main", cwd=folder)
    run("git", "add", "--force", "--", *sorted(files), cwd=folder)
    run("git", "-c", "user.name=" + login, "-c", f"user.email={login}@users.noreply.github.com",
        "commit", "-m", "Initialize private KnowRepo", cwd=folder)
    if set(run("git", "-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", "HEAD", cwd=folder).splitlines()) != files:
        raise ValueError("初始提交檔案與空白架構不符，未建立遠端。")
    validate(folder)


def env_snapshot():
    path = core.get_local_env_file()
    if path.is_symlink():
        raise ValueError(".local.env 是連結，請先核對來源。")
    return path.read_bytes() if path.exists() else None


def env_version(content):
    return hashlib.sha256(content).digest() if content is not None else None


def set_paths(target, previous):
    path = core.get_local_env_file()
    settings = dict(zip(ENV_KEYS, (core.CAPA_ROOT, target, target)))
    text = (previous or b"").decode("utf-8")
    lines = [line for line in text.splitlines(keepends=True)
             if line.partition("=")[0].strip() not in settings]
    if lines and not lines[-1].endswith("\n"):
        lines.append("\n")
    lines.extend(f'{key}="{value}"\n' for key, value in settings.items())
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".local.env.", suffix=".tmp", delete=False) as tmp:
        tmp.write("".join(lines).encode("utf-8"))
    try:
        if env_snapshot() != previous:
            raise ValueError("連接設定已變更，請重新整理。")
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def review(options):
    action = options.get("action")
    if action not in ("connect", "create", "restore"):
        raise ValueError("請選擇建立、還原或連接。")
    if not shutil.which("git"):
        raise ValueError("請先安裝 Git，然後重新開啟面板。")
    login, slug, repo_id = "", "", None
    if action == "connect":
        raw = options.get("path")
        if not isinstance(raw, str) or not Path(raw).expanduser().is_absolute():
            raise ValueError("請選擇本機 KnowRepo 的完整路徑。")
        path = Path(raw).expanduser().resolve()
        validate(path)
    else:
        if core.get_private_dir():
            raise ValueError("已有連接的 KnowRepo，保留原有設定。")
        path = core.CAPA_ROOT.parent / "KnowRepo"
        if os.path.lexists(path):
            raise ValueError("同層已經有 KnowRepo，請改用「連接本機 KnowRepo」。")
        name = options.get("name")
        if not isinstance(name, str) or not NAME.fullmatch(name) or name.lower().endswith(".git"):
            raise ValueError("請輸入 GitHub 儲存庫名稱，只能使用英數字、點、底線與連字號。")
        login = account()
        slug = f"{login}/{name}"
        repo_id = repository(slug, missing=True)
        if action == "create" and repo_id:
            raise ValueError("GitHub 已有同名私人庫，請改用「從 GitHub 還原」。")
        if action == "restore" and not repo_id:
            raise ValueError("找不到這個私人庫，請檢查名稱、帳號與權限。")
    if any(c in str(path) + str(core.CAPA_ROOT) for c in '\r\n"'):
        raise ValueError("路徑包含不支援的引號或換行。")
    plan = {"action": action, "path": str(path), "account": login, "remote": slug,
            "current": core.load_local_env().get("PRIVATE_REPO_DIR", ""), "repoId": repo_id}
    if action == "connect":
        # A folder can be replaced at the same path while the user reviews it.
        info = path.stat()
        plan["localId"] = (info.st_dev, info.st_ino)
    return plan


def install(plan):
    target = Path(plan["path"])
    slug = plan["remote"]
    url = f"https://github.com/{slug}.git"
    creating = plan["action"] == "create"
    # Never clone into an existing folder, even when it appears empty.
    with tempfile.TemporaryDirectory(prefix=".knowrepo-", dir=target.parent) as temp:
        folder = Path(temp) / "KnowRepo"
        if creating:
            folder.mkdir()
            make_initial(folder, plan["account"])
            run("git", "remote", "add", "origin", url, cwd=folder)
            if account() != plan["account"]:
                raise ValueError("GitHub 帳號已切換，請重新確認。")
            try:
                run("gh", "repo", "create", slug, "--private", cwd=folder, timeout=60)
            except ValueError:
                raise ValueError("無法確認建庫結果。請到 GitHub 檢查同名儲存庫與建庫權限，未推送檔案。") from None
            try:
                repo_id = repository(slug)
                if run("git", "remote", "get-url", "--push", "origin", cwd=folder) != url:
                    raise ValueError("Git 推送位置不符。")
                git_remote(folder, "push", "-u", "origin", "main")
                head = run("git", "rev-parse", "HEAD", cwd=folder)
                remote = git_remote(folder, "ls-remote", "origin", "refs/heads/main")
                if remote.split()[:1] != [head] or repository(slug) != repo_id:
                    raise ValueError("遠端版本不符。")
            except ValueError as exc:
                raise ValueError(f"已建立 {slug}，未連接。{exc} 請檢查 GitHub，已有完整檔案時可從 GitHub 還原。") from None
        else:
            git_remote(Path(temp), "clone", "--", url, str(folder))
            validate(folder)
            if remote_slug(folder).lower() != slug.lower() or repository(slug) != plan["repoId"]:
                raise ValueError("遠端已變更，未連接。")
        if os.path.lexists(target):
            raise ValueError("本機目的地已出現同名資料夾，未覆蓋。請重新確認。")
        folder.rename(target)


def apply(options, expected, version):
    previous = env_snapshot()
    if env_version(previous) != version or review(options) != expected:
        raise ValueError("帳號、目標或本機設定已變更，請重新確認。")
    if expected["action"] != "connect":
        install(expected)
    path = Path(expected["path"])
    try:
        validate(path)
        set_paths(path, previous)
    except (OSError, ValueError):
        raise ValueError(f"已保留 {path}。連接失敗，請檢查設定與寫入權限，再使用「連接本機 KnowRepo」。") from None
    return {"path": str(path)}


def dispatch(operation, data):
    if not isinstance(data, dict):
        raise ValueError("請提供設定內容。")
    if operation == "status":
        return status()
    if not LOCK.acquire(blocking=False):
        raise ValueError("另一個 KnowRepo 操作正在進行，請稍後再試。")
    try:
        if operation in ("login", "login-status", "cancel-login"):
            return login_step(operation)
        if operation == "open":
            path = core.get_private_dir()
            if not path or not path.is_absolute():
                raise ValueError("找不到已連接的 KnowRepo。")
            if sys.platform == "win32":
                os.startfile(str(path))
            else:
                run("open" if sys.platform == "darwin" else "xdg-open", str(path))
            return {}
        if operation == "review":
            options = {key: data.get(key) for key in ("action", "name", "path")}
            previous = env_snapshot()
            plan = review(options)
            now = time.monotonic()
            for key, entry in list(PLANS.items()):
                if entry[0] <= now:
                    PLANS.pop(key)
            token = secrets.token_urlsafe(24)
            PLANS[token] = (now + 300, options, plan, env_version(previous))
            return {"plan": {k: v for k, v in plan.items() if k not in ("localId", "repoId")},
                    "confirmation": token}
        if operation == "apply":
            key = data.get("confirmation")
            entry = PLANS.pop(key, None) if isinstance(key, str) else None
            if not entry or entry[0] <= time.monotonic():
                raise ValueError("確認已失效，請重新核對目的地。")
            return apply(*entry[1:])
        raise ValueError("未知的 KnowRepo 操作。")
    except OSError as exc:
        raise ValueError(f"本機讀寫失敗，請核對資料夾權限與可用空間（{exc.strerror}）。") from None
    finally:
        LOCK.release()
