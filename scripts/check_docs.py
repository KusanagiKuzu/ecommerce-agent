"""Check local links in the project handbook without fetching upstream assets."""
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

root = Path(__file__).resolve().parents[1]
docs = root / "docs"
files = [root / "AGENTS.md", docs / "README.md", *sorted(docs.glob("*/**/*.md"))]
errors = []
navigation = (docs / "README.md").read_text(encoding="utf-8")
entries = re.findall(r"^\*\*当前交接\*\*\s*\[.*?\]\(([^)]+)\)", navigation, re.MULTILINE)
if len(entries) != 1:
    errors.append("docs/README.md 必须有唯一的当前交接链接")
else:
    current = docs / entries[0]
    records = sorted((docs / "handoff").glob("????-??-??/[0-9][0-9]-*.md"))
    if not records or current != records[-1]:
        errors.append("当前交接未指向最新日期和编号的交接记录，请核对导航")
    elif len(records) > 1:
        links = re.findall(r"\]\(([^)]+)\)", current.read_text(encoding="utf-8"))
        if not any((current.parent / link).resolve() == records[-2].resolve()
                   for link in links if not urlsplit(link).scheme):
            errors.append("当前交接缺少指向上一份交接的链接")
for path in files:
    body = path.read_text(encoding="utf-8-sig")
    for match in re.finditer(r"\]\(([^)]+)\)", body):
        target = urlsplit(match[1])
        if target.scheme or not target.path:
            continue
        dest = (path.parent / unquote(target.path)).resolve()
        if not dest.exists():
            errors.append(f"{path.relative_to(root)} -> {match[1]}")
if errors:
    raise SystemExit("\n".join(errors))
print(f"OK: local links in {len(files)} handbook files")
