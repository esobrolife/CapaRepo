"""Read the current CapaRepo instructions without executing project configuration."""
import argparse
import sys
from pathlib import Path


def find_root(start):
    if not start.is_dir():
        raise ValueError("目標專案目錄不存在")
    source = Path(__file__).resolve().parents[1]
    for path in (start, *start.parents):
        marker = path / ".capa"
        if marker.exists() or marker.is_symlink():
            base = (marker / "rules/base.md").resolve(strict=True)
            if base != (source / "docs/rules/base.md").resolve(strict=True):
                raise ValueError("掛載來源與本次查核的 CapaRepo 不一致")
            return path, source
        if path == source or (path / ".git").exists():
            break
    # Unmounted projects use the same CapaRepo without installing local links.
    if (source / "docs/rules/base.md").is_file() and (source / "scripts/setup_links.py").is_file():
        return None, source
    raise ValueError("找不到掛載規則或 CapaRepo，請確認目標位置")


def read_paths(path):
    fields = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, raw = line.partition("=")
            key = key.strip()
            if sep and key in ("CAPA_REPO_DIR", "PRIVATE_REPO_DIR", "KNOWLEDGE_DIR"):
                value = raw.strip().strip("'\"")
                if not value:
                    continue
                location = Path(value)
                if not location.is_absolute() or any(ord(ch) < 32 for ch in value):
                    raise ValueError(f"{key} 必須是絕對路徑")
                fields[key] = location.resolve()
    return fields


TOPICS = {
    "skills": ("rules/skills.md", "rules/mounts.md"),
    "mounts": ("rules/mounts.md",),
    "knowledge": ("rules/knowledge.md",),
    "checks": ("development-checks.md",),
}


def show(start, topics=()):
    project, repo = find_root(start.resolve(strict=True))
    config = repo / ".local.env"
    texts = [repo / "AGENTS.md", repo / "docs/rules/base.md",
             repo / "docs/coding-standards.md", repo / "docs/glossary.md"]
    paths = read_paths(config)
    if project:
        local = project / ".capa"
        linked = local / ".local.env"
        if linked.is_symlink() or linked.exists():
            if linked.resolve(strict=True) != config.resolve(strict=True):
                raise ValueError("專案與總庫的設定來源不同，請先確認掛載")
        for source in texts[1:3]:
            if (local / "rules" / source.name).resolve(strict=True) != source.resolve(strict=True):
                raise ValueError("規則來源不一致，請先確認掛載")
        company = local / "rules/company.md"
        if company.exists() or company.is_symlink():
            private = paths.get("PRIVATE_REPO_DIR")
            if not private or company.resolve(strict=True) != (private / "private-config/rules/company.md").resolve(strict=True):
                raise ValueError("專案補充規則與私人總庫不一致")
            texts.append(company)
    if paths.get("CAPA_REPO_DIR", repo) != repo:
        raise ValueError("掛載規則與 CAPA_REPO_DIR 指向不同位置")
    for topic in topics:
        for name in TOPICS[topic]:
            detail = repo / "docs" / name
            if detail.resolve(strict=True) != detail:
                raise ValueError("補充規則來源不一致")
            if detail not in texts:
                texts.append(detail)
    docs = [(f.name, f.read_text(encoding="utf-8-sig").strip()) for f in texts]
    if any(not body for _, body in docs):
        raise ValueError("有空白規則，請先確認主檔")
    print("專案掛載位置", project or "未使用專案掛載，僅定位規則來源")
    print("CAPA_REPO_DIR", repo)
    for key in ("PRIVATE_REPO_DIR", "KNOWLEDGE_DIR"):
        path = paths.get(key)
        if path is None:
            print(key, "未設定")
        else:
            print(key, path if path.is_dir() else "目錄無法使用")
    private = paths.get("PRIVATE_REPO_DIR")
    if (private and private.is_dir() and private != repo and repo not in private.parents
            and all(private in (private / rel).resolve().parents and repo not in (private / rel).resolve().parents
                    for rel in ("private-skills", "private-config/bundles.json"))):
        print("新建自製 Skill 預設私人（未指定公開）", private / "private-skills")
        print("個人分組", private / "private-config/bundles.json")
    else:
        print("新建自製 Skill 尚無可用私人落點，勿自動改存公庫。")
    for name, body in docs:
        print(f"\n--- {name} ---\n{body}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", type=Path, default=Path.cwd())
    parser.add_argument("--topic", action="append", choices=TOPICS, default=[])
    args = parser.parse_args()
    try:
        show(args.project, args.topic)
    except (OSError, RuntimeError, UnicodeError, ValueError, IndexError) as exc:
        print(f"無法完整讀取規則。{exc}", file=sys.stderr)
        sys.exit(2)
