"""开放索引原型的只读本机服务；复用已有示例库与 Markdown 解析器。"""
from __future__ import annotations
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent
REFERENCE = ROOT.parent / "library-portal"
ALLOWED = {".html", ".css", ".js", ".json", ".md", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif"}

class Handler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".md": "text/plain; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8"}
    def target(self):
        path = unquote(urlsplit(self.path).path)
        if path in {"", "/"}:
            path = "/index.html"
        if path.startswith("/library/"):
            base, relative = REFERENCE / "library", path[len("/library/"):]
        elif path == "/markdown.js":
            base, relative = REFERENCE, "markdown.js"
        else:
            base, relative = ROOT, path.lstrip("/")
        try:
            candidate = (base / relative).resolve()
            parts = candidate.relative_to(base.resolve()).parts
            if any(part.startswith(".") for part in parts):
                return None
            return candidate if candidate.is_file() and candidate.suffix.lower() in ALLOWED else None
        except (ValueError, OSError):
            return None
    def translate_path(self, path):
        return str(self.target() or ROOT / "__not_found__")
    def do_GET(self):
        if not self.target():
            self.send_error(404, "Not found")
            return
        super().do_GET()
    def do_HEAD(self):
        if not self.target():
            self.send_error(404, "Not found")
            return
        super().do_HEAD()
    def do_POST(self):
        self.send_error(405, "Read only")
    do_PUT = do_POST
    do_PATCH = do_POST
    do_DELETE = do_POST
    def list_directory(self, path):
        self.send_error(404)
        return None
    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=9376)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=str(ROOT)))
    print(f"开放索引预览：http://127.0.0.1:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
