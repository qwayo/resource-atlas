"""核对研究数据在 Markdown 与实际阅读解析后仍保持原意和边界。"""
from html.parser import HTMLParser
import json
from pathlib import Path
import sys
import unittest

from markdown_it import MarkdownIt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "resource-atlas" / "scripts"))
from atlas_markdown import render_report


class Nodes(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.tags = []
        self.text = []
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


class MarkdownReportTests(unittest.TestCase):
    def report(self, items=None, **extra):
        research = {"summary": "用于理解能力与依据。", "status": "complete", "items": items or [],
                    "sources": [{"id": "s1", "label": "原始依据", "location": "https://example.com/doc",
                                 "kind": "official-doc", "observed_at": "2026-11-15", "note": "支持能力说明"}], **extra}
        return render_report({"title": "资源档案", "types": ["Skill", "MCP"]}, research)

    def test_untrusted_prose_cannot_inject_markup_or_links(self):
        attack = '<img src=x onerror=alert(1)> [run](javascript:alert(1))\n# forged'
        report = render_report({"title": attack}, {"summary": attack, "items": [{"name": attack, "description": attack}]})
        tree = Nodes(MarkdownIt("js-default").render(report))
        self.assertFalse(any(tag in {"img", "script"} for tag, _ in tree.tags))
        self.assertFalse(any("onerror" in attrs or attrs.get("href", "").startswith("javascript:") for _, attrs in tree.tags))
        self.assertIn("<img src=x onerror=alert(1)>", "".join(tree.text))

    def test_prompt_whitespace_and_nested_fences_survive_reading(self):
        prompt = '  保留缩进\n```html\n<script>literal()</script>\n```\n\n尾行  '
        report = self.report([{"name": "提示词", "kind": "prompt", "summary": "说明", "prompt": prompt, "source_ids": ["s1"]}])
        fences = [t for t in MarkdownIt("js-default").parse(report) if t.type == "fence"]
        self.assertEqual(fences[0].content, prompt + "\n")
        self.assertNotIn("<script>", MarkdownIt("js-default").render(report))

    def test_tool_values_are_preserved_as_valid_json(self):
        inputs = {"required": ["query"], "schema": {"limit": 0, "enabled": False}}
        report = self.report([{"name": "search", "kind": "tool", "summary": "检索", "inputs": inputs, "outputs": False, "source_ids": ["s1"]}])
        blocks = [json.loads(t.content) for t in MarkdownIt("js-default").parse(report) if t.type == "fence" and t.info == "json"]
        self.assertEqual(blocks, [inputs, False])

    def test_directory_unknown_is_distinct_from_zero(self):
        report = self.report([
            {"name": "unknown/", "kind": "directory", "summary": "未测量", "size_bytes": None, "size_note": "仅有网址", "source_ids": ["s1"]},
            {"name": "empty/", "kind": "directory", "summary": "空目录", "size_bytes": 0, "source_ids": ["s1"]},
        ])
        text = "".join(Nodes(MarkdownIt("js-default").render(report)).text)
        self.assertIn("未知", text)
        self.assertIn("0 B", text)
        self.assertIn("仅有网址", text)
        # 来源关联和测量边界不会在换输出格式后丢掉。
        self.assertIn("来源 1", text)
        self.assertIn("不合计各行", text)

    def test_image_paths_models_and_unreferenced_assets(self):
        assets = [{"path": "assets/unknown--01.png", "model": "unknown", "origin": "author", "source": "https://example.com/picture"},
                  {"path": "assets/real-model--02.png", "model": "real-model", "origin": "user", "source": "用户提供"}]
        report = self.report([{"name": "效果", "kind": "image", "image": "assets/unknown--01.png", "source_ids": ["s1"]}], assets=assets)
        tree = Nodes(MarkdownIt("js-default").render(report))
        self.assertEqual([attrs["src"] for tag, attrs in tree.tags if tag == "img"], [a["path"] for a in assets])
        text = "".join(tree.text)
        self.assertIn("unknown", text)
        self.assertIn("real-model", text)
        self.assertIn("作者示例", text)
        self.assertIn("用户提供", text)
        for path in ("https://example.com/a.png", "assets/../a.png", "assets/%2e%2e/a.png", "assets/a.svg", "assets\\a.png"):
            with self.subTest(path=path):
                tree = Nodes(MarkdownIt("js-default").render(self.report([{"name": "图", "image": path}])))
                self.assertFalse(any(tag == "img" for tag, _ in tree.tags))

    def test_partial_research_and_evidence_remain_visible(self):
        report = self.report(status="partial", gaps=["缺少效果图"], limitations=["仅阅读文档，未实际运行"])
        text = "".join(Nodes(MarkdownIt("js-default").render(report)).text)
        for value in ("缺少效果图", "仅阅读文档，未实际运行", "2026-11-15", "支持能力说明"):
            self.assertIn(value, text)


if __name__ == "__main__":
    unittest.main()
