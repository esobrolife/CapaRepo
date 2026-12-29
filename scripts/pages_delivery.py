"""GitHub-only transport. No git remote changes and no access to the private repo on Actions."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import knowrepo_manager as gh
import knowledge_site as site

UPSTREAM = "esobrolife/CapaRepo"
WORKFLOW = "publish-pages.yml"
WORKFLOW_PATH = ".github/workflows/" + WORKFLOW
API_VERSION = "2026-03-10"


def api(route, method="GET", body=None, *, optional=False):
    result = gh.run("gh", "api", "--hostname", "github.com", "-H", "X-GitHub-Api-Version: " + API_VERSION,
                    "--method", method, route, *(("--input", "-") if body is not None else ()),
                    input_text=json.dumps(body) if body is not None else None, missing=optional)
    if result is None:
        return None
    return json.loads(result) if result else {}


def url(owner):
    if not gh.OWNER.fullmatch(owner):
        raise ValueError("無效的發布帳號。")
    return f"https://{owner.lower()}.github.io/CapaRepo/"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def online(owner, name=site.MANIFEST):
    if not site.valid_path(name):
        raise ValueError("無效的網站路徑。")
    path = url(owner) + urllib.parse.quote(name) + "?verify=" + str(time.time_ns())
    try:
        with urllib.request.build_opener(NoRedirect()).open(path, timeout=12) as res:
            content = res.read(site.MAX_BYTES + 1)
            if len(content) > site.MAX_BYTES:
                raise ValueError("網站檔案過大。")
            return content
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
    except OSError:
        pass
    raise ValueError("無法核對線上版本。請確認網路與 GitHub Pages 網址。")


def check_repo(info, owner):
    slug = owner + "/CapaRepo"
    if (info.get("full_name", "").lower() != slug.lower() or info.get("visibility") != "public"
            or not info.get("permissions", {}).get("admin") or not info.get("id")
            or info.get("default_branch") != "main" or info.get("archived")):
        raise ValueError("請核對目前帳號的 CapaRepo 所有權、可見度與預設分支。")
    if slug.lower() != UPSTREAM.lower() and info.get("source", {}).get("full_name", "").lower() != UPSTREAM.lower():
        raise ValueError("已有同名儲存庫，但不是 CapaRepo 的 Fork。未修改任何設定。")


def verify_workflow(slug):
    # Never give a different / stale workflow an archive of the user's site.
    file = api(f"repos/{slug}/contents/{WORKFLOW_PATH}?ref=main", optional=True)
    expected = (gh.core.CAPA_ROOT / WORKFLOW_PATH).read_bytes().replace(b"\r\n", b"\n")
    if not file or base64.b64decode(file.get("content", "")).replace(b"\r\n", b"\n") != expected:
        raise ValueError(f"{slug} 的 main 尚未包含相符的發布流程，請先更新 CapaRepo 或同步 Fork。")


def check_pages(owner, info):
    if info.get("cname") or info.get("html_url", "").lower() != url(owner).lower():
        raise ValueError("現有 Pages 網址不符或已使用自訂網域。已保留原設定。")


def review():
    owner = gh.account()
    slug = owner + "/CapaRepo"
    path = "repos/" + slug
    repo = api(path, optional=True)
    if not repo and slug.lower() == UPSTREAM.lower():
        raise ValueError("無法確認 CapaRepo，請檢查帳號權限。")
    if repo:
        check_repo(repo, owner)
    verify_workflow(slug if repo else UPSTREAM)
    pages = api(path + "/pages", optional=True) if repo else None
    if pages:
        check_pages(owner, pages)
    return {"owner": owner, "slug": slug, "repoId": repo and repo["id"], "createFork": not repo,
            "existing": bool(pages), "mode": pages and pages.get("build_type"),
            "siteUrl": url(owner) + "knowledge/"}


def prepare(plan):
    owner, slug = plan["owner"], plan["slug"]
    path = "repos/" + slug
    if plan["createFork"]:
        fork = api("repos/" + UPSTREAM + "/forks", "POST", {"default_branch_only": True})
        for _ in range(15):
            info = api(path, optional=True)
            if info and info.get("source"):
                break
            time.sleep(2)
        else:
            raise ValueError("Fork 仍在建立中。請稍後重新檢查，會沿用已建立的儲存庫。")
        check_repo(info, owner)
        if info["id"] != fork.get("id"):
            raise ValueError("Fork 已變更，請重新確認。")
        verify_workflow(slug)
    else:
        info = api(path)
        check_repo(info, owner)
        if info["id"] != plan["repoId"]:
            raise ValueError("發布庫已變更，請重新確認。")

    # Inspect existing content before touching any repository settings.
    baseline = None
    legacy = False
    if plan["existing"]:
        raw = online(owner)
        if raw:
            legacy = not site.parse_manifest(raw).get("edition")
            if legacy and slug.lower() != UPSTREAM.lower():
                raise ValueError("現有網站不是此發布工具建立的網站，已停止以免覆蓋。")
            articles = site.previous(raw, lambda name: online(owner, name))
            if legacy and any(b"assets/" in files["index.html"] for _, files in articles.values()):
                raise ValueError("舊網站含沒有清單的附件，請先核對並移轉，已保留原網站。")
            baseline, version = site.build(articles, None if legacy else raw)
        elif plan["mode"] != "workflow" or online(owner, "index.html") is not None:
            raise ValueError("現有 Pages 網站無法辨識，已停止以免覆蓋。")

    try:
        perms = api(path + "/actions/permissions")
        if not perms["enabled"]:
            api(path + "/actions/permissions", "PUT", {"enabled": True})
        wf = path + "/actions/workflows/" + WORKFLOW
        if api(wf)["state"] != "active":
            api(wf + "/enable", "PUT")
        if api(wf)["state"] != "active":
            raise ValueError
    except (ValueError, KeyError):
        raise ValueError(f"請到 https://github.com/{slug}/actions 確認允許執行發布流程，再重新檢查。") from None
    pages = path + "/pages"
    if not plan["existing"]:
        api(pages, "POST", {"build_type": "workflow"})
    elif plan["mode"] != "workflow":
        api(pages, "PUT", {"build_type": "workflow"})
    check_pages(owner, api(pages))
    config = {"enabled": True, "provider": "github-pages", "owner": owner, "repository": "CapaRepo",
              "repoId": info["id"], "workflow": WORKFLOW, "siteUrl": plan["siteUrl"]}
    warning = ""
    if baseline is None:
        # A new site gets a blank library. Never automatically publish pending notes.
        baseline, version = site.build({})
        warning = deploy(config, baseline, "", version)
    elif legacy:
        # Re-deploy the verified online articles, never local unpublished edits.
        warning = deploy(config, baseline, site.digest(raw), version)
    return config, baseline, warning


def assert_destination(config):
    owner = config["owner"]
    slug = owner + "/CapaRepo"
    if gh.account() != owner:
        raise ValueError("登入帳號與網站不同，請切回網站擁有者帳號。")
    info = api("repos/" + slug)
    check_repo(info, owner)
    pages = api("repos/" + slug + "/pages")
    check_pages(owner, pages)
    if info["id"] != config["repoId"] or pages["build_type"] != "workflow":
        raise ValueError("網站或發布設定已變更，請重新連接。")
    verify_workflow(slug)
    return slug


def run_workflow(path, asset_id, checksum):
    wf = path + "/actions/workflows/" + WORKFLOW
    response = api(wf + "/dispatches", "POST", {"ref": "main", "inputs": {
        "asset_id": str(asset_id), "digest": checksum}})
    run_id = response.get("workflow_run_id")
    for _ in range(80):
        time.sleep(3)
        if not run_id:
            latest = api(wf + "/runs?event=workflow_dispatch&branch=main&per_page=20")
            run_id = next((r["id"] for r in latest["workflow_runs"] if r["display_title"] == "Pages " + checksum), None)
        if run_id:
            run = api(f"{path}/actions/runs/{run_id}")
            if run["status"] == "completed":
                if run["conclusion"] == "success":
                    return
                raise ValueError("GitHub Actions 部署未成功，請查看該次發布紀錄。")
    raise ValueError("等待部署逾時，請先核對 Actions 和網站，再重新連接。")


def deploy(config, archive, expected, version):
    slug = assert_destination(config)
    path = "repos/" + slug
    owner = config["owner"]
    current = online(owner)
    if (site.digest(current) if current else "") != expected:
        raise ValueError("網站已被更新。請重新連接以取得線上版本，再確認本次變更。")
    checksum = site.digest(archive)
    tag = "capa-site-" + checksum[:24]
    releases = path + "/releases"
    release = api(releases, "POST", {"tag_name": tag, "target_commitish": "main", "draft": True})
    if release.get("draft") is not True or release.get("tag_name") != tag:
        raise ValueError("無法確認暫存草稿，已停止部署。")
    route = releases + "/" + str(release["id"])
    warning = ""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            zipped = Path(tmp) / "site.zip"
            zipped.write_bytes(archive)
            gh.run("gh", "release", "upload", tag, str(zipped), "--repo", slug, timeout=180)
        draft = api(route)
        assets = [a for a in draft["assets"] if a["name"] == "site.zip" and a["size"] == len(archive)]
        if not draft["draft"] or len(assets) != 1 or draft["tag_name"] != tag:
            raise ValueError("暫存附件不符，已停止部署。")
        run_workflow(path, assets[0]["id"], checksum)
        for _ in range(20):
            result = online(owner)
            if result and site.digest(result) == version:
                break
            time.sleep(3)
        else:
            raise ValueError("Actions 已完成，但尚未讀到新版網站。請稍後重新連接核對。")
    except (ValueError, KeyError, OSError) as exc:
        failure = exc
    else:
        failure = None
    finally:
        try:
            draft = api(route)
            if draft.get("draft") and draft.get("tag_name") == tag:
                api(route, "DELETE")
            else:
                raise ValueError
        except (ValueError, KeyError):
            warning = f"暫存草稿 {tag} 未確認清除，請到 GitHub Releases 檢查。"
    if failure is not None:
        if warning:
            message = str(failure) if isinstance(failure, ValueError) else "未能確認部署。"
            raise ValueError(message + " " + warning) from None
        raise failure
    return warning
