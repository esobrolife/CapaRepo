"""Run trusted local pre-commit commands on a snapshot of the Git index."""
import argparse
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_test_cases import check

# Matched against the base name. Projects list only what is specific to them.
SECRETS = [".env", ".env.*", "*.p8", "*.p12", "*.pfx", "*.pem", "*.jks", "*.keystore", "id_rsa", "id_ed25519",
           "key.properties", "keystore.properties", "signing.properties", "credentials.json", "client_secret*.json",
           "*service-account*.json", "*service_account*.json", "*serviceaccount*.json"]
# A renamed key is still a key. Placeholders such as <token>, ${TOKEN} or your-secret-here are not.
SECRET_TEXT = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:\\[rn]|\s)*(?!your|example|placeholder|x{4})[A-Za-z0-9+/]{8}"
                         rb"|\"(?:refresh_token|client_secret|private_key|secret_access_key)\"\s*:\s*"
                         rb"\"(?!your|example|placeholder|x{4}|\*{4})[A-Za-z0-9+/=_.~:-]{16,}\"", re.I)
TEMPLATES = ["*.example", "*.sample", "*.template", "debug.keystore"]
# A check exits with this when it could not judge. Automake uses it for skipped tests. Python and Node crash with 1.
UNVERIFIED = 77


def git(*args):
    return subprocess.check_output(["git", "--literal-pathspecs", *args],
                                   stdin=subprocess.DEVNULL)


def blocked(name, plan):
    """Credentials are refused everywhere. The project adds its own patterns and lists its exceptions."""
    if matches(name, plan.get("forbid", [])):
        return True
    base = Path(name).name
    return matches(base, SECRETS) and not matches(base, TEMPLATES) and not matches(name, plan.get("allow", []))


def ignored(tree, names):
    """Newly added paths that the staged .gitignore files exclude, so they were added by force."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    rules = [e.split(b"\t", 1)[1] for e in git("ls-tree", "-r", "-z", tree).split(b"\0") if e.startswith(b"100")]
    rules = [os.fsdecode(n) for n in rules if n.split(b"/")[-1] == b".gitignore"]
    if not names or not rules:
        return []
    with tempfile.TemporaryDirectory(prefix="ignore-") as folder:
        subprocess.run(["git", "init", "-q", "--template=", folder], env=env, check=True)
        for name in rules:
            extract(tree, name, Path(folder))
        found = subprocess.run(["git", "-C", folder, "check-ignore", "--no-index", "-z", "--stdin"], env=env,
                               input=b"".join(os.fsencode(n) + b"\0" for n in names), stdout=subprocess.PIPE)
    if found.returncode not in (0, 1):
        raise ValueError("無法判斷忽略規則")
    return os.fsdecode(found.stdout).split("\0")[:-1]


def leaked(base, tree, delta):
    """Files whose staged text adds a private key or a filled-in token. Moving an existing one is left alone."""
    staged = {f"{tree}:{new}": new for _, new in delta if new and "\n" not in new}
    before = [f"{base}:{old}" for old, _ in delta if old and "\n" not in old]
    wanted = [*staged, *before]
    found = {}
    if wanted:
        sizes = subprocess.run(["git", "cat-file", "--batch-check"], input="\n".join(wanted).encode("utf-8", "surrogateescape") + b"\n",
                               stdout=subprocess.PIPE, check=True).stdout.splitlines()
        text = [w for w, line in zip(wanted, sizes) if b" blob " in line and int(line.split()[-1]) < 2_000_000]
        raw = subprocess.run(["git", "cat-file", "--batch"], input="".join(w + "\n" for w in text).encode("utf-8", "surrogateescape"),
                             stdout=subprocess.PIPE, check=True).stdout
        at = 0
        for name in text:
            end = raw.index(b"\n", at)
            size = int(raw[at:end].split()[-1])
            found[name] = set(SECRET_TEXT.findall(raw[end + 1:end + 1 + size]))
            at = end + size + 2
    known = set().union(*(found.get(name, set()) for name in before))
    return [new for name, new in staged.items() if found.get(name, set()) - known]


def snapshot():
    # Respect GIT_INDEX_FILE, including Git's temporary index for commit --only.
    head = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD^{tree}"],
                          stdout=subprocess.PIPE)
    if head.returncode == 1:
        # A new orphan branch can coexist with unrelated history.
        ref = os.fsdecode(git("symbolic-ref", "-q", "HEAD")).strip()
        if subprocess.run(["git", "show-ref", "--quiet", "--verify", ref]).returncode != 1:
            raise ValueError("無法查證 HEAD")
        base = git("mktree")
    else:
        head.check_returncode()
        base = head.stdout
    return base.decode().strip(), git("write-tree").decode().strip()


def changes(base, tree):
    raw = git("diff-tree", "-r", "--name-status", "-z", "--find-renames", base, tree, "--")
    items = iter(os.fsdecode(raw).split("\0")[:-1])
    for status in items:
        name = next(items)
        if status.startswith("R"):
            yield name, next(items)
        else:
            yield None if status == "A" else name, None if status == "D" else name


def extract(tree, name, root):
    path = Path(name)
    if path.is_absolute() or not path.parts or ".." in path.parts or path.as_posix() != name:
        raise ValueError(f"需要相對路徑 {name!r}")
    entry = git("ls-tree", "-z", tree, "--", name)
    if not entry.startswith((b"100644 blob ", b"100755 blob ")):
        raise ValueError(f"找不到一般檔案或不支援連結 {name!r}")
    oid = entry.split(b"\t", 1)[0].split()[2].decode()
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        subprocess.run(["git", "cat-file", "blob", oid], stdout=out, check=True)


def strings(items):
    return (isinstance(items, list) and items
            and all(isinstance(s, str) and s.strip() for s in items))


def unique(pairs):
    if len(pairs) != len(dict(pairs)):
        raise ValueError("檢查設定有重複欄位")
    return dict(pairs)


def load_plan(local):
    plan = json.loads((local / "checks.json").read_text(encoding="utf-8"), object_pairs_hook=unique)
    if (not isinstance(plan, dict) or set(plan) - {"forbid", "allow", "checks"}
            or not isinstance(plan.get("checks"), list) or not plan["checks"]
            or any(k in plan and not strings(plan[k]) for k in ("forbid", "allow"))):
        raise ValueError("需要非空的本機檢查清單")
    names = set()
    for job in plan["checks"]:
        if (not isinstance(job, dict) or set(job) - {"name", "paths", "command", "inputs", "cases"}
                or not strings([job.get("name")]) or job["name"] in names
                or not strings(job.get("command")) or not strings(job.get("paths", job.get("inputs")))):
            raise ValueError("檢查需有唯一名稱、觸發路徑和命令參數")
        names.add(job["name"])
        cmd = job["command"]
        if "inputs" in job:
            if not strings(job["inputs"]) or set(cmd) & {"{file}", "{old}", "{previous}"}:
                raise ValueError("群組檢查需列出固定輸入檔案")
        elif "{file}" not in cmd:
            raise ValueError("逐檔檢查需要獨立的 {file} 參數")
        if "cases" in job or "{report}" in cmd:
            cases = job.get("cases")
            if ("{report}" not in cmd or not cases or not isinstance(cases, list)
                    or not all(strings(c) and len(c) == 2 for c in cases)
                    or len(set(map(tuple, cases))) != len(cases)):
                raise ValueError("測試須提供 {report} 及不重複的 [classname, name] 清單")
    return plan


def matches(name, patterns):
    return name is not None and any(fnmatchcase(name, pattern) for pattern in patterns)


def run(job, local, base, tree, old=None, new=None, *, diagnostic=None):
    with tempfile.TemporaryDirectory(prefix="staged-") as folder:
        root = Path(folder)
        cwd = root / "work"
        report = root / "results.xml"
        tokens = {"{report}": str(report), "{python}": sys.executable, "{base}": base, "{tree}": tree}
        if "{git_dir}" in job["command"]:
            tokens["{git_dir}"] = os.fsdecode(git("rev-parse", "--absolute-git-dir")).rstrip("\n")
        for name in job.get("inputs", [new]):
            extract(tree, name, cwd)
        if new:
            tokens["{file}"] = "./" + new
            tokens["{previous}"] = old or ""
            tokens["{old}"] = ""
            if old and "{old}" in job["command"]:
                extract(base, old, root / "base")
                tokens["{old}"] = str(root / "base" / old)
        cmd = [tokens.get(a, a.replace("{local}/", str(local) + "/")) for a in job["command"]]
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        print("[local]", job["name"], new or "", file=sys.stderr, flush=True)
        result = subprocess.run(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, timeout=90,
                                stdout=diagnostic, stderr=diagnostic)
        if result.returncode:
            return result.returncode if result.returncode in (1, UNVERIFIED) else 2
        if "cases" in job:
            if report.is_symlink() or not report.is_file():
                raise ValueError("缺少本輪的測試報告")
            return check(ET.parse(report).getroot(), list(map(tuple, job["cases"])), qualified=True)
        return 0


def affected(job, old, new):
    if "inputs" in job:
        return any(matches(p, job.get("paths", [])) or p in job["inputs"] for p in (old, new))
    return matches(new, job["paths"])


def verify(local, plan):
    base, tree = snapshot()
    delta = list(changes(base, tree))
    for _, new in delta:
        if new and blocked(new, plan):
            print(f"[local] 禁止提交 {new!r}", file=sys.stderr)
            return 1
    for new in ignored(tree, [new for old, new in delta if old is None]):
        if not matches(new, plan.get("allow", [])) and not matches(Path(new).name, TEMPLATES):
            print(f"[local] 禁止提交 {new!r}，專案的 .gitignore 已排除", file=sys.stderr)
            return 1
    for new in leaked(base, tree, delta):
        if not matches(new, plan.get("allow", [])):
            print(f"[local] 禁止提交 {new!r}，內容含私鑰或權杖", file=sys.stderr)
            return 1
    count, unverified = 0, []
    for job in plan["checks"]:
        for old, new in delta:
            if not affected(job, old, new):
                continue
            result = (run(job, local, base, tree) if "inputs" in job
                      else run(job, local, base, tree, old, new))
            if result == UNVERIFIED:
                unverified.append(job["name"] if "inputs" in job else f"{job['name']} {new!r}")
            elif result:
                return result
            else:
                count += 1
            if "inputs" in job:
                break
    if (base, tree) != snapshot():
        raise ValueError("檢查期間 HEAD 或暫存內容變更，請重試")
    summary = [f"{count} 項通過"] * bool(count) + [f"{len(unverified)} 項未驗證：" + "、".join(unverified)] * bool(unverified)
    print("[local]", "，".join(summary) or "未命中需執行的命令")
    return 0


def hook_content():
    cmd = shlex.join([sys.executable, "-I", "-B", str(Path(__file__).resolve())])
    return f"#!/bin/sh\n# CapaRepo local staged checks\nexec {cmd}\n".encode()


def hook_action(common, install):
    custom = subprocess.run(["git", "config", "--get", "core.hooksPath"],
                            stdout=subprocess.DEVNULL)
    if custom.returncode != 1 or (common / "hooks").is_symlink():
        raise ValueError("已自訂 hooks 路徑或無法確認，請沿用現有管理方式")
    hook = common / "hooks/pre-commit"
    content = hook_content()
    if hook.is_symlink() or (hook.exists() and (not hook.is_file() or hook.read_bytes() != content)):
        raise ValueError("保留現有 pre-commit，未變更")
    if install:
        hook.parent.mkdir(exist_ok=True)
        if not hook.exists():
            with hook.open("xb") as out:
                out.write(content)
        hook.chmod(0o700)
        print("Installed", hook)
    elif hook.exists():
        hook.unlink()
        print("Removed", hook)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--install", action="store_true")
    actions.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    os.environ["GIT_NO_LAZY_FETCH"] = "1"
    try:
        os.chdir(os.fsdecode(git("rev-parse", "--show-toplevel")).rstrip("\n"))
        common = Path(os.fsdecode(git("rev-parse", "--git-common-dir")).rstrip("\n")).resolve()
        local = common / "capa-checks"
        if not args.uninstall:
            if local.is_symlink() or (local / "checks.json").is_symlink():
                raise ValueError("請使用本機獨立設定檔")
            plan = load_plan(local)
        if args.install or args.uninstall:
            hook_action(common, args.install)
            return 0
        result = verify(local, plan)
    except (OSError, ValueError, LookupError, subprocess.SubprocessError, ET.ParseError) as exc:
        print(f"[local] {exc}", file=sys.stderr)
        result = 2
    if result:
        print("[local] 檢查失敗" if result == 1 else "[local] 檢查未完成", file=sys.stderr)
    return result


if __name__ == "__main__":
    sys.exit(main())
