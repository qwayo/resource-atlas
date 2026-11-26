"""用最新资料目录按关键词相关性定位在库资源。"""

from collections import Counter
from dataclasses import dataclass
from math import log
import json
import os
import re
import unicodedata

from atlas_fs import AtlasError, CATALOG_PATH, absolute, checked, path_key
from atlas_server import file_stamp, open_regular, parse_catalog, read_snapshot


MAX_QUERY_LENGTH = 250
MAX_LIMIT = 50
MAX_BRIEF_BYTES = 16 * 1024
HAN = r"\u3400-\u9fff"
WORDS = re.compile(rf"[{HAN}]+|[^\W_{HAN}]+")
FILLER = re.compile(
    r"请帮我|帮我|我想要|我想找|我想让|我想|有没有|有什么|可不可以|能不能|哪里有|想找|推荐|"
    r"找找|查找|找出|找一下|看看|适合|用来|用于|能够|可以|能做|那种|类似于|转成|转为|并做|"
    r"中的|的(?:资源|工具|项目|方案|功能|资料)|[把并或]"
)
COMMON_WORDS = frozenset({"a", "an", "and", "can", "do", "find", "for", "i", "in", "of", "or", "the", "to", "with",
                          "资源", "工具", "项目", "功能", "方案", "相关"})
FIELDS = (
    ("title", "标题", 3.5), ("tags", "标签", 2.5), ("summary", "摘要", 2.2),
    ("path", "路径", 1.6), ("domain", "领域", 1.0), ("types", "类型", 1.0),
)


def normalize(text):
    if isinstance(text, list):
        text = " ".join(value for value in text if isinstance(value, str))
    if not isinstance(text, str):
        return ""
    words = re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", text).casefold())
    return words.strip()


def query_terms(query):
    phrase = normalize(query)
    terms = {}
    words = WORDS.findall(FILLER.sub(" ", phrase))
    for word in words:
        if re.fullmatch(rf"[{HAN}]+", word):
            for width in range(2, min(5, len(word)) + 1):
                for index in range(len(word) - width + 1):
                    terms[word[index:index + width]] = 0.55 * (width - 1)
            if 6 <= len(word) <= 14:
                terms[word] = 2.75
        elif len(word) > 1:
            terms[word] = 1.6
    for word in terms.keys() & COMMON_WORDS:
        terms[word] *= 0.2
    if not terms and phrase:
        terms[phrase] = 1.0
    concepts = tuple(dict.fromkeys(word for word in words if len(word) > 1 and word not in COMMON_WORDS))
    return phrase, terms, concepts


def matches(text, query, terms, label, weight):
    words = set(WORDS.findall(text))
    hits = {}
    for term in terms:
        present = term in words if term.isascii() else term in text
        if present:
            hits[term] = (label, weight)
    if query and (query in text if re.search(rf"[{HAN}]", query) else f" {query} " in f" {text} "):
        hits[query] = (label, weight * 2.6)
    return hits


def add_matches(target, added):
    for term, match in added.items():
        if term not in target or target[term][1] < match[1]:
            target[term] = match


@dataclass
class Candidate:
    entry: dict
    hits: dict
    score: float = 0.0

    def rank(self, weights, concepts):
        evidence = sum(weights[term] * weight for term, (_, weight) in self.hits.items())
        coverage = sum(any(term == concept if term.isascii() else term in concept for term in self.hits)
                       for concept in concepts)
        self.score = evidence * (1 + 0.3 * max(0, coverage - 1))

    def order(self):
        return -self.score, path_key(self.entry["path"])


def read_brief(path):
    """只读已登记简报的首段，丢弃属性区与 Markdown 链接地址。"""
    with open_regular(path) as (stream, info):
        data = stream.read(MAX_BRIEF_BYTES)
        if file_stamp(os.fstat(stream.fileno())) != file_stamp(info):
            raise AtlasError("简报正在更新")
    text = data.decode("utf-8-sig", errors="ignore").replace("\r\n", "\n")
    if text.startswith("---\n"):
        _, delimiter, text = text[4:].partition("\n---\n")
        if not delimiter:
            return ""
    text = re.sub(r"<!--.*?(?:-->|\Z)|https?://[^\s)>]+", " ", text, flags=re.DOTALL)
    return normalize(text)


def reason(hits, weights):
    ranked = sorted(hits, key=lambda term: (-weights[term] * hits[term][1], -len(term), term))
    selected = []
    for term in ranked:
        if not any(repeated_evidence(term, existing, hits) for existing in selected):
            selected.append(term)
        if len(selected) == 4:
            break
    fields = {}
    for term in selected:
        fields.setdefault(hits[term][0], []).append(f"「{term}」")
    return "，".join(f"{label}匹配{'、'.join(terms)}" for label, terms in fields.items())


def repeated_evidence(term, existing, hits):
    if term in existing or existing in term:
        return True
    if hits[term][0] != hits[existing][0]:
        return False
    return any(term.endswith(existing[:length]) or existing.endswith(term[:length])
               for length in range(2, min(len(term), len(existing))))


def search(root, query, *, limit=10):
    root = checked(absolute(root))
    query = query.strip()
    if not query or len(query) > MAX_QUERY_LENGTH:
        raise AtlasError(f"查询需要 1 到 {MAX_QUERY_LENGTH} 个字符。")
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise AtlasError(f"返回条数需要 1 到 {MAX_LIMIT} 之间的整数。")
    phrase, terms, concepts = query_terms(query)
    if not terms:
        raise AtlasError("查询需要填写资源名称或用途关键词。")
    try:
        with open_regular(root / CATALOG_PATH) as (stream, info):
            catalog = parse_catalog(read_snapshot(stream, info))
        entries = json.loads(catalog.payload.decode("utf-8-sig"))["resources"]
    except (AtlasError, OSError, UnicodeError, ValueError, RecursionError) as exc:
        raise AtlasError("无法读取资料目录，请检查入口同步状态。", path=CATALOG_PATH) from exc

    candidates = []
    frequencies = Counter()
    for entry in entries:
        hits = {}
        for key, label, weight in FIELDS:
            add_matches(hits, matches(normalize(entry.get(key)), phrase, terms, label, weight))
        if hits:
            candidates.append(Candidate(entry, hits))
            frequencies.update(hits.keys())

    strengths = {**terms, phrase: max(terms.get(phrase, 0.0), 1.6)}
    weights = {term: strength * (1 + log((1 + len(entries)) / (1 + frequencies[term])))
               for term, strength in strengths.items()}
    for candidate in candidates:
        candidate.rank(weights, concepts)
    candidates.sort(key=Candidate.order)
    verified = []
    candidate_limit = max(24, limit * 2)
    for candidate in candidates:
        document = candidate.entry["documents"]["brief"]
        try:
            brief = read_brief(root / document)
        except (AtlasError, OSError):
            continue
        add_matches(candidate.hits, matches(brief, phrase, terms, "简报", 0.65))
        candidate.rank(weights, concepts)
        verified.append(candidate)
        if len(verified) == candidate_limit:
            break

    items = []
    for candidate in sorted(verified, key=Candidate.order)[:limit]:
        entry = candidate.entry
        items.append({"id": entry["id"], "title": entry.get("title") or entry["path"],
                      "path": entry["path"], "brief": entry["documents"]["brief"],
                      "summary": entry.get("summary", ""), "reason": reason(candidate.hits, weights)})
    return {"status": "ok", "library": str(root), "query": query, "limit": limit, "results": items}
