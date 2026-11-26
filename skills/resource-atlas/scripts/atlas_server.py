"""提供本机资料阅读、收藏和回收站操作。"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import PurePosixPath
import re
import stat
import sys
from threading import Event, Lock, Thread
from urllib.parse import parse_qs, quote, unquote, urlsplit
import unicodedata
import webbrowser

from atlas_content import END, IMAGE_SUFFIXES, START, load_yaml, parse_brief
from atlas_fs import (CATALOG_PATH, PORTAL_ASSETS, RESERVED_ROOT, AtlasError, absolute, checked, component,
                      is_link, path_key, relative, unique_object)


DEFAULT_PORT = 9350
TRASH_SWEEP_INTERVAL = 60
TRASH_WRITES = {"/api/trash/move": "trash_resource", "/api/trash/restore": "restore_resource",
                "/api/trash/retry": "retry_operation"}
RESOURCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
TRASH_ID = re.compile(r"[a-f0-9]{32}")
INTERNAL_DIRECTORIES = frozenset({".atlas", ".git", ".obsidian"})
UI_FILES = {"/ui/app.js": "text/javascript; charset=utf-8", "/ui/styles.css": "text/css; charset=utf-8",
            "/ui/ui.js": "text/javascript; charset=utf-8", "/ui/shared.css": "text/css; charset=utf-8",
            "/ui/favorite-state.mjs": "text/javascript; charset=utf-8"}
MARKDOWN_TYPE = "text/plain; charset=utf-8"
IMAGE_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".avif": "image/avif", ".bmp": "image/bmp", ".ico": "image/x-icon",
}
IMAGE_PREFIXES = {
    ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"), ".bmp": (b"BM",), ".ico": (b"\x00\x00\x01\x00",),
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
ENTRY_MISSING = "资料库入口文件不完整。请用 reindex-plan --catalog-only 生成并应用修复计划后重新加载。"
CATALOG_UNAVAILABLE = "暂时无法读取资料目录。可稍后重试，或用 reindex-plan --catalog-only 检查入口。"
FILE_UNAVAILABLE = "这个文件暂时无法读取。请检查归档位置或重新读取目录。"
ANCHOR_PREFIX = "atlas-md-"


class RequestError(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message
        super().__init__(message)


def load_markdown_parser():
    try:
        from markdown_it import MarkdownIt
    except ImportError as exc:
        raise AtlasError("缺少 Markdown 阅读依赖。请使用启动技能的 Python 安装 requirements.txt 后重试。",
                         dependency="markdown-it-py") from exc
    return MarkdownIt("js-default", {"html": False, "linkify": False})


def check_public_segment(part, depth):
    name = path_key(part)
    if (depth == 0 and name in RESERVED_ROOT) or (depth >= 2 and name in INTERNAL_DIRECTORIES):
        raise AtlasError("资料文件路径包含内部保留目录")


def public_parts(path):
    parts = relative(path).parts
    for depth, part in enumerate(parts):
        check_public_segment(part, depth)
    return parts


def file_stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def open_regular(path):
    """检查打开前后的路径，并确认句柄指向获准的常规文件。"""
    checked(path)
    before = path.lstat()
    if is_link(before) or not stat.S_ISREG(before.st_mode):
        raise AtlasError("只能读取常规文件")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        checked(path)
        current = path.lstat()
        if (is_link(current) or not stat.S_ISREG(opened.st_mode)
                or not os.path.samestat(before, opened) or not os.path.samestat(opened, current)):
            raise AtlasError("文件在读取期间发生变化")
        yield stream, opened


def read_snapshot(stream, info):
    data = stream.read()
    if len(data) != info.st_size or file_stamp(os.fstat(stream.fileno())) != file_stamp(info):
        raise AtlasError("文件在读取期间发生变化")
    return data


def check_interface(root):
    for relative_path in PORTAL_ASSETS.values():
        with open_regular(root / relative_path):
            pass


@dataclass(frozen=True)
class Catalog:
    payload: bytes
    resources: frozenset[tuple[str, ...]]
    documents: frozenset[str]

    def image_type(self, parts):
        if len(parts) < 4 or parts[2] != "assets" or parts[:2] not in self.resources:
            return None
        suffix = PurePosixPath(parts[-1]).suffix.lower()
        return IMAGE_TYPES.get(suffix) if suffix in IMAGE_SUFFIXES else None


def parse_catalog(payload):
    data = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=unique_object)
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise AtlasError("目录版本无效")
    resources = data.get("resources")
    if not isinstance(resources, list):
        raise AtlasError("目录缺少资源列表")
    ids = set()
    resource_parts = set()
    resource_keys = set()
    document_paths = set()
    for entry in resources:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            raise AtlasError("目录的资源标识无效")
        identifier = entry["id"]
        parts = public_parts(entry.get("path"))
        key = path_key(entry["path"])
        if not identifier or identifier in ids or len(parts) != 2 or key in resource_keys:
            raise AtlasError("目录出现重复资源或无效路径")
        ids.add(identifier)
        resource_parts.add(parts)
        resource_keys.add(key)
        documents = entry.get("documents")
        if not isinstance(documents, dict) or "brief" not in documents:
            raise AtlasError("目录缺少资源简报")
        for name, path in documents.items():
            if name not in {"brief", "report"} or path != f"{entry['path']}/{name}.md":
                raise AtlasError("目录的文档范围无效")
            document_paths.add(path)
    return Catalog(payload, frozenset(resource_parts), frozenset(document_paths))


def local_path(current, target):
    """按 Markdown 的库内相对路径导航，在映射到 HTTP 路由前检查每段。"""
    decoded = unquote(target, errors="strict")
    if decoded.startswith("/"):
        raise AtlasError("资料文件链接必须是相对路径")
    parts = list(PurePosixPath(current).parts[:-1])
    for part in decoded.split("/"):
        if part == "..":
            if not parts:
                raise AtlasError("链接超出资料库")
            parts.pop()
        elif part not in {"", "."}:
            check_public_segment(part, len(parts))
            parts.append(component(part))
    return "/".join(parts)


def anchor_id(text):
    normalized = unicodedata.normalize("NFC", text).lower()
    slug = re.sub(r"[^\w]+", "-", normalized, flags=re.UNICODE).strip("-")
    return ANCHOR_PREFIX + (slug or "section")


def anchor_fragment(value):
    decoded = unquote(value, errors="strict")
    return quote(anchor_id(decoded), safe="") if decoded else ""


def link_target(catalog, current, value, *, image=False):
    if not value or "\\" in value or re.search(r"[\x00-\x20\x7f]", value):
        return None
    try:
        url = urlsplit(value)
        if url.scheme or url.netloc:
            if (not image and url.scheme in {"http", "https"} and url.hostname
                    and url.username is None and url.password is None):
                return url.geturl(), True
            return None
        if url.query:
            return None
        fragment = anchor_fragment(url.fragment)
        if not url.path:
            return (f"#{fragment}", False) if fragment and not image else None
        path = local_path(current, url.path)
        parts = public_parts(path)
    except (AtlasError, ValueError):
        return None
    image_type = catalog.image_type(parts)
    if (image and not image_type) or (not image and path not in catalog.documents and not image_type):
        return None
    href = "/files/" + quote(path, safe="/")
    if fragment and not image_type:
        href += "#" + fragment
    return href, False


def inline_label(tokens):
    parts = []
    for token in tokens or []:
        if token.type in {"text", "code_inline"}:
            parts.append(token.content)
        elif token.type in {"softbreak", "hardbreak"}:
            parts.append(" ")
        elif token.type == "image":
            parts.append(inline_label(token.children))
    return "".join(parts).strip()


def rewrite_inline(tokens, catalog, path):
    from markdown_it.token import Token

    result = []
    unavailable_links = []
    for token in tokens:
        if token.type == "link_open":
            target = token.attrGet("href") or ""
            link = link_target(catalog, path, target)
            unavailable_links.append(None if link else unquote(target, errors="replace"))
            if link:
                token.attrSet("href", link[0])
                if link[1]:
                    token.attrSet("target", "_blank")
                    token.attrSet("rel", "noopener noreferrer")
            else:
                token.tag = "span"
                token.attrs = {"class": "local-reference"}
        elif token.type == "link_close":
            location = unavailable_links.pop()
            if location is not None:
                token.tag = "span"
                note = Token("text", "", 0, content=f"（网页无法打开的位置 {location}）" if location else "（位置未提供）")
                result.append(note)
        elif token.type == "image":
            link = link_target(catalog, path, token.attrGet("src") or "", image=True)
            if link:
                token.attrSet("src", link[0])
                token.attrSet("loading", "lazy")
                token.attrSet("decoding", "async")
            else:
                description = inline_label(token.children)
                token = Token("text", "", 0, content=f"图片暂不可读：{description}" if description else "图片暂不可读")
        result.append(token)
    return result


def render_document(source, path, catalog):
    if path.endswith("/brief.md"):
        try:
            brief = parse_brief(source, path, validate=False)
        except AtlasError:
            pass  # 保留手改后的文件内容，便于从阅读页和原文核对。
        else:
            source = brief.body
            if brief.managed:
                source = "\n".join(line for line in source.split("\n") if line.rstrip("\r") not in {START, END})
    parser = load_markdown_parser()
    environment = {}
    tokens = parser.parse(source, environment)
    headings = []
    used_ids = set()
    next_suffixes = {}
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            label = inline_label(tokens[index + 1].children)
            base = anchor_id(label)
            suffix = next_suffixes.get(base, 1)
            identifier = base if suffix == 1 else f"{base}-{suffix}"
            while identifier in used_ids:
                suffix += 1
                identifier = f"{base}-{suffix}"
            next_suffixes[base] = suffix + 1
            used_ids.add(identifier)
            token.attrSet("id", identifier)
            depth = int(token.tag[1])
            if label and depth <= 3:
                headings.append({"id": identifier, "label": label, "depth": depth})
        elif token.type in {"th_open", "td_open"}:
            alignment = token.attrs.pop("style", "").removeprefix("text-align:")
            if alignment in {"center", "right"}:
                token.attrSet("class", "align-" + alignment)
        if token.children:
            token.children = rewrite_inline(token.children, catalog, path)
    return {"html": parser.renderer.render(tokens, parser.options, environment), "headings": headings}


def recognized_image(stream, suffix):
    header = stream.read(64)
    stream.seek(0)
    if suffix == ".webp":
        return header[:4] == b"RIFF" and header[8:12] == b"WEBP"
    if suffix == ".avif":
        brands = [header[8:12], *(header[i:i + 4] for i in range(16, len(header), 4))]
        return header[4:8] == b"ftyp" and any(brand in {b"avif", b"avis"} for brand in brands)
    return header.startswith(IMAGE_PREFIXES[suffix])


class AtlasServer(ThreadingHTTPServer):
    def __init__(self, root, port):
        self.root = root
        self.catalog_cache = None
        self.catalog_lock = Lock()
        self.write_lock = Lock()
        super().__init__(("127.0.0.1", port), PortalHandler)
        active_port = self.server_address[1]
        self.allowed_hosts = {f"127.0.0.1:{active_port}", f"localhost:{active_port}"}
        if active_port == 80:
            self.allowed_hosts.update({"127.0.0.1", "localhost"})

    def maintain_trash(self, stopping):
        from atlas_trash import purge_expired

        while not stopping.is_set():
            if self.write_lock.acquire(blocking=False):
                try:
                    if not getattr(self, "instance_stopping", False):
                        purge_expired(self.root)
                except (AtlasError, KeyError, OSError, TypeError, ValueError) as exc:
                    print(f"回收站到期清理暂未完成：{exc}", file=sys.stderr, flush=True)
                finally:
                    self.write_lock.release()
            stopping.wait(TRASH_SWEEP_INTERVAL)

    def serve_forever(self, poll_interval=0.5):
        stopping = Event()
        maintenance = Thread(target=self.maintain_trash, args=(stopping,), name="atlas-trash-maintenance")
        maintenance.start()
        try:
            super().serve_forever(poll_interval)
        finally:
            stopping.set()
            maintenance.join()

    def catalog(self):
        try:
            with self.catalog_lock, open_regular(self.root / CATALOG_PATH) as (stream, info):
                stamp = file_stamp(info)
                if self.catalog_cache and self.catalog_cache[0] == stamp:
                    return self.catalog_cache[1]
                catalog = parse_catalog(read_snapshot(stream, info))
                self.catalog_cache = stamp, catalog
                return catalog
        except (AtlasError, OSError, ValueError, RecursionError) as exc:
            raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, CATALOG_UNAVAILABLE) from exc


class PortalHandler(BaseHTTPRequestHandler):
    server_version = "ResourceAtlas"
    sys_version = ""

    def log_message(self, format, *args):
        # 文件名和搜索条件不写进访问日志。
        pass

    def headers_for(self, length, content_type, *, status=HTTPStatus.OK):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if status == HTTPStatus.METHOD_NOT_ALLOWED:
            route = self.path.partition("?")[0]
            methods = "POST" if route in TRASH_WRITES or route in {"/api/favorite", "/api/service/stop"} else "GET, HEAD"
            self.send_header("Allow", methods)
        self.end_headers()

    def send_bytes(self, data, content_type, *, status=HTTPStatus.OK):
        self.headers_for(len(data), content_type, status=status)
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_json(self, value, *, status=HTTPStatus.OK):
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_bytes(data, "application/json; charset=utf-8", status=status)

    def send_file(self, stream, info, content_type):
        self.headers_for(info.st_size, content_type)
        if self.command == "HEAD":
            return
        remaining = info.st_size
        while remaining:
            chunk = stream.read(min(remaining, 64 * 1024))
            if not chunk:
                break
            self.wfile.write(chunk)
            remaining -= len(chunk)

    def send_error(self, code, message=None, explain=None):
        if code == HTTPStatus.NOT_IMPLEMENTED:
            self.send_json({"message": "此入口不支持该请求方法。"}, status=HTTPStatus.METHOD_NOT_ALLOWED)
        else:
            super().send_error(code, message, explain)

    def send_interface(self, route):
        root = self.server.root
        try:
            if route in {"/", "/index.html"}:
                check_interface(root)
                target, content_type = root / PORTAL_ASSETS["index.html"], "text/html; charset=utf-8"
            else:
                target = root / PORTAL_ASSETS[route.removeprefix("/ui/")]
                content_type = UI_FILES[route]
            with open_regular(target) as (stream, info):
                data = read_snapshot(stream, info)
        except (OSError, AtlasError) as exc:
            raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, ENTRY_MISSING) from exc
        self.send_bytes(data, content_type)

    def send_document(self, query):
        try:
            parsed = parse_qs(query, strict_parsing=True, encoding="utf-8", errors="strict", max_num_fields=1)
            path, = parsed["path"]
            parts = public_parts(path)
        except (AtlasError, KeyError, ValueError) as exc:
            raise RequestError(HTTPStatus.BAD_REQUEST, "需要指定一个有效的资料文档路径。") from exc
        catalog = self.server.catalog()
        if path not in catalog.documents:
            raise RequestError(HTTPStatus.NOT_FOUND, FILE_UNAVAILABLE)
        root = self.server.root
        try:
            with open_regular(root.joinpath(*parts)) as (stream, info):
                source = read_snapshot(stream, info).decode("utf-8-sig")
        except (AtlasError, OSError) as exc:
            raise RequestError(HTTPStatus.NOT_FOUND, FILE_UNAVAILABLE) from exc
        except UnicodeError as exc:
            raise RequestError(HTTPStatus.UNPROCESSABLE_ENTITY, "Markdown 文件需使用 UTF-8。") from exc
        try:
            result = render_document(source, path, catalog)
        except AtlasError as exc:
            raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, str(exc)) from exc
        self.send_json(result)

    def send_resource(self, path):
        try:
            parts = public_parts(path)
        except AtlasError as exc:
            raise RequestError(HTTPStatus.NOT_FOUND, FILE_UNAVAILABLE) from exc
        catalog = self.server.catalog()
        is_document = path in catalog.documents
        content_type = MARKDOWN_TYPE if is_document else catalog.image_type(parts)
        if content_type is None:
            raise RequestError(HTTPStatus.NOT_FOUND, FILE_UNAVAILABLE)
        root = self.server.root
        try:
            with open_regular(root.joinpath(*parts)) as (stream, info):
                if not is_document and not recognized_image(stream, PurePosixPath(parts[-1]).suffix.lower()):
                    raise RequestError(HTTPStatus.NOT_FOUND, "这个图片文件暂时无法读取。")
                self.send_file(stream, info, content_type)
        except (AtlasError, FileNotFoundError, NotADirectoryError, PermissionError) as exc:
            raise RequestError(HTTPStatus.NOT_FOUND, FILE_UNAVAILABLE) from exc

    def checked_host(self):
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0].lower() not in self.server.allowed_hosts:
            raise RequestError(HTTPStatus.FORBIDDEN, "请使用本机资料库入口地址。")
        return hosts[0]

    def send_trash(self, host):
        from atlas_trash import list_trash

        origins = self.headers.get_all("Origin", [])
        if origins and origins != ["http://" + host]:
            raise RequestError(HTTPStatus.FORBIDDEN, "请从本机资料库页面读取回收站。")
        try:
            with self.server.write_lock:
                result = list_trash(self.server.root)
        except (AtlasError, KeyError, OSError, TypeError, ValueError) as exc:
            raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, f"暂时无法读取回收站。{exc}") from exc
        self.send_json(result)

    def route(self):
        host = self.checked_host()
        if self.path == "/api/service/instance":
            from atlas_service import handle_management

            if handle_management(self):
                return
        try:
            address = urlsplit(self.path)
            if address.scheme or address.netloc or address.fragment:
                raise ValueError
            route = unquote(address.path, errors="strict")
        except ValueError as exc:
            raise RequestError(HTTPStatus.BAD_REQUEST, "请求路径无效。") from exc
        if route in {"/", "/index.html"} or route in UI_FILES:
            self.send_interface(route)
        elif route == "/api/catalog":
            self.send_bytes(self.server.catalog().payload, "application/json; charset=utf-8")
        elif route == "/api/document":
            self.send_document(address.query)
        elif route == "/api/trash" and not address.query:
            self.send_trash(host)
        elif address.path in TRASH_WRITES:
            raise RequestError(HTTPStatus.METHOD_NOT_ALLOWED, "回收站操作需要提交请求。")
        elif route.startswith("/files/"):
            self.send_resource(route.removeprefix("/files/"))
        else:
            raise RequestError(HTTPStatus.NOT_FOUND, "这个位置没有可读取的资料。")

    def do_GET(self):
        try:
            try:
                self.route()
            except RequestError as exc:
                self.send_json({"message": exc.message}, status=exc.code)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    do_HEAD = do_GET

    def do_POST(self):
        try:
            try:
                host = self.checked_host()
                if self.path == "/api/service/stop":
                    from atlas_service import handle_management

                    if handle_management(self):
                        return
                if self.path == "/api/favorite":
                    self.save_favorite(host)
                elif self.path in TRASH_WRITES:
                    self.write_trash(host)
                else:
                    raise RequestError(HTTPStatus.METHOD_NOT_ALLOWED, "这个入口只支持读取。")
            except RequestError as exc:
                self.send_json({"message": exc.message}, status=exc.code)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    @contextmanager
    def writing(self):
        with self.server.write_lock:
            if getattr(self.server, "instance_stopping", False):
                raise RequestError(HTTPStatus.SERVICE_UNAVAILABLE, "资料库服务正在停止，请重新打开入口。")
            yield

    def read_write_request(self, host, action, label):
        if (self.headers.get_all("Origin", []) != ["http://" + host]
                or self.headers.get_all("X-Atlas-Request", []) != [action]):
            raise RequestError(HTTPStatus.FORBIDDEN, f"请从本机资料库页面{label}。")
        if (len(self.headers.get_all("Content-Type", [])) != 1
                or self.headers.get_content_type() != "application/json"):
            raise RequestError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "请求需要 JSON。")
        lengths = self.headers.get_all("Content-Length", [])
        if (len(lengths) != 1 or len(lengths[0]) > 4 or not lengths[0].isascii()
                or not lengths[0].isdigit() or not 0 < int(lengths[0]) <= 4096
                or self.headers.get_all("Transfer-Encoding")):
            raise RequestError(HTTPStatus.BAD_REQUEST, "请求长度无效。")
        length = int(lengths[0])
        self.connection.settimeout(5)
        try:
            raw = self.rfile.read(length)
        except OSError as exc:
            raise RequestError(HTTPStatus.BAD_REQUEST, "请求读取超时，请重试。") from exc
        try:
            if len(raw) != length:
                raise ValueError
            return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        except (ValueError, UnicodeError, AtlasError, RecursionError) as exc:
            raise RequestError(HTTPStatus.BAD_REQUEST, "请求 JSON 无效。") from exc

    def save_favorite(self, host):
        from atlas_favorites import set_favorite

        value = self.read_write_request(host, "favorite", "修改收藏")
        if (not isinstance(value, dict) or set(value) != {"id", "fav", "expected"}
                or not isinstance(value["id"], str) or not RESOURCE_ID.fullmatch(value["id"])
                or type(value["fav"]) is not bool or type(value["expected"]) is not bool):
            raise RequestError(HTTPStatus.BAD_REQUEST, "需要有效的资源标识和收藏状态。")
        try:
            with self.writing():
                result = set_favorite(self.server.root, self.server.catalog,
                                      value["id"], value["fav"], value["expected"])
        except KeyError as exc:
            raise RequestError(HTTPStatus.NOT_FOUND, "目录中没有这个资源，请重新读取目录。") from exc
        except (AtlasError, OSError, UnicodeError, ValueError) as exc:
            raise RequestError(HTTPStatus.CONFLICT, "收藏保存未完成，请重新读取目录后重试。" + str(exc)) from exc
        self.send_json(result)

    def write_trash(self, host):
        import atlas_trash

        value = self.read_write_request(host, "trash", "操作回收站")
        validator = RESOURCE_ID if self.path == "/api/trash/move" else TRASH_ID
        if (not isinstance(value, dict) or set(value) != {"id"}
                or not isinstance(value["id"], str) or not validator.fullmatch(value["id"])):
            raise RequestError(HTTPStatus.BAD_REQUEST, "需要有效的操作标识。")
        try:
            with self.writing():
                operation = getattr(atlas_trash, TRASH_WRITES[self.path])
                result = operation(self.server.root, value["id"])
        except KeyError as exc:
            raise RequestError(HTTPStatus.NOT_FOUND, "没有找到对应的资源、回收条目或操作。请重新读取。") from exc
        except (AtlasError, OSError, ValueError) as exc:
            raise RequestError(HTTPStatus.CONFLICT, f"回收站操作未完成。{exc}") from exc
        self.send_json(result)


def create_server(root, *, port=0):
    """在 127.0.0.1 创建服务，测试可指定由系统选择的端口。"""
    root = checked(absolute(root))
    if not root.is_dir():
        raise AtlasError("资料库目录不存在。请先通过技能初始化资料库。")
    if type(port) is not int or not 0 <= port <= 65535:
        raise AtlasError("服务端口必须是 0 到 65535 的整数。")
    load_markdown_parser()
    try:
        return AtlasServer(root, port)
    except OSError as exc:
        raise AtlasError(f"无法监听本机端口 {port}。可使用 --port 指定其他端口。", error=str(exc)) from exc


def viewer_port(root):
    config_path = root / ".atlas/config.yaml"
    try:
        with open_regular(config_path) as (stream, info):
            config = load_yaml(read_snapshot(stream, info).decode("utf-8-sig"), "资料库配置")
    except FileNotFoundError:
        return DEFAULT_PORT
    except (OSError, UnicodeError) as exc:
        raise AtlasError("无法读取资料库配置。请检查文件后重试。") from exc
    viewer = config.get("viewer", {})
    if not isinstance(viewer, dict):
        raise AtlasError("资料库配置的 viewer 应为属性对象。")
    port = viewer.get("port", DEFAULT_PORT)
    if type(port) is not int or not 1 <= port <= 65535:
        raise AtlasError("viewer.port 应为 1 到 65535 的整数。")
    return port


def serve(root, *, port=None, open_browser=False):
    """启动前台本机服务，直到用户停止。"""
    from atlas_service import register_instance

    root = checked(absolute(root))
    with create_server(root, port=viewer_port(root) if port is None else port) as server:
        try:
            check_interface(root)
        except (OSError, AtlasError) as exc:
            raise AtlasError(ENTRY_MISSING) from exc
        with register_instance(server):
            try:
                url = f"http://127.0.0.1:{server.server_address[1]}/"
                print(f"资料库入口 {url}\n按 Ctrl+C 停止。", file=sys.stderr, flush=True)
                if open_browser:
                    try:
                        opened = webbrowser.open(url, new=2)
                    except (OSError, webbrowser.Error):
                        opened = False
                    if not opened:
                        print("请在浏览器中手动打开入口地址。", file=sys.stderr, flush=True)
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
