"""验证模板把不可信研究文字当数据，并保持计划范围和本地资产边界。"""
import json
from html.parser import HTMLParser
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "resource-atlas" / "scripts"))
from atlas_render import render_setup


class HtmlInspection(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.data_blocks = []
        self.current_data = None
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        self.tags.append((tag, dict(attributes)))
        if tag == "script" and dict(attributes).get("type") == "application/json":
            self.current_data = ""

    def handle_data(self, text):
        if self.current_data is not None:
            self.current_data += text

    def handle_endtag(self, tag):
        if tag == "script" and self.current_data is not None:
            self.data_blocks.append(json.loads(self.current_data))
            self.current_data = None


class RenderTests(unittest.TestCase):
    def test_input_cannot_create_html_or_script_nodes(self):
        attack = '</script><script>window.ATLAS_ATTACK=true</script><img src=x onerror=alert(1)>'
        plan = {"summary": attack, "library": attack, "operations": [{"action": "write", "path": attack, "reason": attack}]}
        actual = HtmlInspection(render_setup(plan))
        baseline = HtmlInspection(render_setup({}))
        self.assertEqual(sum(tag == "script" for tag, _ in actual.tags), sum(tag == "script" for tag, _ in baseline.tags))
        self.assertFalse(any("onerror" in attrs for _, attrs in actual.tags))
        self.assertEqual(actual.data_blocks[0]["summary"], attack)
        self.assertEqual(actual.data_blocks[0]["operations"][0]["path"], attack)

    def test_setup_preserves_all_operations_and_unknown_fields(self):
        plan = {"plan_id": "reviewed-id", "kind": "init", "library": "E:/library",
                "operations": [{"action": "write", "path": f"领域/{i}/brief.md", "reason": "收录"} for i in range(1200)],
                "extra_evidence": {"original": "preserve"}}
        inspection = HtmlInspection(render_setup(plan))
        payload = inspection.data_blocks[0]
        self.assertEqual(len(payload["operations"]), 1200)
        self.assertEqual(payload["plan_id"], "reviewed-id")
        self.assertIn("extra_evidence", payload["extra"])
        self.assertFalse(any(tag == "form" for tag, _ in inspection.tags))

    def test_setup_remains_self_contained_and_preserves_plan_values(self):
        plan = {
            "summary": "__ATLAS_SHARED_JS__ / __ATLAS_TITLE__",
            "current": {"可读取的资源简报": 0, "现有顶层目录": []},
            "operations": [{"action": "copy", "path": "original/原件.md", "source": "E:/原件.md", "verbose": False}],
            "config": {"port": 0, "obsidian_vault": None, "auto_commit": False},
        }
        inspection = HtmlInspection(render_setup(plan))
        self.assertTrue(any(tag == "style" for tag, _ in inspection.tags))
        self.assertFalse(any(tag == "script" and "src" in attrs or tag == "link" and "href" in attrs
                             for tag, attrs in inspection.tags))
        payload = inspection.data_blocks[0]
        self.assertEqual(payload["summary"], plan["summary"])
        self.assertEqual(payload["current"], plan["current"])
        self.assertEqual(payload["operations"][0]["details"], {"source": "E:/原件.md", "verbose": False})
        self.assertEqual(payload["config"], plan["config"])
        self.assertIsNone(payload["plan_id"])

if __name__ == "__main__":
    unittest.main()
