"""Offline smoke test for the production bundle. Uses a fresh Chromium profile and mock HTTP data."""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.skills.registry import builtins

DIST = ROOT / "app/static/dist"


def main():
    items = [dict(id=k, origin="builtin", revision=1, enabled=True, **v.model_dump())
             for k, v in builtins().items()]
    run_browser("skills_browser.js", items)
    print("PASS: role selection, IME, skill center, creation, import, editing, isolation")


def run_browser(filename, items, *, chat=None):
    sys.stderr.reconfigure(encoding="utf-8")
    browser = next((p for p in [
        os.getenv("CHROME_BIN"), r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ] if p and Path(p).is_file()), None)
    if not browser:
        raise SystemExit("Set CHROME_BIN to a local Chromium executable")
    script = (ROOT / "tests" / filename).read_text(encoding="utf-8")
    page = (DIST / "index.html").read_text(encoding="utf-8").replace(
        "<head>", "<head><script>window.fixtures=" + json.dumps(items).replace("<", "\\u003c") +
        ";</script><script>" + script + "</script>")
    result = []
    done = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if chat and self.path.startswith("/chat/history?"):
                self.reply(chat(self.path, None))
                return
            if self.path == "/assistant":
                data, kind = page.encode(), "text/html; charset=utf-8"
            elif self.path.startswith("/static/dist/assets/"):
                path = DIST / "assets" / Path(self.path).name
                data = path.read_bytes()
                kind = "text/javascript" if path.suffix == ".js" else "text/css"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(data)

        def reply(self, response):
            self.send_response(response.status_code)
            self.send_header("Content-Type", response.headers["content-type"])
            self.end_headers()
            self.wfile.write(response.content)

        def do_POST(self):
            if chat and self.path == "/chat" and self.headers.get("Origin") == f"http://127.0.0.1:{self.server.server_port}":
                self.reply(chat(self.path, json.loads(self.rfile.read(min(8192, int(self.headers["Content-Length"]))))))
                return
            if self.path != "/result":
                self.send_error(404)
                return
            result.append(self.rfile.read(min(4000, int(self.headers["Content-Length"]))).decode())
            self.send_response(204)
            self.end_headers()
            done.set()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile, \
         ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        proc = subprocess.Popen([browser, "--headless", "--no-first-run", "--disable-background-networking",
                                 "--disable-sync", "--disable-extensions", "--disable-component-update",
                                 "--user-data-dir=" + profile, "--window-size=1280,900",
                                 f"http://127.0.0.1:{server.server_port}/assistant"],
                                stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        try:
            if not done.wait(timeout=25) or result != ["PASS"]:
                raise SystemExit(result or "Timed out waiting for browser")
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            server.shutdown()


if __name__ == "__main__":
    main()
