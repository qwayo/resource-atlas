"""在隔离资料库验证检索范围、相关性和本机服务启停。"""

from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4


PROJECT = Path(__file__).resolve().parents[1] / "skills" / "resource-atlas"
sys.path.insert(0, str(PROJECT / "scripts"))

from atlas_catalog import render_launcher
from atlas_fs import AtlasError, CATALOG_PATH, PORTAL_ASSETS
from atlas_search import search
from atlas_server import create_server
from atlas_service import CHALLENGE, PROOF, STOP_PATH, open_library, register_instance, runtime_path, stop


class SearchAndServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_root = Path(os.environ["ATLAS_TEST_ROOT"]).resolve() / f"search-service-{uuid4().hex[:10]}"

    def setUp(self):
        self.work = self.run_root / self._testMethodName
        self.library = self.work / "资料库"
        self.library.mkdir(parents=True)

    def write(self, root, file, text):
        path = root / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def record(self, name, title, summary="", *, tags=(), brief=True, body=""):
        folder = f"软件开发/{name}"
        document = f"{folder}/brief.md"
        if brief:
            self.write(self.library, document, f"---\ntitle: {title}\n---\n{body}\n")
        return {"id": name, "path": folder, "title": title, "summary": summary, "tags": list(tags),
                "domain": "软件开发", "types": ["CLI"], "documents": {"brief": document}}

    def catalog(self, root, rows):
        return self.write(root, CATALOG_PATH, json.dumps({"schema_version": 1, "resources": rows}, ensure_ascii=False))

    def write_portal(self, root):
        self.catalog(root, [])
        for name, relative in PORTAL_ASSETS.items():
            text = (PROJECT / "assets/portal" / name).read_text(encoding="utf-8")
            self.write(root, relative, text)

    def test_search_prioritizes_related_matches_and_caps_results(self):
        rows = [
            self.record("unrelated", "其他用途", "普通命令行应用"),
            self.record("exact", "Playwright 截图", "自动化浏览器并生成截图", tags=["浏览器自动化"]),
            self.record("stale", "Playwright 截图", "浏览器自动化 截图 Playwright", brief=False),
        ]
        rows.extend(self.record(f"example-{index}", f"浏览器集成示例 {index}", "Playwright 自动化浏览器")
                    for index in range(15))
        self.record("unlisted", "Playwright 截图", "浏览器自动化 截图 Playwright")
        self.write(self.library, ".atlas/trash/hidden/brief.md", "浏览器自动化 截图 Playwright")
        self.catalog(self.library, rows)

        result = search(self.library, "有没有做浏览器自动化和截图的 Playwright 工具")
        self.assertEqual((result["limit"], len(result["results"])), (10, 10))
        first = result["results"][0]
        self.assertEqual((first["id"], first["path"], first["brief"]),
                         ("exact", "软件开发/exact", "软件开发/exact/brief.md"))
        self.assertIn("标题匹配", first["reason"])
        self.assertIn("playwright", first["reason"])
        self.assertTrue({"unrelated", "stale", "unlisted"}.isdisjoint(row["id"] for row in result["results"]))
        self.assertEqual(search(self.library, "zzzz-nonexistent")["results"], [])
        with self.assertRaises(AtlasError):
            search(self.library, "Playwright", limit=0)

    def test_search_reads_only_candidate_brief_content(self):
        records = [self.record("both", "版本管理工具甲", body="可以追踪合并冲突。"),
                   self.record("basic", "版本管理工具乙", body="短文" + ("甲" * 16_384) + "追踪合并冲突")]
        self.catalog(self.library, records)
        self.write(self.library, "软件开发/basic/report.md", "追踪合并冲突")
        self.write(self.library, "软件开发/basic/original/外部.md", "追踪合并冲突")
        result = search(self.library, "版本管理 合并冲突", limit=2)["results"]
        self.assertEqual([row["id"] for row in result], ["both", "basic"])
        self.assertIn("简报匹配", result[0]["reason"])
        self.assertNotIn("简报匹配", result[1]["reason"])

    def test_detached_service_reuses_library_and_verifies_stop_target(self):
        second = self.work / "其他库"
        self.write_portal(self.library)
        self.write_portal(second)
        env = patch.dict(os.environ, {"RESOURCE_ATLAS_RUNTIME": str(self.work / "service-runtime")})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(stop, second)
        self.addCleanup(stop, self.library)
        with patch("atlas_service.webbrowser.open", return_value=True):
            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [executor.submit(open_library, self.library, 0) for _ in range(2)]
                opened, reopened = [future.result(timeout=20) for future in futures]
            other = open_library(second, 0)
        self.assertEqual(opened["url"], reopened["url"])
        self.assertEqual({opened["reused"], reopened["reused"]}, {False, True})
        self.assertNotEqual(opened["url"], other["url"])
        port = urlsplit(opened["url"]).port
        connection = HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            connection.request("POST", STOP_PATH, headers={"Origin": f"http://127.0.0.1:{port}",
                               CHALLENGE: "a" * 32, PROOF: "b" * 64})
            self.assertEqual(connection.getresponse().status, 403)
        finally:
            connection.close()

        self.assertEqual(stop(self.library)["status"], "stopped")
        self.assertEqual(stop(self.library)["status"], "not_running")
        state_file = runtime_path(self.library).with_suffix(".json")
        stale = json.loads(state_file.read_text(encoding="utf-8"))
        stale["port"] = urlsplit(other["url"]).port
        state_file.write_text(json.dumps(stale), encoding="utf-8")
        self.assertEqual(stop(self.library)["status"], "not_running")
        with patch("atlas_service.webbrowser.open", return_value=True):
            active = open_library(second, 0)
        self.assertEqual((active["url"], active["reused"]), (other["url"], True))

    def test_both_library_launchers_use_their_current_directory(self):
        skill = self.work / "技能 & 路径"
        self.write(skill, "scripts/atlas.py", "import json, sys\nprint(json.dumps(sys.argv[1:]))\n")
        for file, stop_service, expected in (("start-atlas.py", False, ["serve", "--library", str(self.library), "--open"]),
                                              ("stop-atlas.py", True, ["stop", "--library", str(self.library)])):
            with self.subTest(file=file):
                script = self.write(self.library, file, render_launcher(skill, stop=stop_service))
                completed = subprocess.run([sys.executable, str(script)], cwd=self.work, capture_output=True,
                                           text=True, encoding="utf-8", check=True)
                self.assertEqual(json.loads(completed.stdout), expected)

    def test_stop_waits_for_an_active_portal_write(self):
        self.write_portal(self.library)
        server = create_server(self.library)
        ready = Event()

        def serve_registered():
            with register_instance(server):
                ready.set()
                try:
                    server.serve_forever(poll_interval=0.01)
                finally:
                    server.server_close()

        with patch.dict(os.environ, {"RESOURCE_ATLAS_RUNTIME": str(self.work / "service-runtime")}):
            thread = Thread(target=serve_registered, daemon=True)
            thread.start()
            try:
                self.assertTrue(ready.wait(timeout=3))
                with server.write_lock, patch("atlas_service.STOP_TIMEOUT", 0.15):
                    self.assertEqual(stop(self.library)["status"], "stopping")
                    self.assertTrue(thread.is_alive())
                    with self.assertRaisesRegex(AtlasError, "正在停止"):
                        open_library(self.library, 0)
                thread.join(timeout=3)
                self.assertFalse(thread.is_alive())
            finally:
                if thread.is_alive() and ready.is_set():
                    server.shutdown()
                    thread.join(timeout=3)
                server.server_close()

    def test_cli_opens_searches_and_stops_using_library_launchers(self):
        self.write_portal(self.library)
        self.catalog(self.library, [self.record("find", "Atlas 查询测试", "服务启动与关闭后的索引检索")])
        start_launcher = self.write(self.library, "start-atlas.py", render_launcher(PROJECT))
        stop_launcher = self.write(self.library, "stop-atlas.py", render_launcher(PROJECT, stop=True))
        browser = self.write(self.work, "浏览器.py", "import sys\nfrom pathlib import Path\n"
                             "Path(__file__).with_suffix('.url').write_text(sys.argv[1], encoding='utf-8')\n")
        settings = {"RESOURCE_ATLAS_RUNTIME": str(self.work / "service-runtime"),
                    "BROWSER": f'"{sys.executable}" "{browser}" %s', "RESOURCE_ATLAS_SKILL": str(PROJECT)}
        env = patch.dict(os.environ, settings)
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(stop, self.library)

        def cli(*args):
            result = subprocess.run([sys.executable, "-X", "utf8", *map(str, args)], cwd=self.work, timeout=20,
                                    capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)

        main_script = PROJECT / "scripts/atlas.py"
        started = cli(main_script, "serve", "--library", self.library, "--port", 0, "--open")
        self.assertEqual((started["status"], started["reused"], started["browser_opened"]), ("running", False, True))
        self.assertEqual(browser.with_suffix(".url").read_text(encoding="utf-8"), started["url"])
        connection = HTTPConnection("127.0.0.1", urlsplit(started["url"]).port, timeout=3)
        try:
            connection.request("GET", "/")
            page = connection.getresponse()
            self.assertEqual(page.status, 200)
            self.assertIn(b"Resource Atlas", page.read())
        finally:
            connection.close()
        reopened = cli(start_launcher)
        self.assertEqual((reopened["url"], reopened["reused"]), (started["url"], True))
        self.assertEqual(cli(stop_launcher)["status"], "stopped")
        self.assertEqual(cli(main_script, "stop", "--library", self.library)["status"], "not_running")
        result = cli(main_script, "search", "--library", self.library, "Atlas 查询", "--limit", 3)
        self.assertEqual((result["limit"], result["results"][0]["id"]), (3, "find"))


if __name__ == "__main__":
    unittest.main()
