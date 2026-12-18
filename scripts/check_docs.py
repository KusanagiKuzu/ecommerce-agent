"""Check local links in the project handbook without fetching upstream assets."""
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

root = Path(__file__).resolve().parents[1]
docs = root / "docs"
files = [root / "AGENTS.md", docs / "README.md", *sorted(docs.glob("*/**/*.md"))]
errors = []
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
