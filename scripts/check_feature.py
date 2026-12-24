"""Check affected feature maps and run an independently specified JUnit command."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_test_cases import check

PLAN = "docs/feature-checks.json"
FIELDS = ("目標", "前置", "操作", "路徑", "成功", "失敗", "驗證")
GAP = r"[ \t\u3000]"


class Violation(Exception):
    """A known requirement is broken, rather than missing verification inputs."""


def git(*args):
    return subprocess.check_output(["git", "--no-optional-locks", *args]).decode("utf-8")


def revision(ref):
    return git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()


def require_checkout(head):
    if git("rev-parse", "--show-prefix").strip() or revision("HEAD") != head:
        raise ValueError("請在指定候選版本的 Git 根目錄執行")
    if git("status", "--porcelain", "-z", "--untracked-files=normal"):
        raise ValueError("需要乾淨的候選版本，請改用獨立 checkout，保留原工作中的修改")


def contains(tip, commit):
    result = subprocess.run(["git", "--no-optional-locks", "merge-base", "--is-ancestor", commit, tip],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode not in (0, 1):
        raise ValueError("無法確認提交的先後關係，請補齊本機歷史")
    return result.returncode == 0


def require_reviewed_base(base, head, into):
    """The base supplies the trusted plan, so the candidate must not be able to supply the base."""
    if base == head:
        problem = "比較基底就是候選版本，沒有差異可核對"
    elif not contains(head, base):
        problem = "候選版本沒有包含比較基底"
    elif not contains(into, base):
        problem = "比較基底尚未納入目標分支，其中的必跑清單可能未經審查"
    else:
        return
    fork = subprocess.run(["git", "--no-optional-locks", "merge-base", into, head],
                          capture_output=True, text=True).stdout.strip()
    hint = f"請改用 --base {fork}" if fork and fork != head else "請將 --base 指向開工前的提交"
    raise ValueError(f"{problem}。{hint}")


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("清單含重複的鍵")
    return data


def validate_path(name):
    if (not isinstance(name, str) or name in ("", ".") or "\\" in name
            or ":" in name or name.startswith("/") or ".." in PurePosixPath(name).parts
            or PurePosixPath(name).as_posix() != name):
        raise ValueError("清單須使用專案相對檔案路徑")


def valid_text(s):
    return isinstance(s, str) and s.strip() and s == s.strip()


def read_plan(args, base, changes):
    if args.approved_plan:
        source = args.approved_plan.resolve(strict=True)
        if Path.cwd() in source.parents:
            raise ValueError("額外核准的清單須來自候選工作樹外")
        raw = source.read_text(encoding="utf-8")
    else:
        if PLAN in changes:
            raise ValueError(f"{PLAN} 有修改，請獨立核對增刪並提供核准清單")
        raw = git("show", f"{base}:{PLAN}")
    data = json.loads(raw, object_pairs_hook=unique)
    if args.approved_plan and PLAN in changes:
        plan = Path(PLAN)
        if not plan.is_file() or plan.resolve() != Path.cwd() / plan:
            raise ValueError(f"請確認候選版本的 {PLAN}")
        if json.loads(plan.read_text(encoding="utf-8"), object_pairs_hook=unique) != data:
            raise ValueError(f"{PLAN} 與獨立核准清單不一致")
    if not isinstance(data, dict) or set(data) - {"target", "features", "exempt"}:
        raise ValueError("無效的功能檢查清單")
    if not valid_text(args.target) or data.get("target") != args.target:
        raise ValueError("測試目標與清單不符")
    features = data.get("features")
    exempt = data.get("exempt", {})
    if not isinstance(features, dict) or not features or not isinstance(exempt, dict):
        raise ValueError("清單須含功能及其驗收條件")
    for path, reason in exempt.items():
        validate_path(path)
        if not valid_text(reason):
            raise ValueError(f"{path} 未註明免驗理由")
    for key, item in features.items():
        if (not valid_text(key) or not isinstance(item, dict)
                or set(item) != {"map", "paths", "cases"}):
            raise ValueError(f"{key} 需要 map、paths 和 cases")
        validate_path(item["map"])
        for field in ("paths", "cases"):
            if not isinstance(item[field], list) or not item[field]:
                raise ValueError(f"{key} 缺少 {field}")
        for name in item["paths"]:
            validate_path(name)
        for case in item["cases"]:
            if not isinstance(case, list) or len(case) != 2 or not all(map(valid_text, case)):
                raise ValueError(f"{key} 需要完整的 [classname, name]")
        if len(set(map(tuple, item["cases"]))) != len(item["cases"]):
            raise ValueError(f"{key} 必跑案例重複")
    return features, exempt


def sections(text):
    result = {}
    for block in re.split(r"^## ", text, flags=re.M)[1:]:
        heading, _, body = block.partition("\n")
        result.setdefault(heading.strip(), []).append(body.strip())
    return result


def affected_sections(path, base, head):
    """A shared map edit should only invalidate the sections it actually changes."""
    old = (git("show", f"{base}:{path}") if git("--literal-pathspecs", "ls-tree", base, "--", path) else "")
    new = (git("show", f"{head}:{path}") if git("--literal-pathspecs", "ls-tree", head, "--", path) else "")
    before, after = sections(old), sections(new)
    return {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}


def verify_map(key, item):
    for name in [item["map"], *item["paths"]]:
        path = Path(name)
        if (not path.is_file() or path.resolve() != Path.cwd() / path
                or not git("--literal-pathspecs", "ls-files", "-z", "--", name)):
            raise Violation(f"{key} 找不到受版控的實體檔案 {name}")
    text = Path(item["map"]).read_text(encoding="utf-8-sig")
    blocks = sections(text).get(key, [])
    label = f"{item['map']} 的 {key}"
    if len(blocks) != 1:
        raise Violation(f"{label} 需要唯一的二級標題")
    values = {}
    for field in FIELDS:
        hits = re.findall(rf"^- {field}(?:{GAP}*[：:]{GAP}*|{GAP}+)(.+)$", blocks[0], flags=re.M)
        if len(hits) != 1 or hits[0].strip(" \t\u3000：:").lower() in ("", "-", "todo", "tbd", "待補", "待確認"):
            raise Violation(f"{label} 請核對「{field}」")
        values[field] = hits[0]
    for name in item["paths"]:
        if not any(f"`{name}`" in values[field] for field in ("路徑", "驗證")):
            raise Violation(f"{label} 缺少 {name} 的路徑或驗法")


def run_tests(command, target, head, cases):
    suite = f"{target}-{head}-{uuid.uuid4().hex}"
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "result.xml"
        # Substitute a complete argument or option value only. Leave inline code alone.
        tokens = {"{report}": str(report), "{suite}": suite}
        argv = []
        used = set()
        for arg in command:
            option, sep, value = arg.partition("=")
            token = value if sep else arg
            if token in tokens and (not sep or re.fullmatch(r"[-\w.]+", option)):
                arg = (option + sep if sep else "") + tokens[token]
                used.add(token)
            argv.append(arg)
        if used != tokens.keys():
            raise ValueError("請在 -- 後提供含 {report} 和 {suite} 的執行器參數")
        # Only the explicit command line supplies executable arguments. Never run map text.
        result = subprocess.run(argv, stdout=sys.stderr, stdin=subprocess.DEVNULL)
        require_checkout(head)
        if result.returncode:
            raise Violation(f"測試命令失敗，退出碼 {result.returncode}")
        if not report.is_file() or report.is_symlink():
            raise ValueError("執行器沒有產生本輪 JUnit 報告")
        root = ET.parse(report).getroot()
    suites = list(root.iter("testsuite"))
    if len(suites) != 1 or suites[0].get("name") != suite:
        raise ValueError("需要一個綁定本輪版本及目標的 JUnit suite")
    if root is not suites[0] and (root.tag != "testsuites" or list(root) != suites):
        raise ValueError("報告包含無法歸屬的結果")
    if list(suites[0].iter("testcase")) != suites[0].findall("testcase"):
        raise ValueError("無法確認巢狀案例所屬的測試組")
    log = io.StringIO()
    with redirect_stdout(log), redirect_stderr(log):
        code = check(root, sorted(cases), qualified=True)
    if code:
        error = Violation if code == 1 else ValueError
        raise error(log.getvalue().strip())


def verify(args, output):
    head = revision(args.head)
    base = revision(args.base)
    output.update(base=base, head=head, target=args.target)
    require_checkout(head)
    require_reviewed_base(base, head, revision(args.into))
    delta = git("diff", "--no-renames", "--name-only", "-z", base, head, "--")
    changes = set(delta.split("\0")) - {""}
    features, exempt = read_plan(args, base, changes)
    output["plan"] = "external" if args.approved_plan else PLAN
    remaining = changes - {PLAN}
    cases = set()
    selected = []
    maps = {item["map"] for item in features.values()}
    edits = {path: affected_sections(path, base, head) for path in maps & changes}
    for key, item in features.items():
        paths = set(item["paths"])
        changed = edits.get(item["map"], set())
        if paths & changes or key in changed:
            selected.append(key)
            remaining -= paths
            changed.discard(key)
            cases.update(map(tuple, item["cases"]))
    output["features"] = selected
    output["exempt"] = {p: exempt[p] for p in sorted(remaining & exempt.keys())}
    for key in selected:
        verify_map(key, features[key])
    unknown = sorted(remaining - exempt.keys() - maps)
    for path, keys in edits.items():
        unknown.extend(f"{path} / {key}" for key in sorted(keys))
    if unknown:
        output["unmapped"] = unknown
    if selected:
        output["required"] = sorted(cases)
        run_tests(args.runner, args.target, head, cases)
        output["verified"] = len(cases)
    if unknown:
        raise ValueError("尚未對應功能，請判定 " + ", ".join(unknown))
    if not selected:
        return "not_applicable"
    return "passed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Reviewed base commit with the trusted plan")
    parser.add_argument("--head", required=True, help="Expected candidate commit")
    parser.add_argument("--into", required=True, help="Branch that will receive the candidate. It must contain the base")
    parser.add_argument("--target", required=True)
    parser.add_argument("--approved-plan", type=Path, help="Independently approved external JSON")
    parser.add_argument("runner", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.runner[:1] == ["--"]:
        args.runner = args.runner[1:]
    output = {}
    try:
        output["status"] = verify(args, output)
    except Violation as exc:
        output.update(status="failed", reason=str(exc))
    except (OSError, ValueError, LookupError, ET.ParseError, subprocess.CalledProcessError) as exc:
        output.update(status="incomplete", reason=str(exc))
    print(json.dumps(output, ensure_ascii=False))
    return {"failed": 1, "incomplete": 2}.get(output["status"], 0)


if __name__ == "__main__":
    sys.exit(main())
