"""读取简报属性并验证研究资料，生成受管理的 Markdown。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from html import escape
import re
from urllib.parse import quote, urlsplit, urlunsplit

import yaml

from atlas_fs import AtlasError, REPORT, checked, component, digest, file_state, path_key, relative


START = "<!-- atlas:generated:start -->"
END = "<!-- atlas:generated:end -->"
PROMPT_GAP = "缺少已保存的提示词效果图"
SOURCE_GAP = "条目缺少直接依据"
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp", ".ico"})
VIDEO_SUFFIXES = frozenset({".mp4", ".m4v", ".mov", ".mkv", ".avi", ".webm", ".wmv", ".mpeg",
                           ".mpg", ".flv", ".3gp", ".vob", ".m2ts", ".ogv"})
_HEADER = re.compile(r"\A(?:\ufeff)?---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.M | re.S)
_MARKER = re.compile(rf"^(?:{re.escape(START)}|{re.escape(END)})\r?$", re.M)


class AtlasLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise AtlasError("配置或简报属性不能使用 YAML 别名")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise AtlasError("YAML 属性名必须是字符串")
            if key in result:
                raise AtlasError(f"YAML 包含重复字段 {key}")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


AtlasLoader.add_constructor("tag:yaml.org,2002:timestamp", lambda loader, node: loader.construct_scalar(node))


def read_utf8(path, expected=None):
    try:
        raw = checked(path).read_bytes()
        if expected is not None and file_state(raw) != expected:
            raise AtlasError(f"读取时文件已变化 {path}")
        return raw.decode("utf-8")
    except UnicodeError as exc:
        raise AtlasError(f"文件需使用 UTF-8 {path}") from exc


def load_yaml(text, label):
    try:
        data = yaml.load(text, Loader=AtlasLoader)
        if not isinstance(data, dict):
            raise AtlasError("顶层应为属性对象")
        digest(data)
        return data
    except (yaml.YAMLError, ValueError, TypeError, AtlasError) as exc:
        raise AtlasError(f"无法读取 {label}：{exc}") from exc


def dump_yaml(data):
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def require_text(value, label):
    if not is_text(value):
        raise AtlasError(f"{label} 必须是非空文本")
    return value


def text_array(value, label):
    if not isinstance(value, list) or not all(is_text(item) for item in value):
        raise AtlasError(f"{label} 必须是文本列表")
    return value


def object_array(value, label):
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise AtlasError(f"{label} 必须是对象列表")
    return value


def schema_one(data, label):
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise AtlasError(f"{label} 的 schema_version 应为 1")


def check_date(value, label):
    if not is_text(value) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise AtlasError(f"{label} 应使用 YYYY-MM-DD 日期")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise AtlasError(f"{label} 日期无效 {value}") from exc


def validate_metadata(data):
    schema_one(data, "简报属性")
    identifier = require_text(data.get("id"), "简报 id")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", identifier):
        raise AtlasError("简报 id 应使用字母、数字、连字符或下划线")
    require_text(data.get("title"), "简报 title")
    component(require_text(data.get("domain"), "简报 domain"))
    types = text_array(data.get("types"), "简报 types")
    if not types or len(set(map(path_key, types))) != len(types):
        raise AtlasError("简报 types 应包含至少一个去重后的类型")
    require_text(data.get("source"), "简报 source")
    if type(data.get("fav")) is not bool:
        raise AtlasError("简报 fav 应为布尔值 true 或 false")
    text_array(data.get("tags"), "简报 tags")
    check_date(data.get("created"), "简报 created")
    return data


@dataclass
class Brief:
    text: str
    metadata: dict
    header_end: int
    managed: tuple[int, int] | None
    newline: str

    @property
    def body(self):
        return self.text[self.header_end:]

    @property
    def generated(self):
        return self.text[slice(*self.managed)] if self.managed else None

    @property
    def user_text(self):
        if not self.managed:
            return self.body
        start, end = self.managed
        return self.text[self.header_end:start] + self.text[end:]

    def replace_generated(self, text):
        if not self.managed:
            raise AtlasError("简报缺少可确认的生成区边界")
        start, end = self.managed
        return self.text[:start] + text.replace("\n", self.newline) + self.text[end:]


def parse_brief(text, label="brief.md", *, validate=True):
    match = _HEADER.match(text)
    if not match:
        raise AtlasError(f"缺少 YAML frontmatter {label}")
    meta = load_yaml(match[1], f"{label} 的属性")
    if validate:
        validate_metadata(meta)
    markers = list(_MARKER.finditer(text, match.end()))
    newline = "\r\n" if "\r\n" in text[:match.end()] else "\n"
    if not markers:
        region = None
    elif (len(markers) == 2 and markers[0][0].rstrip("\r") == START
          and markers[1][0].rstrip("\r") == END):
        start = markers[0].end() + 1
        end = markers[1].start()
        region = (start, end)
        newline = "\r\n" if markers[0][0].endswith("\r") else "\n"
    else:
        raise AtlasError(f"生成区边界重复或缺失 {label}")
    return Brief(text, meta, match.end(), region, newline)


def primary_identity(source):
    value = source.strip()
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return ("source", value)
    if parsed.scheme.lower() in {"http", "https"} and hostname and not parsed.username:
        scheme = parsed.scheme.lower()
        host = hostname.lower()
        path = parsed.path or "/"
        if host in {"github.com", "www.github.com"} and not parsed.query and not parsed.fragment:
            parts = path.strip("/").split("/")
            if len(parts) == 2 and all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in parts):
                owner, repo = parts
                return ("github", f"{owner.lower()}/{repo.lower().removesuffix('.git')}")
        netloc = f"[{host}]" if ":" in host else host
        if port and (scheme, port) not in {("https", 443), ("http", 80)}:
            netloc += f":{port}"
        return ("url", urlunsplit((scheme, netloc, path, parsed.query, parsed.fragment)))
    if re.match(r"^(?:[A-Za-z]:[/\\]|\\\\)", value):
        return ("local", path_key(value.replace("\\", "/")))
    return ("source", value)


def reject_video(value):
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().removeprefix("www.")
    except ValueError:
        return
    path = parsed.path if parsed.scheme in {"http", "https"} else value
    is_video_path = any(path.lower().endswith(suffix) for suffix in VIDEO_SUFFIXES)
    video_links = {
        "bilibili.com": ("/video/", "/bangumi/"), "m.bilibili.com": ("/video/", "/bangumi/"),
        "youtube.com": ("/watch", "/shorts/", "/live/", "/embed/"),
        "m.youtube.com": ("/watch", "/shorts/", "/live/", "/embed/"),
        "tiktok.com": ("/@", "/v/"), "vimeo.com": ("/",),
        "youtu.be": ("/",), "b23.tv": ("/",),
    }
    if is_video_path or parsed.path.startswith(video_links.get(host, ())):
        raise AtlasError(f"首版不收录视频 {value}")


def image_model_token(model):
    token = re.sub(r"[^\w]+|_+", "-", path_key(model)).strip("-")
    return token or "unknown"


def image_valid(path):
    with checked(path).open("rb") as stream:
        header = stream.read(32)
    checks = {
        ".png": header.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": header.startswith(b"\xff\xd8\xff"),
        ".jpeg": header.startswith(b"\xff\xd8\xff"),
        ".gif": header.startswith((b"GIF87a", b"GIF89a")),
        ".webp": header[:4] == b"RIFF" and header[8:12] == b"WEBP",
        ".avif": header[4:8] == b"ftyp" and header[8:12] in {b"avif", b"avis"},
        ".bmp": header.startswith(b"BM"),
        ".ico": header.startswith(b"\x00\x00\x01\x00"),
    }
    return checks.get(path.suffix.lower(), False)


def validate_asset(asset):
    path = relative(asset.get("path"))
    if len(path.parts) != 2 or path.parts[0] != "assets" or path.suffix.lower() not in IMAGE_SUFFIXES:
        raise AtlasError(f"图片应是 assets/ 内的有效相对路径 {path}")
    model = require_text(asset.get("model"), f"{path} 的 model")
    name = image_model_token(path.stem)
    token = image_model_token(model)
    if f"-{token}-" not in f"-{name}-" or (token == "unknown" and model != "unknown"):
        raise AtlasError(f"图片文件名应包含实际模型或 unknown {path}")
    if asset.get("origin") not in {"author", "user", "generated"}:
        raise AtlasError(f"图片 origin 应为 author、user 或 generated {path}")
    require_text(asset.get("source"), f"{path} 的 source")
    return path.as_posix()


def validate_research(data):
    schema_one(data, "研究记录")
    require_text(data.get("summary"), "研究 summary")
    if data.get("status") not in {"complete", "partial"}:
        raise AtlasError("研究 status 应为 complete 或 partial")
    if "analogy" in data and not isinstance(data["analogy"], str):
        raise AtlasError("研究 analogy 应为文本")
    if "prompt_kind" in data and data["prompt_kind"] not in {"image", "text", "other"}:
        raise AtlasError("研究 prompt_kind 应为 image、text 或 other")
    for key in ("use_when", "prerequisites", "limitations", "gaps"):
        text_array(data.get(key, []), f"研究 {key}")
    sources = object_array(data.get("sources"), "研究 sources")
    if not sources:
        raise AtlasError("研究至少需记录一个可追溯来源")
    source_ids = set()
    for source in sources:
        identifier = require_text(source.get("id"), "来源 id")
        if identifier in source_ids:
            raise AtlasError(f"来源 id 重复 {identifier}")
        source_ids.add(identifier)
        for key in ("label", "location", "kind"):
            require_text(source.get(key), f"来源 {identifier} 的 {key}")
        check_date(source.get("observed_at"), f"来源 {identifier} 的 observed_at")
        if "note" in source and not isinstance(source["note"], str):
            raise AtlasError(f"来源 {identifier} 的 note 应为文本")
    assets = object_array(data.get("assets", []), "研究 assets")
    asset_paths = set()
    normalized_assets = set()
    for asset in assets:
        name = validate_asset(asset)
        normalized = path_key(name)
        if normalized in normalized_assets:
            raise AtlasError(f"图片记录重复 {name}")
        normalized_assets.add(normalized)
        asset_paths.add(name)
    items = object_array(data.get("items", []), "研究 items")
    item_ids = set()
    for item in items:
        identifier = require_text(item.get("id"), "研究条目 id")
        if identifier in item_ids:
            raise AtlasError(f"研究条目 id 重复 {identifier}")
        item_ids.add(identifier)
        for key in ("name", "kind", "summary"):
            require_text(item.get(key), f"条目 {identifier} 的 {key}")
        for key in ("description", "use_when", "size_note", "prompt"):
            if key in item and not isinstance(item[key], str):
                raise AtlasError(f"条目 {identifier} 的 {key} 应为文本")
        references = text_array(item.get("source_ids", []), f"条目 {identifier} 的 source_ids")
        if not references and data["status"] == "complete":
            raise AtlasError(f"完整研究的条目应指出直接依据 {identifier}")
        missing = sorted(set(references) - source_ids)
        if missing:
            raise AtlasError(f"条目 {identifier} 引用了未记录的来源", source_ids=missing)
        size = item.get("size_bytes")
        if size is not None and (type(size) is not int or size < 0):
            raise AtlasError(f"条目 {identifier} 的 size_bytes 应为非负整数字节或 null")
        if "image" in item and (not is_text(item["image"]) or item["image"] not in asset_paths):
            raise AtlasError(f"条目 {identifier} 引用了未记录的本地图片", image=item["image"])
    return data


def is_prompt(metadata, research):
    return research.get("prompt_kind") == "image" or bool(
        {"生图提示词", "image prompt", "image-prompt"} & {kind.casefold() for kind in metadata["types"]})


def prepare_research(draft, assets, metadata):
    if not isinstance(draft, dict):
        raise AtlasError("草稿 research 应为对象")
    research = {"schema_version": 1, **draft, "assets": assets}
    for key in {"metadata", "resource", "title", "domain", "types", "fav", "tags", "created", "source"}:
        research.pop(key, None)
    gaps = text_array(research.get("gaps", []), "研究 gaps")
    gaps = [gap for gap in gaps if gap != PROMPT_GAP and not gap.startswith(SOURCE_GAP + "：")]
    if is_prompt(metadata, research) and not assets:
        gaps.append(PROMPT_GAP)
    for item in object_array(research.get("items", []), "研究 items"):
        if not item.get("source_ids"):
            gaps.append(f"{SOURCE_GAP}：{require_text(item.get('id'), '研究条目 id')}")
    if gaps:
        research["gaps"] = gaps
        research["status"] = "partial"
    else:
        research.pop("gaps", None)
        research.setdefault("status", "complete")
    return validate_research(research)


def md(text):
    line = " ".join(str(text).split())
    safe = escape(line, quote=False)
    return re.sub(r"([\\`*_{}\[\]()#+!|~$-])", r"\\\1", safe)


def md_link(label, local_href):
    return f"[{md(label)}]({quote(local_href, safe='/.-_~')})"


def safe_http(source):
    if not source or any(ord(char) <= 32 for char in source):
        return None
    try:
        link = urlsplit(source)
        if link.scheme in {"https", "http"} and link.hostname and not link.username and "\\" not in source:
            return quote(source, safe=":/?&=+#@%.,-_~;[]")
    except ValueError:
        return None
    return None


def brief_generated(metadata, research, mode, *, has_original=False, has_assets=False):
    rows = ["", "## 简报", "", md(research["summary"])]
    if research.get("analogy"):
        rows += ["", "### 类比", "", md(research["analogy"])]
    groups = [("何时使用", "use_when"), ("使用前提", "prerequisites"), ("已知局限", "limitations"),
              ("待补资料", "gaps")]
    for label, key in groups:
        if research.get(key):
            rows += ["", f"### {label}", "", *(f"- {md(item)}" for item in research[key])]
    if research["status"] == "partial" and not research.get("gaps"):
        rows += ["", "### 待补资料", "", "本次研究仍有待补内容。"]
    rows += ["", "## 来源", ""]
    for source in research["sources"]:
        location = source["location"]
        href = safe_http(location)
        label = md(source["label"])
        locator = f"[{label}]({href})" if href else f"{label} · {md(location)}"
        note = f" · {md(source['note'])}" if source.get("note") else ""
        rows.append(f"- {locator} · {source['observed_at']}{note}")
    links = []
    if mode == "full":
        links += [md_link("研究报告", REPORT), md_link("研究记录", "research.json")]
    if has_original:
        links.append(md_link("原始内容和位置记录", "original/intake.json"))
    if has_assets:
        links.append(md_link("本地图片", "assets/"))
    if links:
        rows += ["", "## 档案", "", *(f"- {link}" for link in links)]
    return "\n".join(rows) + "\n"


def new_brief(metadata, generated, previous=None):
    header = f"---\n{dump_yaml(metadata)}---\n"
    if previous and previous.metadata == metadata:
        header = previous.text[:previous.header_end]
        if previous.managed:
            return previous.replace_generated(generated)
    elif previous:
        header = header.replace("\n", previous.newline)
    if previous and previous.managed:
        updated = previous.replace_generated(generated)
        return header + updated[previous.header_end:]
    if previous and previous.body.strip():
        body = previous.body
        separator = "" if body.endswith(previous.newline * 2) else previous.newline * (1 if body.endswith(previous.newline) else 2)
        block = f"{START}\n{generated}{END}\n".replace("\n", previous.newline)
        return header + body + separator + block
    return header + f"\n# {md(metadata['title'])}\n\n{START}\n{generated}{END}\n"
