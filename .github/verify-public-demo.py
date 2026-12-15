"""Audit the static artifact that can be served to anonymous visitors."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, unquote
import re
import subprocess

root = Path("public-demo").resolve()
assert (root / "index.html").is_file()
files = list(root.rglob("*"))
assert len(files) <= 100
assert sum(f.stat().st_size for f in files if f.is_file()) <= 3_000_000
safe = {".html", ".js", ".css", ".png", ".jpg", ".jpeg", ".webp", ".svg", ".mp4", ".vtt", ".md", ".mjs", ".json", ".txt"}
for f in files:
    assert not f.is_symlink() and (f.is_dir() or f.suffix.lower() in safe), f

class Audit(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.path = path
        self.policy = None

    def handle_starttag(self, name, attrs):
        d = dict(attrs)
        assert not any(key.startswith("on") for key in d), self.path
        assert name not in ("iframe", "object", "embed"), self.path
        if name == "meta" and d.get("http-equiv", "").lower() == "content-security-policy":
            assert self.policy is None, self.path
            self.policy = {parts[0]: parts[1:] for raw in d.get("content", "").split(";") if (parts := raw.split())}
        if name == "script":
            assert "src" in d, self.path
        if name == "form":
            assert not d.get("action"), self.path
        media = [d[key] for key in ("src", "poster") if d.get(key)]
        if name == "link" and d.get("href"):
            media.append(d["href"])
        for url in media:
            if url == "data:," and name == "link" and d.get("rel") == "icon":
                continue
            parts = urlsplit(url)
            assert not parts.netloc and not parts.scheme and not parts.path.startswith("/"), url
            target = (self.path.parent / unquote(parts.path)).resolve()
            assert target.is_relative_to(root) and target.is_file(), (self.path, url)
        if name == "a" and d.get("href"):
            url = d["href"]
            assert not re.match(r"(?i)\s*(javascript|data|file):", url), url

n = 0
for f in files:
    if f.suffix == ".html":
        a = Audit(f)
        a.feed(f.read_text(encoding="utf-8"))
        p = a.policy or {}
        for key in ("default-src", "connect-src", "base-uri", "object-src", "form-action"):
            assert p.get(key) == ["'none'"], (f, key)
        for key in ("script-src", "style-src"):
            assert set(p.get(key, ["'none'"])) <= {"'self'", "'none'"}, (f, key)
        n += 1
    elif f.suffix in (".mjs", ".js"):
        subprocess.run(["node", "--check", str(f)], check=True)
print(f"{n} public HTML entries validated, {sum(x.is_file() for x in files)} assets")
