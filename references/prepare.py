"""Fetch missing reference repositories and index their tracked skills."""
import csv
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent
PINS = {
    "sealeap-amazon-skills": "9b84c9dbcb156b32cc544c6e552b93e580cd32aa",
    "sealeap-ecommerce-skills": "fd89dce8d1cd55522e19c6ced4fe2c1ce61ada3d",
    "awesome-design-md-ecommerce": "e4dc419594fae8b1f5f678e0dc5e335e71b8e3bb",
}


def git(directory, *args):
    return subprocess.check_output(
        ["git", "-c", "core.longpaths=true", *args], cwd=directory
    ).decode("utf-8").strip()


def main():
    rows = []
    for repo, commit in PINS.items():
        folder = ROOT / "upstream" / repo
        if not folder.exists():
            folder.mkdir(parents=True)
            git(folder, "init", "-q")
            git(folder, "remote", "add", "origin", f"https://github.com/xjli360/{repo}.git")
            git(folder, "fetch", "--depth=1", "origin", commit)
            git(folder, "checkout", "--detach", commit)
        if not (folder / ".git").is_dir():
            raise SystemExit(f"Expected a Git repository at {folder}")
        if git(folder, "rev-parse", "HEAD") != commit or git(folder, "status", "--porcelain"):
            raise SystemExit(f"Unexpected revision or local changes in {folder}. No reset performed.")
        git(folder, "fsck", "--full")
        paths = git(folder, "ls-files", "-z").rstrip("\0").split("\0")
        skills = [p for p in paths if p.endswith("/SKILL.md")]
        print(repo, commit[:12], len(paths), "files,", len(skills), "skills")
        for path in skills:
            parts = path.split("/")
            content = (folder / path).read_text(encoding="utf-8-sig")
            title = next((s[2:].strip() for s in content.splitlines() if s.startswith("# ")), "")
            rows.append([repo, "/".join(parts[1:-2]), parts[-2], title,
                         f"upstream/{repo}/{path}", f"https://github.com/xjli360/{repo}/blob/{commit}/{path}"])
    with (ROOT / "skills.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["仓库", "分类", "技能目录", "标题", "相对路径", "固定版本链接"])
        writer.writerows(rows)


if __name__ == "__main__":
    main()
