"""通过真实 HTTP 验证收藏、属性保全与写入边界。"""

import http.client
import json
from threading import Thread
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from test_atlas import AtlasTestSupport, frontmatter
from atlas_server import create_server
import atlas_fs
import atlas_history
import atlas_favorites
import atlas_catalog
import atlas_content
from datetime import datetime, timezone


class FavoriteTestSupport(AtlasTestSupport):
    def setUp(self):
        super().setUp()
        self.init()
        self.resource = self.collect(self.draft())
        self.brief = self.resource / "brief.md"
        self.identifier = frontmatter(self.brief)["id"]
        self.server = create_server(self.library)
        self.addCleanup(self.server.server_close)
        thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, timeout=2)
        self.addCleanup(self.server.shutdown)
        host, port = self.server.server_address
        self.origin = f"http://{host}:{port}"

    def request(self, value=None, *, route="/api/favorite", headers=None, method="POST"):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=15)
        request_headers = {"Origin": self.origin, "Content-Type": "application/json", "X-Atlas-Request": "favorite"}
        request_headers.update(headers or {})
        try:
            connection.request(method, route, json.dumps(value).encode() if value is not None else None, request_headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def favorite(self, fav, expected):
        return self.request({"id": self.identifier, "fav": fav, "expected": expected})


class FavoriteTests(FavoriteTestSupport):
    def test_favorite_persists_and_preserves_user_bytes_and_derivatives(self):
        raw = self.brief.read_bytes().replace(b"fav: false", b"fav: false # keep comment")
        raw = b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n") + "\r\n用户段落，必须原样保留。\r\n".encode()
        self.brief.write_bytes(raw)
        report = (self.resource / "report.md").read_bytes()
        status, data = self.favorite(True, False)
        self.assertEqual(status, 200, data)
        self.assertTrue(data["fav"])
        self.assertEqual(self.brief.read_bytes(), raw.replace(b"fav: false", b"fav: true"))
        self.assertEqual((self.resource / "report.md").read_bytes(), report)
        catalog = self.request(route="/api/catalog", method="GET")[1]
        self.assertTrue(catalog["resources"][0]["fav"])
        self.assertIn("测试资源 sample", (self.library / "collections/favorites.md").read_text(encoding="utf-8"))
        self.assertEqual(self.favorite(False, True)[0], 200)
        self.assertEqual(self.brief.read_bytes(), raw)
        self.assertFalse(self.request(route="/api/catalog", method="GET")[1]["resources"][0]["fav"])

    def test_rejects_cross_origin_invalid_values_and_unregistered_ids(self):
        before = self.snapshot()
        value = {"id": self.identifier, "fav": True, "expected": False}
        for headers in ({"Origin": "https://other.test"}, {"X-Atlas-Request": ""}, {"Content-Type": "text/plain"}):
            self.assertIn(self.request(value, headers=headers)[0], (400, 403, 415))
        for change in ({"fav": "true"}, {"expected": 0}, {"path": "../brief.md"}):
            self.assertEqual(self.request({**value, **change})[0], 400)
        self.assertEqual(self.request({**value, "id": "not-registered"})[0], 404)
        self.assertEqual(self.request(value, route="/api/catalog")[0], 405)
        self.assertEqual(self.snapshot(), before)

    def test_conflicting_generated_file_does_not_change_brief(self):
        favorites = self.library / "collections/favorites.md"
        favorites.write_text("用户修改的集合\n", encoding="utf-8")
        before = self.brief.read_bytes()
        status, _ = self.favorite(True, False)
        self.assertEqual(status, 409)
        self.assertEqual(self.brief.read_bytes(), before)
        self.assertEqual(favorites.read_text(encoding="utf-8"), "用户修改的集合\n")

    def test_repeated_request_is_idempotent(self):
        self.assertEqual(self.favorite(True, False)[0], 200)
        before = self.snapshot()
        self.assertEqual(self.favorite(True, False)[0], 200)
        self.assertEqual(self.snapshot(), before)

    def test_favorite_only_reads_target_brief_and_preserves_other_observations(self):
        second = self.collect(self.draft("second"), name="second")
        second_id = frontmatter(second / "brief.md")["id"]
        observed = atlas_history.observed_resources(self.library)
        second_brief = second / "brief.md"
        second_brief.write_bytes(second_brief.read_bytes().replace(b"fav: false", b"fav: true"))
        with patch.object(atlas_content, "read_utf8", wraps=atlas_content.read_utf8) as read:
            self.assertEqual(self.favorite(True, False)[0], 200)
        brief_reads = [call.args[0] for call in read.call_args_list if call.args[0].name == "brief.md"]
        self.assertTrue(brief_reads)
        self.assertEqual(set(brief_reads), {self.brief}, "收藏不应读取其他资源的简报")
        after = atlas_history.observed_resources(self.library)
        self.assertTrue(after[self.identifier]["fav"])
        self.assertEqual(after[second_id], observed[second_id], "局部保存不能覆盖其他资源的观察基线")
        remaining = atlas_history.resource_changes(after, atlas_history.resource_snapshot(self.library))
        self.assertEqual([row["id"] for row in remaining], [second_id])

    def test_favorite_logs_external_and_saved_changes_for_target_only(self):
        raw = self.brief.read_bytes()
        self.brief.write_bytes(raw.replace(b"title: ", b"title: renamed ", 1))
        self.assertEqual(self.favorite(True, False)[0], 200)
        marker = json.loads((self.library / ".atlas/journal/favorite-request.json").read_text(encoding="utf-8"))
        details = atlas_history.detail_path(self.library, marker["plan_id"])
        events = json.loads(details.read_text(encoding="utf-8"))["events"]
        observed = next(event for event in events if event["phase"] == "执行前观察")
        saved = next(event for event in events if event["phase"] == "资源处理")
        self.assertEqual(observed["changes"][0]["fields"]["title"]["after"], "renamed 测试资源 sample")
        self.assertEqual(saved["changes"][0]["fields"], {"fav": {"before": False, "after": True}})

    def test_scoped_observation_does_not_create_an_incomplete_baseline(self):
        path = self.library / ".atlas/journal/history/observed-resources.json"
        path.rename(self.work / "original-observed-resources.json")
        self.assertEqual(self.favorite(True, False)[0], 200)
        self.assertIsNone(atlas_history.observed_resources(self.library))

    def test_interrupted_save_resumes_before_another_favorite(self):
        execute = atlas_fs.execute_step

        def interrupt(root, plan_id, operation, work):
            if operation["path"] == "collections/favorites.md":
                raise OSError("模拟集合写入失败")
            return execute(root, plan_id, operation, work)

        with patch.object(atlas_fs, "execute_step", side_effect=interrupt):
            self.assertEqual(self.favorite(True, False)[0], 409)
        self.assertTrue(frontmatter(self.brief)["fav"])
        self.assertEqual(self.favorite(True, False)[0], 200)
        self.assertIn("测试资源 sample", (self.library / "collections/favorites.md").read_text(encoding="utf-8"))
        marker = json.loads((self.library / ".atlas/journal/favorite-request.json").read_text(encoding="utf-8"))
        self.assertFalse(marker["pending"])

    def test_preflight_conflict_can_retry_without_replaying_stale_plan(self):
        apply = atlas_favorites.apply_plan
        original = self.brief.read_bytes()
        changed = original + "\n用户在保存前追加的文字。\n".encode()

        def change_before_apply(*args, **kwargs):
            self.brief.write_bytes(changed)
            return apply(*args, **kwargs)

        with patch.object(atlas_favorites, "apply_plan", side_effect=change_before_apply):
            self.assertEqual(self.favorite(True, False)[0], 409)
        self.assertEqual(self.brief.read_bytes(), changed)
        self.assertEqual(self.favorite(True, False)[0], 200)
        self.assertEqual(self.brief.read_bytes(), changed.replace(b"fav: false", b"fav: true"))

    def test_concurrent_requests_preserve_both_favorites(self):
        second = self.collect(self.draft("second"), name="second")
        identifiers = [self.identifier, frontmatter(second / "brief.md")["id"]]
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda identifier: self.request({"id": identifier, "fav": True, "expected": False}), identifiers))
        self.assertEqual([status for status, _ in results], [200, 200])
        catalog = self.request(route="/api/catalog", method="GET")[1]
        self.assertTrue(all(row["fav"] for row in catalog["resources"]))

    def test_log_failure_blocks_mutation_and_web_does_not_auto_commit(self):
        before = self.brief.read_bytes()
        with patch.object(atlas_history, "begin", side_effect=atlas_history.HistoryWriteError("模拟日志失败")):
            self.assertEqual(self.favorite(True, False)[0], 409)
        self.assertEqual(self.brief.read_bytes(), before)
        with patch.object(atlas_fs, "git_commit") as commit:
            self.assertEqual(self.favorite(True, False)[0], 200)
        commit.assert_not_called()

    def test_concurrent_catalog_refresh_is_not_overwritten(self):
        library = atlas_favorites.Library

        def update_before_loading_state(root):
            self.collect(self.draft("arriving"), name="arriving")
            return library(root)

        with patch.object(atlas_favorites, "Library", side_effect=update_before_loading_state):
            self.assertEqual(self.favorite(True, False)[0], 409)
        catalog = self.request(route="/api/catalog", method="GET")[1]
        self.assertEqual(len(catalog["resources"]), 2)
        self.assertFalse(frontmatter(self.brief)["fav"])

    def test_repeated_toggle_with_same_catalog_timestamp_is_applied_each_time(self):
        with patch.object(atlas_catalog, "datetime") as clock:
            clock.now.return_value = datetime(2026, 11, 16, tzinfo=timezone.utc)
            for value in (True, False, True, False, True, False):
                self.assertEqual(self.favorite(value, not value)[0], 200)
                self.assertIs(frontmatter(self.brief)["fav"], value)
