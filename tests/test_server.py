"""在隔离目录中验证入口的 HTTP 路由、读取范围与 Markdown。"""

import base64
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from threading import Event, Thread
import unittest
from unittest.mock import patch
from urllib.parse import quote, urlencode
from uuid import uuid4

import yaml


PROJECT = Path(__file__).resolve().parents[1] / "skills" / "resource-atlas"
sys.path.insert(0, str(PROJECT / "scripts"))

from atlas_fs import AtlasError, PORTAL_ASSETS
from atlas_server import create_server, viewer_port
from test_atlas import AtlasTestSupport, frontmatter


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+r1ioAAAAASUVORK5CYII=")


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        location = os.environ.get("ATLAS_TEST_ROOT")
        if not location:
            raise RuntimeError("请将 ATLAS_TEST_ROOT 设置为隔离任务目录")
        cls.run_root = Path(location).resolve() / ("portal-" + uuid4().hex[:10])
        cls.run_root.mkdir(parents=True)

    def setUp(self):
        self.work = self.run_root / self._testMethodName
        self.library = self.work / "资料库"
        self.folder = "技术 资料/读者 一"
        self.second = "笔记/关联"
        self.brief = f"{self.folder}/brief.md"
        self.report = f"{self.folder}/report.md"
        self.image = f"{self.folder}/assets/示例 图.png"
        self.write(self.brief, b"---\ntitle: Test\n---\n\n# Test\n\n## Summary\n")
        self.write(self.report, "# 读者一\n\n初始报告。\n".encode())
        self.write(f"{self.second}/brief.md", "# 关联\n\n## 细节\n".encode())
        self.write(self.image, PNG)
        self.write(f"{self.folder}/research.json", b'{"private":"structured research"}')
        self.write(f"{self.folder}/original/原文.md", "摄入文件".encode())
        self.write(f"{self.folder}/assets/.Git/pixel.png", PNG)
        self.write(f"{self.folder}/assets/.atlas/pixel.png", PNG)
        self.write(f"{self.folder}/assets/.obsidian/pixel.png", PNG)
        self.write(f"{self.folder}/assets/disguised.png", b"<svg></svg>")
        self.write(f"{self.folder}/assets/raw.svg", b"<svg></svg>")
        self.write("未登记/资源/brief.md", "未登记文件".encode())
        self.write("未登记/资源/assets/pixel.png", PNG)
        self.write(".atlas/config.yaml", b"viewer: {port: 9402}")
        self.write(".atlas/state.json", b"private state")
        self.write(".git/config", b"private git settings")
        for name, target in PORTAL_ASSETS.items():
            self.write(target, (PROJECT / "assets" / "portal" / name).read_bytes())

        self.catalog = {
            "schema_version": 1,
            "name": "入口测试库",
            "generated_at": "2026-11-15T00:00:00Z",
            "revision": "fixture",
            "domains": ["技术 资料", "笔记"],
            "types": ["CLI", "文章"],
            "obsidian": {"vaultName": None},
            "page_size": 50,
            "resources": [
                self.record("reader", self.folder, "读者一", "CLI", report=True),
                self.record("notes", self.second, "关联", "文章", report=False),
            ],
        }
        self.write_catalog()
        self.server = create_server(self.library)
        self.addCleanup(self.server.server_close)
        thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, timeout=2)
        self.addCleanup(self.server.shutdown)

    def record(self, identifier, folder, title, kind, *, report):
        documents = {"brief": f"{folder}/brief.md"}
        if report:
            documents["report"] = f"{folder}/report.md"
        return {
            "id": identifier, "path": folder, "title": title, "domain": folder.split("/")[0],
            "types": [kind], "summary": "目录里的资源摘要", "tags": [], "fav": True,
            "created": "2026-11-15", "updated": "2026-11-15",
            "mode": "full" if report else "light", "status": "complete", "documents": documents,
        }

    def write(self, relative, data):
        path = self.library / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def write_catalog(self):
        self.write(".atlas/catalog.json", json.dumps(self.catalog, ensure_ascii=False).encode())

    def request(self, route, *, method="GET", headers=None):
        host, port = self.server.server_address
        connection = http.client.HTTPConnection(host, port, timeout=5)
        try:
            connection.request(method, route, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.headers, response.read()
        finally:
            connection.close()

    def document(self, path):
        return self.request("/api/document?" + urlencode({"path": path}))

    def file(self, path):
        return self.request("/files/" + quote(path, safe="/"))

    def snapshot(self):
        return {path.relative_to(self.library).as_posix(): path.read_bytes()
                for path in self.library.rglob("*") if path.is_file()}

    def test_serves_generated_interface_and_read_only_routes(self):
        before = self.snapshot()
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        for route in ("/", "/index.html"):
            status, headers, body = self.request(route)
            self.assertEqual(status, 200)
            self.assertEqual(body, before["index.html"])
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        for name in (name for name in PORTAL_ASSETS if name != "index.html"):
            status, headers, body = self.request("/ui/" + name)
            self.assertEqual(status, 200)
            self.assertEqual(body, before[f".atlas/portal/{name}"])
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        status, headers, body = self.request("/api/catalog")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), self.catalog)
        self.assertEqual(headers["Cache-Control"], "no-store")
        status, headers, body = self.request("/files/" + quote(self.report), method="HEAD")
        self.assertEqual((status, body), (200, b""))
        self.assertEqual(int(headers["Content-Length"]), len(before[self.report]))
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            status, headers, _ = self.request("/api/catalog", method=method)
            self.assertEqual(status, 405)
            self.assertEqual(headers["Allow"], "GET, HEAD")
        denied, headers, _ = self.request("/api/catalog", headers={"Host": "other.test"})
        self.assertEqual(denied, 403)
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))
        self.assertEqual(self.snapshot(), before)

    def test_document_renders_markdown_with_only_safe_links_and_images(self):
        source = """# 读者一

[本文目录](#目录) 和 [关联简报](../../笔记/关联/brief.md#细节)。

## 目录

## 目录

## 目录-2

清单含 **加粗**、~~已删~~、`code`。

| 能力 | 数量 |
| --- | ---: |
| CLI | 2 |

[公开来源](https://example.org/post#part) [原件](original/原文.md) [研究记录](research.json)

![图像](<assets/示例 图.png>) ![远程图](https://example.org/image.png)

<script>alert(1)</script>

<img src="https://example.org/hidden.png" onerror="alert(1)">

[非 HTTP](javascript:void%280%29) [磁盘](file:///C:/example.txt)
![数据图](data:image/png;base64,AAAA)
"""
        raw = source.encode()
        self.write(self.report, raw)
        status, _, body = self.document(self.report)
        self.assertEqual(status, 200)
        data = json.loads(body)
        html = data["html"]
        headings = data["headings"]
        self.assertEqual(headings[1], {"id": "atlas-md-目录", "label": "目录", "depth": 2})
        self.assertEqual(len({heading["id"] for heading in headings}), len(headings))
        self.assertIn(f'href="#atlas-md-{quote("目录")}"', html)
        self.assertIn(f'href="/files/{quote(self.second)}/brief.md#atlas-md-{quote("细节")}"', html)
        self.assertIn('href="https://example.org/post#part" target="_blank" rel="noopener noreferrer"', html)
        self.assertIn('class="local-reference"', html)
        self.assertIn("original/原文.md", html)
        self.assertIn("research.json", html)
        self.assertIn("<strong>加粗</strong>", html)
        self.assertIn("<s>已删</s>", html)
        self.assertIn("<table>", html)
        self.assertIn('class="align-right"', html)
        self.assertNotIn('style="', html)
        self.assertIn(f'src="/files/{quote(self.image)}"', html)
        self.assertIn('loading="lazy"', html)
        self.assertIn("图片暂不可读", html)
        self.assertNotRegex(html, r'(?:href|src)="(?:javascript:|file:|data:|https://example.org/image)')
        self.assertNotIn("<script", html)
        self.assertNotIn('<img src="https://', html)
        self.assertIn("&lt;script&gt;", html)
        status, headers, actual = self.file(self.report)
        self.assertEqual((status, actual), (200, raw))
        self.assertEqual(headers["Content-Type"], "text/plain; charset=utf-8")
        status, headers, actual = self.file(self.image)
        self.assertEqual((status, actual), (200, PNG))
        self.assertEqual(headers["Content-Type"], "image/png")
        data = json.loads(self.document(self.brief)[2])
        self.assertIn("<h1", data["html"])
        self.assertNotIn("title: Test", data["html"])

    def test_rejects_unregistered_and_internal_files(self):
        for path in (".atlas/config.yaml", ".atlas/state.json", ".git/config", self.folder,
                     f"{self.folder}/research.json", f"{self.folder}/original/原文.md",
                     f"{self.folder}/assets/.Git/pixel.png", f"{self.folder}/assets/.atlas/pixel.png",
                     f"{self.folder}/assets/.obsidian/pixel.png", f"{self.folder}/assets/disguised.png",
                     f"{self.folder}/assets/raw.svg", "未登记/资源/brief.md", "未登记/资源/assets/pixel.png"):
            with self.subTest(path=path):
                self.assertEqual(self.file(path)[0], 404)
        for route in ("/ui/", "/ui/other.js", "/.atlas/catalog.json", "/start-atlas.py",
                      "/files/%2e%2e/.atlas/config.yaml", "/files/%5c.atlas%5cconfig.yaml",
                      "/files/%252e%252e/.atlas/config.yaml"):
            with self.subTest(route=route):
                self.assertEqual(self.request(route)[0], 404)
        self.assertEqual(self.document(f"{self.folder}/research.json")[0], 404)
        self.assertEqual(self.document("../other/brief.md")[0], 400)
        self.assertEqual(self.request("/api/document?path=a&path=b")[0], 400)

    def test_reads_registered_dot_paths_with_raster_images(self):
        folder = ".领域/.资源"
        brief = f"{folder}/brief.md"
        image = f"{folder}/assets/.素材/小图.png"
        source = "# 点前缀资源\n\n![小图](assets/.素材/小图.png)\n"
        brief_file = self.write(brief, source.encode())
        image_file = self.write(image, PNG)
        if os.name == "nt":
            from ctypes import windll

            for path in (brief_file, brief_file.parent, image_file):
                attributes = path.stat().st_file_attributes | stat.FILE_ATTRIBUTE_HIDDEN
                self.assertTrue(windll.kernel32.SetFileAttributesW(str(path), attributes))
                self.assertTrue(path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_HIDDEN)
        self.catalog["domains"].append(".领域")
        self.catalog["resources"].append(self.record("dotted", folder, "点前缀资源", "文章", report=False))
        self.write_catalog()
        status, _, body = self.request("/api/catalog")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["resources"]), 3)
        self.assertEqual(self.file(brief)[0], 200)
        self.assertEqual(self.file(image)[2], PNG)
        status, _, body = self.document(brief)
        self.assertEqual(status, 200)
        self.assertIn(f'src="/files/{quote(image)}"', json.loads(body)["html"])

    def test_registered_slug_may_match_a_reserved_root_name(self):
        folder = "技术 资料/.git"
        brief = f"{folder}/brief.md"
        self.write(brief, "# 已登记资源\n".encode())
        self.write(f"{folder}/config", b"internal settings")
        self.write(f"{folder}/assets/.git/x.png", PNG)
        self.write(f"{folder}/assets/safe.png", PNG)
        self.catalog["resources"].append(self.record("same-name", folder, "已登记资源", "文章", report=False))
        self.write_catalog()
        self.write(self.report, "[同领域简报](../.git/brief.md)".encode())

        self.assertEqual(self.request("/api/catalog")[0], 200)
        self.assertEqual(self.file(brief)[0], 200)
        self.assertEqual(self.document(brief)[0], 200)
        html = json.loads(self.document(self.report)[2])["html"]
        self.assertIn(f'href="/files/{quote(brief)}"', html)
        self.assertEqual(self.file(f"{folder}/assets/safe.png")[0], 200)
        self.assertEqual(self.file(f"{folder}/config")[0], 404)
        self.assertEqual(self.file(f"{folder}/assets/.git/x.png")[0], 404)
        self.assertEqual(self.file(".git/config")[0], 404)

    def test_rejects_reparse_point_inside_assets(self):
        external = self.work / "external"
        external.mkdir()
        (external / "image.png").write_bytes(PNG)
        link = self.library / self.folder / "assets" / "linked"
        if os.name == "nt":
            location = {**os.environ, "ATLAS_TEST_LINK": str(link), "ATLAS_TEST_LINK_TARGET": str(external)}
            result = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "New-Item -ItemType Junction -Path $env:ATLAS_TEST_LINK -Target $env:ATLAS_TEST_LINK_TARGET -ErrorAction Stop | Out-Null"],
                env=location, capture_output=True,
            )
            if result.returncode:
                self.skipTest("测试环境无法创建 Windows junction")
        else:
            link.symlink_to(external, target_is_directory=True)
        self.assertTrue((link / "image.png").is_file())
        self.assertEqual(self.file(f"{self.folder}/assets/linked/image.png")[0], 404)

    def test_refreshes_catalog_and_documents_after_file_changes(self):
        self.assertEqual(self.request("/api/catalog")[0], 200)
        self.assertEqual(self.file(self.report)[0], 200)
        self.write(self.report, "更新后的详情。\n".encode())
        self.assertIn("更新后的详情。", json.loads(self.document(self.report)[2])["html"])

        self.write(".atlas/catalog.json", b"{broken")
        status, _, body = self.request("/api/catalog")
        self.assertEqual(status, 503)
        self.assertIn("reindex-plan --catalog-only", json.loads(body)["message"])
        self.assertEqual(self.file(self.report)[0], 503)

        self.catalog["name"] = "更新后可重试的测试库"
        self.catalog["resources"][0]["documents"].pop("report")
        self.write_catalog()
        self.assertEqual(json.loads(self.request("/api/catalog")[2])["name"], self.catalog["name"])
        self.assertEqual(self.file(self.report)[0], 404)
        self.assertEqual(self.document(self.report)[0], 404)

    def test_explains_file_and_entry_failures_and_recovers(self):
        prior = self.library / ".atlas/portal/styles.css"
        moved = self.work / "styles.css"
        shutil.move(prior, moved)
        status, _, body = self.request("/")
        self.assertEqual(status, 503)
        self.assertIn("reindex-plan --catalog-only", json.loads(body)["message"])
        shutil.move(moved, prior)
        self.assertEqual(self.request("/")[0], 200)
        self.write(self.report, b"\xff\xfe\x00")
        status, _, body = self.document(self.report)
        self.assertEqual(status, 422)
        self.assertIn("UTF-8", json.loads(body)["message"])
        self.write(self.report, "再次可读".encode())
        self.assertEqual(self.document(self.report)[0], 200)

    def test_loads_configured_port_and_explains_missing_dependency(self):
        self.assertEqual(viewer_port(self.library), 9402)
        self.write(".atlas/config.yaml", b"viewer: {}")
        self.assertEqual(viewer_port(self.library), 9350)
        self.write(".atlas/config.yaml", b"viewer: {port: true}")
        with self.assertRaisesRegex(AtlasError, "viewer.port"):
            viewer_port(self.library)
        with patch.dict(sys.modules, {"markdown_it": None}):
            with self.assertRaisesRegex(AtlasError, "Markdown 阅读依赖"):
                create_server(self.library)

    def test_expiry_maintenance_runs_at_startup_and_in_the_background(self):
        start = Event()
        stop_waiting = Event()
        recurring = Event()

        def sweep(root):
            self.assertEqual(root, self.library)
            if start.is_set():
                recurring.set()
            else:
                start.set()
                stop_waiting.wait(3)

        with patch("atlas_server.TRASH_SWEEP_INTERVAL", 0.02), patch("atlas_trash.purge_expired", side_effect=sweep):
            with create_server(self.library) as server:
                thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
                thread.start()
                try:
                    self.assertTrue(start.wait(3), "服务启动时应检查已到期条目")
                    with closing(http.client.HTTPConnection(*server.server_address, timeout=3)) as connection:
                        connection.request("GET", "/api/catalog")
                        response = connection.getresponse()
                        self.assertEqual(response.status, 200)
                        response.read()
                    stop_waiting.set()
                    self.assertTrue(recurring.wait(3), "服务运行期间应再次检查到期条目")
                finally:
                    stop_waiting.set()
                    server.shutdown()
                    thread.join(timeout=3)
                self.assertFalse(thread.is_alive())


class TrashServerTests(AtlasTestSupport):
    def setUp(self):
        super().setUp()
        self.init()
        self.resource = self.collect(self.draft())
        self.identifier = frontmatter(self.resource / "brief.md")["id"]
        self.path = self.resource.relative_to(self.library).as_posix()
        self.server = create_server(self.library)
        self.addCleanup(self.server.server_close)
        thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, timeout=3)
        self.addCleanup(self.server.shutdown)
        host, port = self.server.server_address
        self.origin = f"http://{host}:{port}"

    def request(self, route, value=None, *, method="GET", headers=None):
        request_headers = {"Origin": self.origin, "Content-Type": "application/json",
                           "X-Atlas-Request": "trash"}
        request_headers.update(headers or {})
        body = value if isinstance(value, bytes) else json.dumps(value).encode() if value is not None else None
        with closing(http.client.HTTPConnection(*self.server.server_address, timeout=15)) as connection:
            connection.request(method, route, body=body, headers=request_headers)
            response = connection.getresponse()
            content = response.read()
            return response.status, (json.loads(content) if content else {})

    def action(self, action, value, **kwargs):
        return self.request("/api/trash/" + action, value, method="POST", **kwargs)

    def test_trash_requires_same_origin_and_exact_id_requests(self):
        before = self.snapshot()
        route = "/api/trash/move"
        payload = {"id": self.identifier}
        for header, value in [("Origin", "http://other.test"), ("X-Atlas-Request", "favorite"),
                              ("Host", "other.test"), ("Content-Type", "text/plain")]:
            with self.subTest(header=header):
                status, _ = self.action("move", payload, headers={header: value})
                self.assertEqual(status, 415 if header == "Content-Type" else 403)
        for invalid in [[], {"id": []}, {"id": "bad/id"}, {"id": "x" * 129},
                        {**payload, "path": self.path}, b'{"id":"first","id":"second"}']:
            with self.subTest(value=invalid):
                self.assertEqual(self.action("move", invalid)[0], 400)
        for action in ["restore", "retry"]:
            self.assertEqual(self.action(action, payload)[0], 400)
            self.assertEqual(self.action(action, {"id": "a" * 32})[0], 404)
        for method in ["GET", "HEAD"]:
            self.assertEqual(self.request(route + "?" + urlencode(payload), method=method)[0], 405)
        self.assertEqual(self.action("move", {"id": "absent"})[0], 404)
        self.assertEqual(self.request("/api/trash", headers={"Origin": "http://other.test"})[0], 403)
        self.assertEqual(self.request("/api/trash")[1], {"entries": [], "operations": []})
        self.assertEqual(self.snapshot(), before)

    def test_move_restore_and_operation_history_over_http(self):
        user_file = self.resource / "user-note.md"
        user_file.write_text("用户补写内容", encoding="utf-8")
        original = user_file.read_bytes()
        status, moved = self.action("move", {"id": self.identifier})
        self.assertEqual(status, 200, moved)
        self.assertEqual(moved["id"], self.identifier)
        self.assertFalse(self.resource.exists())
        self.assertEqual(self.request("/api/catalog")[1]["resources"], [])
        self.assertEqual(self.request("/api/document?" + urlencode({"path": f"{self.path}/brief.md"}))[0], 404)
        recovery = f".atlas/trash/{moved['entry_id']}/archive"
        self.assertEqual(self.request("/files/" + recovery + "/brief.md")[0], 404)
        self.assertEqual(self.request("/api/document?" + urlencode({"path": recovery + "/brief.md"}))[0], 400)
        before = self.snapshot()
        status, items = self.request("/api/trash")
        self.assertEqual(status, 200)
        self.assertEqual(len(items["entries"]), 1)
        entry = items["entries"][0]
        self.assertEqual(entry["title"], "测试资源 sample")
        self.assertEqual(entry["path"], self.path)
        self.assertEqual(entry["days_remaining"], 30)
        self.assertFalse(entry["expired"])
        self.assertGreater(entry["expires_at"], entry["deleted_at"])
        self.assertEqual([row["task_id"] for row in items["operations"]], [moved["task_id"]])
        self.assertEqual(self.request("/api/trash", method="HEAD"), (200, {}))
        self.assertEqual(self.snapshot(), before)

        status, restored = self.action("restore", {"id": entry["entry_id"]})
        self.assertEqual(status, 200, restored)
        self.assertEqual(restored["id"], self.identifier)
        self.assertEqual(user_file.read_bytes(), original)
        self.assertEqual(self.request("/api/catalog")[1]["resources"][0]["id"], self.identifier)
        self.assertEqual(self.request("/api/document?" + urlencode({"path": f"{self.path}/brief.md"}))[0], 200)
        status, items = self.request("/api/trash")
        self.assertEqual(status, 200)
        self.assertEqual(items["entries"], [])
        self.assertEqual({row["task_id"] for row in items["operations"]}, {moved["task_id"], restored["task_id"]})
        self.assertEqual(self.action("restore", {"id": entry["entry_id"]})[1]["task_id"], restored["task_id"])

    def test_git_failure_preserves_the_archive_change_and_retries_the_same_operation(self):
        if not shutil.which("git"):
            self.skipTest("Git 不可用")

        def git(*args):
            return subprocess.run(["git", "-C", str(self.library), *args], check=True,
                                  capture_output=True, timeout=20).stdout.strip()

        config_path = self.library / ".atlas/config.yaml"
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        config["git"] = {"enabled": True, "auto_commit": True}
        config_path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
        git("init", "-q")
        git("config", "user.name", "Atlas Test")
        git("config", "user.email", "atlas-test@example.invalid")
        git("add", "-A")
        git("commit", "-qm", "隔离库初始资料")
        head = git("rev-parse", "HEAD")
        index_lock = self.library / ".git/index.lock"
        index_lock.write_bytes(b"fixture")

        status, moved = self.action("move", {"id": self.identifier})
        self.assertEqual(status, 200, moved)
        self.assertEqual(moved["git"]["status"], "failed")
        self.assertEqual(git("rev-parse", "HEAD"), head)
        self.assertFalse(self.resource.exists())
        entry = self.request("/api/trash")[1]["entries"][0]
        self.assertEqual(entry["entry_id"], moved["entry_id"])
        operation = self.request("/api/trash")[1]["operations"][0]
        self.assertEqual(operation["task_id"], moved["task_id"])
        self.assertEqual(operation["outcome"], "success")
        self.assertEqual(operation["git"]["status"], "failed")

        index_lock.rename(self.work / "git-index-lock.fixture")
        status, retried = self.action("retry", {"id": moved["task_id"]})
        self.assertEqual(status, 200, retried)
        self.assertEqual(retried["task_id"], moved["task_id"])
        self.assertEqual(retried["git"]["status"], "committed")
        self.assertEqual(git("rev-parse", "HEAD^"), head)
        commit = retried["git"]["commit"]
        self.assertEqual(git("rev-parse", "HEAD").decode("ascii"), commit)
        self.assertEqual(self.action("retry", {"id": moved["task_id"]})[1]["git"]["commit"], commit)
        self.assertEqual(self.request("/api/trash")[1]["entries"][0]["entry_id"], entry["entry_id"])


if __name__ == "__main__":
    unittest.main()
