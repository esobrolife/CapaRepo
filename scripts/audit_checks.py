"""Inventory local evidence without running project commands or reading source text."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_implementation import affected, hook_content, load_plan, matches, strings, unique
from probe_check import job_digest

MARKERS = set(("package.json tsconfig.json pyproject.toml requirements.txt Cargo.toml go.mod "
               "build.gradle build.gradle.kts pom.xml Package.swift Podfile project.pbxproj "
               "Makefile CMakeLists.txt Gemfile composer.json pubspec.yaml pytest.ini ruff.toml "
               "package-lock.json yarn.lock pnpm-lock.yaml uv.lock Podfile.lock .swiftlint.yml "
               ".pre-commit-config.yaml eslint.config.js eslint.config.mjs").split())
# Same identifiers and order as the table in docs/development-checks.md.
REQUIREMENTS = {
    "imports": "禁止的 import 會被擋",
    "legacy": "已淘汰的寫法不能再新增",
    "secrets": "憑證與驗收產物不進版控",
    "types": "改到的程式通過型別或編譯檢查",
    "lint": "lint 只擋新增的問題",
    "cases": "核心功能有必跑案例",
    "regression": "修過的 Bug 有回歸測試",
    "logs": "日誌不含機密，關鍵失敗查得到原因",
}
SECRET_NAMES = [".env", "app/.env", "certs/key.p8", "certs/key.p12", "certs/key.pem"]
SAFE_NAMES = [".env.example", "src/main.py"]
SKIP = {".git", ".venv", ".build", "node_modules", "Pods", "__pycache__", "vendor", "dist", "build"}


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_NO_LAZY_FETCH"] = "1"
    return os.fsdecode(subprocess.check_output(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root), *args],
        env=env, stdin=subprocess.DEVNULL))


def inventory(root):
    # Indicate the scope explicitly. Never walk into adjacent repositories.
    if (root / ".git").exists():
        files = git(root, "ls-files", "--cached", "-z").split("\0")[:-1]
        return "git-index", files
    return "root-only", [p.name for p in root.iterdir() if not p.is_symlink() and p.is_file()]


def hook_state(hook):
    if hook.is_symlink():
        return "external"
    if not hook.is_file():
        return "absent"
    if not os.access(hook, os.X_OK):
        return "not-executable"
    with hook.open("rb") as stream:
        data = stream.read(len(hook_content()) + 1)
    return "matches-current-runner" if data == hook_content() else "other-or-different-runner"


def job_status(job, tracked, local):
    missing = [p for p in job.get("inputs", []) if p not in tracked]
    cmd = job["command"]
    executable = sys.executable if cmd[0] == "{python}" else cmd[0].replace("{local}/", str(local) + "/")
    missing_local = [a for a in cmd if a.startswith("{local}/") and not (local / a[8:]).is_file()]
    return {"name": job["name"], "required_cases": len(job.get("cases", [])),
            "executable_found": bool(shutil.which(executable)),
            "missing_inputs": missing, "missing_helpers": missing_local,
            "matched_files": sum(affected(job, None, p) for p in tracked)}


def try_names(entry, forbid):
    missed = [n for n in SECRET_NAMES + entry["block"] if not matches(n, forbid)]
    wrong = [n for n in SAFE_NAMES + entry.get("allow", []) if matches(n, forbid)]
    if missed or wrong:
        notes = [f"未攔截 {', '.join(missed)}"] * bool(missed) + [f"誤擋 {', '.join(wrong)}"] * bool(wrong)
        return {"state": "gap", "reason": "，".join(notes) + "，請修正 checks.json 的 forbid"}
    return {"state": "met", "by": "names"}


def try_jobs(names, jobs, proofs, local):
    seconds = {}
    for name in names:
        proof = proofs.get(name)
        if name not in jobs:
            return {"state": "gap", "reason": f"checks.json 找不到「{name}」"}
        if not proof:
            return {"state": "gap", "reason": f"「{name}」沒有正反例證明，請用 probe_check.py --record 驗證"}
        if proof["digest"] != job_digest(jobs[name], local):
            return {"state": "gap", "reason": f"「{name}」的設定在驗證後改過，請重跑 probe_check.py --record"}
        seconds[name] = max(proof["seconds"].values())
    return {"state": "met", "by": "probe", "seconds": seconds}


def requirements(local, plan):
    """Derive every state from the project's own record. A gap is reported, never blocked."""
    def load(name):
        path = local / name
        if path.is_symlink():
            raise ValueError("需要獨立的本機設定")
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique) if path.exists() else {}
        if not isinstance(data, dict):
            raise ValueError(f"{name} 需為物件")
        return data

    entries, proofs = load("baseline.json"), load("proofs.json")
    if set(entries) - set(REQUIREMENTS):
        raise ValueError("baseline.json 含未知項目 " + ", ".join(sorted(set(entries) - set(REQUIREMENTS))))
    jobs = {j["name"]: j for j in plan.get("checks", [])}
    rows = []
    for key, title in REQUIREMENTS.items():
        entry = entries.get(key)
        if entry is None:
            row = {"state": "gap", "reason": "尚未登記"}
        elif not isinstance(entry, dict):
            raise ValueError(f"{key} 需為物件")
        elif key == "secrets" and "block" in entry and set(entry) <= {"block", "allow"} and all(map(strings, entry.values())):
            row = try_names(entry, plan.get("forbid", []))
        elif set(entry) == {"jobs"} and strings(entry["jobs"]):
            row = try_jobs(entry["jobs"], jobs, proofs, local)
        elif set(entry) in ({"skip"}, {"manual"}) and strings(list(entry.values())):
            row = ({"state": "skip", "reason": entry["skip"]} if "skip" in entry
                   else {"state": "met", "by": "manual", "evidence": entry["manual"]})
        else:
            raise ValueError(f"{key} 請擇一填寫 jobs、manual 或 skip，secrets 另可用 block 與 allow")
        rows.append({"id": key, "title": title, **row})
    return rows


def audit(root, requested):
    scope, paths = inventory(root)
    files = [Path(p) for p in paths if not SKIP.intersection(Path(p).parts)]
    markers = sorted(p.as_posix() for p in files if p.name in MARKERS)
    suffixes = Counter(p.suffix for p in files if p.suffix)
    result = {"scope": scope, "markers": markers[:50], "marker_count": len(markers),
              "extensions": dict(suffixes.most_common(20)), "ran_checks": False, "jobs": []}
    if scope == "root-only":
        result["plan"] = "no-git-root"
        result["requirements"] = [{"id": k, "title": v, "state": "gap", "reason": "不是 Git 專案根目錄"}
                                  for k, v in REQUIREMENTS.items()]
        return result
    common = root / git(root, "rev-parse", "--git-common-dir").rstrip("\n")
    hook = root / git(root, "rev-parse", "--git-path", "hooks/pre-commit").rstrip("\n")
    result["pre_commit_file"] = hook_state(hook)
    local = common / "capa-checks"
    config = local / "checks.json"
    if local.is_symlink() or config.is_symlink():
        raise ValueError("需要獨立的本機設定")
    if not config.exists():
        result["plan"] = "absent"
        result["requirements"] = requirements(local, {})
        return result
    plan = load_plan(local)
    result["plan"] = "configured"
    tracked = set(paths)
    result["jobs"] = [job_status(j, tracked, local) for j in plan["checks"]]
    result["paths"] = {p: {"forbidden": matches(p, plan.get("forbid", [])),
                           "jobs": [j["name"] for j in plan["checks"] if affected(j, None, p)]}
                       for p in requested}
    result["requirements"] = requirements(local, plan)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    parser.add_argument("--path", action="append", default=[], help="Simulate an added/modified path")
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.project.resolve(strict=True), args.path), ensure_ascii=False, indent=2))
    except (OSError, ValueError, LookupError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"盤點未完成 {exc}\n")


if __name__ == "__main__":
    main()
