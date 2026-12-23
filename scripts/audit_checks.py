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
from check_implementation import affected, hook_content, load_plan, matches

MARKERS = set(("package.json tsconfig.json pyproject.toml requirements.txt Cargo.toml go.mod "
               "build.gradle build.gradle.kts pom.xml Package.swift Podfile project.pbxproj "
               "Makefile CMakeLists.txt Gemfile composer.json pubspec.yaml pytest.ini ruff.toml "
               "package-lock.json yarn.lock pnpm-lock.yaml uv.lock Podfile.lock .swiftlint.yml "
               ".pre-commit-config.yaml eslint.config.js eslint.config.mjs").split())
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


def audit(root, requested):
    scope, paths = inventory(root)
    files = [Path(p) for p in paths if not SKIP.intersection(Path(p).parts)]
    markers = sorted(p.as_posix() for p in files if p.name in MARKERS)
    suffixes = Counter(p.suffix for p in files if p.suffix)
    result = {"scope": scope, "markers": markers[:50], "marker_count": len(markers),
              "extensions": dict(suffixes.most_common(20)), "ran_checks": False, "jobs": []}
    if scope == "root-only":
        result["plan"] = "no-git-root"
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
        return result
    plan = load_plan(local)
    result["plan"] = "configured"
    tracked = set(paths)
    result["jobs"] = [job_status(j, tracked, local) for j in plan["checks"]]
    result["paths"] = {p: {"forbidden": matches(p, plan.get("forbid", [])),
                           "jobs": [j["name"] for j in plan["checks"] if affected(j, None, p)]}
                       for p in requested}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    parser.add_argument("--path", action="append", default=[], help="Simulate an added/modified path")
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.project.resolve(strict=True), args.path), ensure_ascii=False, indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"盤點未完成 {exc}\n")


if __name__ == "__main__":
    main()
