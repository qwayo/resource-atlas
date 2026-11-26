"""只读的原型文件服务，只绑定本机回环地址。"""
from __future__ import annotations
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit
import webbrowser

ROOT = Path(__file__).resolve().parent
ALLOWED_SUFFIXES = {".html", ".css", ".js", ".json", ".md", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif"}

class PortalHandler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".md": "text/plain; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8"}

    def _allowed(self):
        request_path = unquote(urlsplit(self.path).path)
        try:
            target = (ROOT / request_path.lstrip("/")).resolve()
            target.relative_to(ROOT)
        except (ValueError, OSError):
            return False
        if any(part.startswith(".") for part in target.relative_to(ROOT).parts):
            return False
        return target == ROOT or (target.is_file() and target.suffix.lower() in ALLOWED_SUFFIXES)

    def do_GET(self):
        if not self._allowed():
            self.send_error(404, "Not found")
            return
        super().do_GET()

    def do_HEAD(self):
        if not self._allowed():
            self.send_error(404, "Not found")
            return
        super().do_HEAD()

    def do_POST(self):
        self.send_error(405, "Read-only service")

    do_PUT = do_POST
    do_PATCH = do_POST
    do_DELETE = do_POST

    def list_directory(self, path):
        self.send_error(404, "Directory listing is disabled")
        return None

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

def main():
    parser = argparse.ArgumentParser(description="Resource Atlas 资料库首页原型")
    parser.add_argument("--port", type=int, default=9351)
    parser.add_argument("--open", action="store_true", help="启动后打开本机浏览器")
    args = parser.parse_args()
    handler = partial(PortalHandler, directory=str(ROOT))
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"原型地址：{url}", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

if __name__ == "__main__":
    main()

