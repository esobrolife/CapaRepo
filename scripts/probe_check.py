"""Exercise one trusted local job with paired synthetic file overlays in disposable Git."""
import argparse
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_implementation import affected, blocked, changes, git, load_plan, run


def job_digest(job, local):
    """Identify the job and its local helpers, so a later edit invalidates the recorded proof."""
    digest = hashlib.sha256(json.dumps(job, sort_keys=True).encode())
    for p in sorted(local.iterdir()):
        if p.is_file() and p.suffix not in (".json", ".md"):
            digest.update(p.name.encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return digest.hexdigest()


def record(local, job, passed, results):
    path = local / "proofs.json"
    proofs = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    proofs.pop(job["name"], None)
    if passed:
        proofs[job["name"]] = {"digest": job_digest(job, local), "date": date.today().isoformat(),
                               "seconds": {k: v["seconds"] for k, v in results.items()}}
    path.write_text(json.dumps(proofs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def overlay(folder):
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError(f"需要樣本目錄 {folder.name}")
    for p in sorted(folder.rglob("*")):
        name = p.relative_to(folder)
        if p.is_symlink() or ".git" in name.parts:
            raise ValueError("樣本只接受一般檔案及目錄")
        if p.is_dir():
            continue
        if not p.is_file():
            raise ValueError("樣本不是一般檔案")
        with p.open("rb") as f:
            oid = subprocess.check_output(["git", "hash-object", "-w", "--stdin"], stdin=f)
        git("update-index", "--add", "--cacheinfo", "100644", oid.decode().strip(), name.as_posix())
    return git("write-tree").decode().strip()


def probe(local, samples, name, expected, unrelated, keep=False):
    plan = load_plan(local)
    job = next((j for j in plan["checks"] if j["name"] == name), None)
    if not job or not expected.strip():
        raise ValueError("需要已設定的檢查名稱與具體的失敗診斷")
    if unrelated and affected(job, None, unrelated):
        raise ValueError("無關路徑也會命中，請查觸發範圍")
    git("init", "-q", "--template=")
    base = overlay(samples / "base")
    results = {}
    paths = None
    for variant in ("good", "bad"):
        git("read-tree", base)
        tree = overlay(samples / variant)
        delta = list(changes(base, tree))
        if not delta or (paths is not None and paths != delta):
            raise ValueError("兩組樣本必須相對基底改動同一組檔案")
        paths = delta
        if any(p and blocked(p, plan) for _, p in delta):
            raise ValueError("樣本會先被檔名限制攔截")
        selected = [pair for pair in delta if affected(job, *pair)]
        if not selected:
            raise ValueError("樣本未命中這項檢查")
        start = time.monotonic()
        with tempfile.TemporaryFile() as output:
            for old, new in selected:
                if "inputs" in job:
                    code = run(job, local, base, tree, diagnostic=output)
                    break
                code = run(job, local, base, tree, old, new, diagnostic=output)
                if code:
                    break
            output.seek(0)
            seen = expected.encode() in output.read()
        results[variant] = {"code": code, "diagnostic": seen, "seconds": round(time.monotonic()-start, 3)}
        if code not in (0, 1):
            raise ValueError(f"{variant} 未驗證、缺少執行證據或工具異常")
    passed = (results["good"]["code"] == 0 and not results["good"]["diagnostic"]
              and results["bad"]["code"] == 1 and results["bad"]["diagnostic"])
    if keep:
        record(local, job, passed, results)
    print(json.dumps({"job": name, "matched": passed, "samples": results}, ensure_ascii=False))
    return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, required=True, help="Trusted local directory containing checks.json")
    parser.add_argument("--samples", type=Path, required=True, help="Trusted samples with base/, good/, bad/")
    parser.add_argument("--job", required=True)
    parser.add_argument("--expect", required=True, help="Specific diagnostic emitted only by the broken sample")
    parser.add_argument("--unrelated", help="Optional relative path which should not select the job")
    parser.add_argument("--record", action="store_true", help="Keep the outcome in proofs.json beside checks.json")
    args = parser.parse_args()
    try:
        local = args.local.resolve(strict=True)
        samples = args.samples.resolve(strict=True)
        for key in list(os.environ):
            if key.startswith("GIT_"):
                del os.environ[key]
        os.environ.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        original = Path.cwd()
        with tempfile.TemporaryDirectory(prefix="probe-") as tmp:
            try:
                os.chdir(tmp)
                return probe(local, samples, args.job, args.expect, args.unrelated, args.record)
            finally:
                os.chdir(original)
    except (OSError, ValueError, LookupError, subprocess.SubprocessError, ET.ParseError) as exc:
        parser.exit(2, f"驗收未完成 {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
