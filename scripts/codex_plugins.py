"""Local shared Codex installations. Only an explicit CLI operation changes membership."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
try:
    import tomllib
except ImportError:  # The rest of the hub can still run on older Python.
    tomllib = None

import ai_rules
import capa_core

COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}")
GITHUB = re.compile(r"(?:https://github\.com/)?[\w.-]+/[\w.-]+(?:@[\w./-]+)?", re.ASCII)


def store() -> Path:
    return Path.home() / "Library/Application Support/CapaRepo/codex"


def settings_path() -> Path:
    private = capa_core.get_private_dir()
    if not private or not private.is_absolute() or not (private / "private-config").is_dir():
        raise ValueError("請先核對 PRIVATE_REPO_DIR 及 private-config 目錄。")
    path = private / "private-config/codex-plugins.json"
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("請核對私人設定的連結。")
    return path


def parts(pid):
    name, _, market = pid.partition("@")
    if (not COMPONENT.fullmatch(name) or not COMPONENT.fullmatch(market)
            or market.lower().startswith("openai-") or market.lower() in
            {"workspace-directory", "workspace-remote", "created-by-me-remote"}):
        raise ValueError("僅支援第三方本機外掛 name@marketplace。")
    return Path(market) / name


def profiles(names):
    allowed = {p.parent.name: p.parent for key, p in ai_rules.profiles().items()
               if (key == "codex" or key.startswith("codex:")) and p.parent.parent == Path.home()}
    if not names or len(set(names)) != len(names):
        raise ValueError("請指定不重複的 Codex 目錄。")
    result = {}
    for name in names:
        h = allowed.get(name)
        if not h or h.is_symlink() or not h.is_dir() or not re.fullmatch(r"\.codex(?:[-_.][\w.-]+)?", name):
            raise ValueError(f"Codex 目錄已變動，請核對 {name}")
        result[name] = h
    return result


def read(path):
    if path.is_symlink():
        raise ValueError(f"不可覆寫連結 {path.name}")
    return path.read_bytes() if path.exists() else None


def registry(raw):
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.get("schema") != 1
            or not isinstance(data.get("profiles"), list)
            or not all(isinstance(n, str) for n in data["profiles"])
            or not isinstance(data.get("plugins"), dict)
            or not isinstance(data.get("sources"), dict)):
        raise ValueError("共用 Plugin 設定格式錯誤")
    for pid, entry in data["plugins"].items():
        market = parts(pid).parent.name
        if (market not in data["sources"] or not isinstance(entry, dict)
                or not isinstance(entry.get("default"), bool)
                or not isinstance(entry.get("overrides"), dict)
                or not all(k in data["profiles"] and isinstance(v, bool)
                           for k, v in entry["overrides"].items())):
            raise ValueError(f"請核對 {pid} 的共用設定。")
    return data


def info():
    if not store().exists():
        return {}
    raw = read(settings_path())
    if raw is None:
        if (store() / "plugins").exists():
            raise ValueError("找不到共用 Plugin 設定檔。")
        return {}
    return registry(raw)


def ensure_tree(path, base):
    current = base
    for part in path.relative_to(base).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"路徑含未受管的連結 {current.name}")


@contextmanager
def locked():
    if tomllib is None or os.name != "posix":
        raise ValueError("共用安裝需要 Python 3.11 以上與 POSIX 目錄連結。")
    import fcntl
    root = store()
    ensure_tree(root, Path.home())
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(root / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def write(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    fd, name = tempfile.mkstemp(prefix=".plugin-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def commit_files(changes, undo, backup=None):
    for path, (old, new) in changes.items():
        if read(path) != old:
            raise ValueError(f"{path.name} 已被其他程式變更，請重新核對。")
        if old == new:
            continue
        if backup and old is not None:
            write(backup / (path.parent.name + "-" + path.name), old)
        write(path, new)
        undo.callback(write, path, old)


def encoded(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def parse(raw):
    return tomllib.loads((raw or b"").decode())


def table(text, kind, key, values):
    """Edit only simple Codex tables. Reject unsupported syntax before any file changes."""
    original = tomllib.loads(text)
    fields = original.get(kind, {}).get(key)
    header = f'[{kind}."{key}"]'
    if fields is None:
        text += ("\n" if text.endswith("\n") else "\n\n") + header + "\n"
        fields = {}
    if not isinstance(fields, dict):
        raise ValueError(f"不支援 {header} 格式。")
    lines = text.splitlines(keepends=True)
    active = False
    pending = values.copy()
    for idx, line in enumerate(lines):
        if line.lstrip().startswith("["):
            head = line.split("#", 1)[0].strip()
            if active:
                break
            active = head in {header, f"[{kind}.'{key}']", f"[{kind}.{key}]"}
        elif active:
            match = re.fullmatch(r'(\s*([\w-]+)\s*=\s*)(?:"(?:[^"\\]|\\.)*"|\x27[^\x27]*\x27|true|false)([ \t]*(?:#[^\r\n]*)?\r?\n?)', line)
            if match and match[2] in pending:
                val = pending.pop(match[2])
                lines[idx] = match[1] + json.dumps(val, ensure_ascii=False) + match[3]
    else:
        idx = len(lines)
    if not active:
        raise ValueError(f"請核對 {header} 格式。")
    if pending:
        extra = "".join(f"{k} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in pending.items())
        lines.insert(idx, ("" if lines[idx-1].endswith("\n") else "\n") + extra)
    result = "".join(lines)
    original.setdefault(kind, {}).setdefault(key, {}).update(values)
    if tomllib.loads(result) != original:
        raise ValueError(f"{header} 以外的欄位發生變動，停止寫入。")
    return result


def current(entry, name, config, pid):
    actual = config.get("plugins", {}).get(pid, {}).get("enabled", True)
    if not isinstance(actual, bool):
        raise ValueError(f"請核對 {name} 的 {pid} 開關。")
    overrides = entry["overrides"]
    if actual != overrides.get(name, entry["default"]):
        if actual == entry["default"]:
            overrides.pop(name, None)
        else:
            overrides[name] = actual


def linked(h, pid):
    rel = parts(pid)
    link = h / "plugins/cache" / rel
    ensure_tree(link.parent, h)
    target = store() / "plugins" / rel
    ensure_tree(target, store())
    return link.is_symlink() and target.is_dir() and link.readlink() == target


def toggle(home, pid, action):
    with locked():
        path = settings_path()
        old = read(path)
        state = registry(old or b"{}")
        homes = profiles(state["profiles"])
        if home not in homes.values() or pid not in state["plugins"]:
            raise ValueError("這個目錄沒有共用此外掛。")
        entry = state["plugins"][pid]
        changes = {}
        for name, h in homes.items():
            cfg = h / "config.toml"
            raw = read(cfg)
            conf = parse(raw)
            if pid not in conf.get("plugins", {}) or not linked(h, pid):
                raise ValueError(f"{name} 的共用安裝已變動，請核對後再試。")
            current(entry, name, conf, pid)
            changes[cfg] = (raw, raw)
        if action == "follow":
            entry["overrides"].pop(home.name, None)
        elif action in ("enable", "disable"):
            entry["overrides"][home.name] = action == "enable"
        elif action in ("default-on", "default-off"):
            entry["default"] = action == "default-on"
        else:
            raise ValueError("不支援的共用開關。")
        for cfg, (raw, _) in changes.items():
            flag = entry["overrides"].get(cfg.parent.name, entry["default"])
            changes[cfg] = raw, table(raw.decode(), "plugins", pid, {"enabled": flag}).encode()
        changes[path] = old, encoded(state)
        with ExitStack() as undo:
            commit_files(changes, undo)
            undo.pop_all()


def verify_folder(folder, name, market=False):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"缺少實體目錄 {folder}")
    if any(p.is_symlink() for p in folder.rglob("*")):
        raise ValueError(f"{name} 含有連結，請先檢查內容。")
    if market:
        files = [folder / path for path in (".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json")]
    else:
        versions = [p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")]
        if len(versions) != 1:
            raise ValueError(f"請核對 {name} 的版本目錄。")
        files = [versions[0] / path for path in (".codex-plugin/plugin.json", ".claude-plugin/plugin.json")]
    manifest = next((f for f in files if f.is_file()), None)
    data = json.loads(manifest.read_bytes()) if manifest else {}
    if not isinstance(data, dict) or data.get("name") != name:
        raise ValueError(f"{name} 與 manifest 不符。")
    return data


def stage_plugin(temp, source, pid):
    """Let Codex resolve the package in a disposable home without touching any profile."""
    rel = parts(pid)
    market = rel.parent.name
    if (not isinstance(source, str) or source.startswith(("-", "."))
            or ".." in Path(source).parts or not (GITHUB.fullmatch(source)
                or (Path(source).is_absolute() and Path(source).is_dir()))):
        raise ValueError("來源須為 GitHub owner/repo 或已核對的本機絕對目錄。")
    temp.mkdir()
    def run(*args):
        res = subprocess.run(["codex", "plugin", *args, "--json"], cwd=temp, timeout=150,
                             env=dict(os.environ, CODEX_HOME=str(temp)), text=True, capture_output=True)
        if res.returncode:
            raise RuntimeError(f"Codex {args[0]} 失敗，請核對來源與 CLI 權限。")
        return json.loads(res.stdout)
    result = run("marketplace", "add", source)
    if result.get("marketplaceName") != market:
        raise ValueError("Marketplace 名稱與指定外掛不符。")
    folder = Path(result["installedRoot"])
    expected = Path(source) if Path(source).is_absolute() else temp / ".tmp/marketplaces" / market
    if folder.resolve() != expected.resolve():
        raise ValueError("Codex 回傳未預期的 Marketplace 位置。")
    if run("add", pid).get("pluginId") != pid:
        raise ValueError("Codex 回傳未預期的外掛。")
    return folder, temp / "plugins/cache" / rel


def publish(replacements, changes):
    """Same-volume directory swaps. Keep local backups, undo each completed step on error."""
    backups = store() / "backups"
    ensure_tree(backups, store())
    backups.mkdir(mode=0o700, exist_ok=True)
    backup = Path(tempfile.mkdtemp(dir=backups, prefix="change-"))
    with ExitStack() as undo:
        for path, new in replacements.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_symlink() or path.exists():
                saved = backup / path.relative_to(Path.home())
                saved.parent.mkdir(parents=True, exist_ok=True)
                path.rename(saved)
                undo.callback(saved.rename, path)
            if isinstance(new, Path):
                new.rename(path)
                undo.callback(path.rename, new)
            elif new is not None:
                path.symlink_to(new, target_is_directory=True)
                undo.callback(path.unlink)
        commit_files(changes, undo, backup)
        undo.pop_all()
    return backup


def apply(action, ids, selected=None, source=None, dry_run=False):
    if source and action != "install":
        raise ValueError("只有首次安裝能指定 --source。")
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("請指定不重複的 Plugin ID。")
    if action not in ("adopt", "install", "update") or (action != "adopt" and len(ids) != 1):
        raise ValueError("請一次安裝或更新一項。")
    with locked(), tempfile.TemporaryDirectory(dir=store(), prefix=".stage-") as tmp:
        stage = Path(tmp)
        path = settings_path()
        old = read(path)
        if old is None and (store() / "plugins").exists():
            raise ValueError("找不到既有的共用設定，停止寫入。")
        state = registry(old) if old is not None else {
            "schema": 1, "profiles": selected, "plugins": {}, "sources": {}}
        if selected and set(selected) != set(state["profiles"]):
            raise ValueError("指定的目錄與既有共用範圍不符。")
        homes = profiles(state["profiles"])
        originals = {h: read(h / "config.toml") for h in homes.values()}
        configs = {h: parse(raw) for h, raw in originals.items()}
        texts = {h: (raw or b"").decode() for h, raw in originals.items()}
        swaps = {}
        manifests = {}
        for pid in ids:
            rel = parts(pid)
            market, name = rel.parts
            installed = pid in state["plugins"]
            if installed != (action == "update"):
                raise ValueError(f"{pid} 已共用請使用 update，尚未共用請使用 install 或 adopt。")
            market_dst = store() / "marketplaces" / market
            pkg_dst = store() / "plugins" / rel
            ensure_tree(market_dst, store())
            ensure_tree(pkg_dst, store())
            if pkg_dst.exists() != installed:
                raise ValueError(f"共用內容有衝突 {pid}")
            known = market in state["sources"]
            if source and known and source != state["sources"][market]:
                raise ValueError("同名 Marketplace 已有其他來源。")
            origin = source or state["sources"].get(market)
            holders = [h for h, conf in configs.items() if pid in conf.get("plugins", {})]
            if action == "adopt":
                if len(holders) != 1:
                    raise ValueError(f"{pid} 必須有唯一的原始安裝，請先核對。")
                owner = holders[0]
                pkg = owner / "plugins/cache" / rel
                ensure_tree(pkg, owner)
                if known:
                    snapshot = market_dst
                else:
                    metadata = configs[owner].get("marketplaces", {}).get(market, {})
                    origin = metadata.get("source", "")
                    if metadata.get("source_type") != "git" or not GITHUB.fullmatch(origin):
                        raise ValueError(f"無法接管 {market}，請核對 GitHub 來源。")
                    snapshot = owner / ".tmp/marketplaces" / market
                    ensure_tree(snapshot, owner)
                    swaps[snapshot] = None
            else:
                if not origin:
                    raise ValueError("首次安裝需要 --source。")
                use = str(market_dst) if known and action == "install" else origin
                snapshot, pkg = stage_plugin(stage / "codex", use, pid)
                ensure_tree(pkg, stage)
            if market not in manifests:
                if market_dst.exists() != known:
                    raise ValueError(f"請核對共用來源 {market}。")
                manifests[market] = verify_folder(snapshot, market, market=True)
                if snapshot != market_dst:
                    new = stage / ("market-" + market)
                    shutil.copytree(snapshot, new, symlinks=True)
                    swaps[market_dst] = new
                state["sources"][market] = origin
            if name not in {p["name"] for p in manifests[market].get("plugins", [])}:
                raise ValueError(f"{pid} 未列於來源。")
            verify_folder(pkg, name)
            staged = stage / ("package-" + str(len(swaps)))
            shutil.copytree(pkg, staged, symlinks=True)
            swaps[pkg_dst] = staged
            entry = state["plugins"].setdefault(pid, {"default": True, "overrides": {}})
            for key, h in homes.items():
                link = h / "plugins/cache" / rel
                ensure_tree(link.parent, h)
                meta = configs[h].get("marketplaces", {}).get(market)
                if meta is not None and (meta.get("source"), meta.get("source_type")) not in (
                        (origin, "git"), (str(market_dst), "local")):
                    raise ValueError(f"{key} 的 {market} 來源衝突。")
                if installed:
                    if h not in holders or not linked(h, pid):
                        raise ValueError(f"{key} 的 {pid} 共用安裝不完整。")
                else:
                    if link.is_symlink() or ((link.exists() or h in holders) and
                                             not (action == "adopt" and h in holders)):
                        raise ValueError(f"{key} 已有 {pid}，不覆蓋。")
                    swaps[link] = str(pkg_dst)
                if h in holders:
                    current(entry, key, configs[h], pid)
                flag = entry["overrides"].get(key, entry["default"])
                text = table(texts[h], "marketplaces", market,
                             {"source_type": "local", "source": str(market_dst)})
                texts[h] = table(text, "plugins", pid, {"enabled": flag})
        changes = {h / "config.toml": (originals[h], t.encode()) for h, t in texts.items()}
        changes[path] = old, encoded(state)
        registry(changes[path][1])
        result = {"profiles": list(homes), "plugins": ids, "dryRun": dry_run}
        if not dry_run:
            result["backup"] = str(publish(swaps, changes))
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["adopt", "install", "update", "status"])
    parser.add_argument("ids", nargs="*", metavar="PLUGIN@MARKETPLACE")
    parser.add_argument("--profiles", nargs="+", help="首次指定目錄名稱，例如 .codex .codex-work")
    parser.add_argument("--source", help="首次加入的 GitHub owner/repo 或本機來源根目錄")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        if args.action == "status":
            data = info()
            result = {"profiles": data.get("profiles", []), "plugins": data.get("plugins", {})}
        else:
            result = apply(args.action, args.ids, args.profiles, args.source, args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
