"""通过真实计划、文件和命令行验证恢复与请求交接。"""

import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from test_favorites import FavoriteTestSupport
from test_atlas import frontmatter
from test_history import events
import atlas_execution as execution
import atlas_favorites
import atlas_fs as fs
import atlas_history as history


class ExecutionTests(FavoriteTestSupport):
    def marker(self):
        return json.loads(self.marker_path.read_text(encoding="utf-8"))

    @property
    def marker_path(self):
        return self.library / ".atlas/journal/favorite-request.json"

    def journal_path(self, plan_id):
        return self.library / f".atlas/journal/{plan_id}.json"

    def capture_plan(self):
        captured = []

        def capture(path, approved, **kwargs):
            captured.append((Path(path), approved))
            raise fs.AtlasError("隔离测试暂缓执行已生成的计划")

        with patch.object(atlas_favorites, "apply_plan", side_effect=capture):
            self.assertEqual(self.favorite(True, False)[0], 409)
        self.assertEqual(len(captured), 1)
        return captured[0]

    def interrupt_save(self):
        execute = fs.execute_step

        def fail_collection(root, plan_id, operation, work):
            if operation["path"] == "collections/favorites.md":
                raise OSError("隔离测试在收藏集合写入前中断")
            return execute(root, plan_id, operation, work)

        with patch.object(fs, "execute_step", side_effect=fail_collection):
            self.assertEqual(self.favorite(True, False)[0], 409)
        request = self.marker()
        self.assertTrue(request["pending"])
        return Path(request["plan"]), request["plan_id"]

    def library_payloads(self):
        names = ["编程/sample/brief.md", ".atlas/catalog.json", ".atlas/state.json", "collections/favorites.md"]
        return {name: (self.library / name).read_bytes() for name in names}

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.library), "-c", "core.autocrlf=false", *args],
                              check=True, capture_output=True, env=self.env).stdout

    def test_cli_resumes_favorite_without_commit_or_backup_recycle(self):
        self.git("init")
        self.git("config", "user.name", "Atlas Test")
        self.git("config", "user.email", "atlas-test@example.invalid")
        self.git("add", ".")
        self.git("commit", "-m", "isolated favorite recovery baseline")
        head = self.git("rev-parse", "HEAD")
        plan, plan_id = self.interrupt_save()
        backups = self.library / f".atlas/backups/{plan_id}/replaced"
        before = {path: path.read_bytes() for path in backups.rglob("*") if path.is_file()}
        self.assertTrue(before)
        result = self.apply(plan)
        self.assertEqual(result["recycle"]["status"], "retained")
        self.assertEqual(result["git"]["status"], "disabled")
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content, "命令行续跑收藏不得移动已有执行备份")
        self.assertTrue(frontmatter(self.brief)["fav"])
        self.assertIn("测试资源 sample", (self.library / "collections/favorites.md").read_text(encoding="utf-8"))
        self.assertFalse(self.marker()["pending"])

    def test_stopped_plan_cannot_restart_even_when_original_inputs_are_restored(self):
        plan, plan_id = self.capture_plan()
        original = self.brief.read_bytes()
        self.brief.write_bytes(original + "\n生成计划后新增的用户内容。\n".encode())
        with self.assertRaises(fs.AtlasError):
            execution.apply_plan(plan, plan_id)
        self.assertFalse(self.marker()["pending"])
        self.brief.write_bytes(original)
        before = self.library_payloads()
        rejected = self.apply(plan, ok=False)
        self.assertIn("停止", json.dumps(rejected, ensure_ascii=False))
        self.assertEqual(self.library_payloads(), before)
        self.assertEqual(self.favorite(True, False)[0], 200)
        self.assertNotEqual(self.marker()["plan_id"], plan_id)
        self.assertTrue(plan.is_file(), "停止计划继续保留原始计划文件")

    def test_next_resource_request_finishes_previous_favorite_first(self):
        second = self.collect(self.draft("second"), name="second")
        second_id = frontmatter(second / "brief.md")["id"]
        _, previous_id = self.interrupt_save()
        executed = []
        execute = fs.execute_step

        def observe(root, plan_id, operation, work):
            executed.append(plan_id)
            return execute(root, plan_id, operation, work)

        with patch.object(fs, "execute_step", side_effect=observe):
            status, result = self.request({"id": second_id, "fav": True, "expected": False})
        self.assertEqual(status, 200, result)
        current_id = self.marker()["plan_id"]
        runs = [value for i, value in enumerate(executed) if i == 0 or value != executed[i - 1]]
        self.assertEqual(runs, [previous_id, current_id])
        self.assertNotEqual(previous_id, current_id)
        catalog = self.request(route="/api/catalog", method="GET")[1]
        self.assertTrue(all(row["fav"] for row in catalog["resources"]))
        favorites = (self.library / "collections/favorites.md").read_text(encoding="utf-8")
        self.assertIn("测试资源 sample", favorites)
        self.assertIn("测试资源 second", favorites)

    def test_uncertain_first_write_resumes_original_plan(self):
        plan, plan_id = self.capture_plan()
        before = self.library_payloads()
        with patch.object(fs, "execute_step", side_effect=OSError("首个步骤已登记，但写入结果无法确认")):
            with self.assertRaises(fs.AtlasError):
                execution.apply_plan(plan, plan_id)
        self.assertEqual(self.library_payloads(), before)
        self.assertTrue(self.marker()["pending"])
        self.assertEqual(self.marker()["plan_id"], plan_id)
        self.assertEqual(self.apply(plan)["status"], "applied")
        self.assertTrue(frontmatter(self.brief)["fav"])
        self.assertFalse(self.marker()["pending"])
        self.assertEqual(self.marker()["plan_id"], plan_id, "不能把待核实的写入当作从未尝试并换新计划")

    def test_corrupt_execution_record_and_missing_plan_keep_request_blocked(self):
        plan, plan_id = self.interrupt_save()
        journal = self.journal_path(plan_id)
        original_journal = journal.read_bytes()
        request = self.marker_path.read_bytes()
        before = self.library_payloads()
        journal.write_bytes(b"{invalid-json")
        self.assertEqual(self.favorite(False, True)[0], 409)
        self.assertEqual(self.marker_path.read_bytes(), request)
        self.assertEqual(self.library_payloads(), before)
        journal.write_bytes(original_journal)
        saved_plan = self.work / "temporarily-unavailable-plan.json"
        plan.rename(saved_plan)
        self.assertEqual(self.favorite(False, True)[0], 409)
        self.assertEqual(self.marker_path.read_bytes(), request)
        self.assertEqual(self.library_payloads(), before)
        saved_plan.rename(plan)
        self.assertEqual(self.favorite(False, True)[0], 200)
        self.assertFalse(frontmatter(self.brief)["fav"])

    def test_missing_journal_with_existing_backups_does_not_allow_replanning(self):
        _, plan_id = self.interrupt_save()
        journal = self.journal_path(plan_id)
        saved_journal = self.work / "unavailable-execution-record.json"
        journal.rename(saved_journal)
        before = self.library_payloads()
        self.assertEqual(self.favorite(False, True)[0], 409)
        self.assertTrue(self.marker()["pending"])
        self.assertEqual(self.library_payloads(), before)
        saved_journal.rename(journal)
        self.assertEqual(self.favorite(False, True)[0], 200)

    def test_marker_release_failure_only_retries_handoff(self):
        write = fs.atomic_write

        def fail_release(path, data, *args, **kwargs):
            if path == self.marker_path and json.loads(data).get("pending") is False:
                raise OSError("隔离测试无法释放收藏请求标记")
            return write(path, data, *args, **kwargs)

        with patch.object(fs, "atomic_write", side_effect=fail_release):
            self.assertEqual(self.favorite(True, False)[0], 409)
        self.assertTrue(frontmatter(self.brief)["fav"])
        self.assertTrue(self.marker()["pending"])
        plan_id = self.marker()["plan_id"]
        file_events = [row["event_id"] for row in events(self.library)
                       if row.get("plan_id") == plan_id and row.get("files")]
        with patch.object(fs, "execute_step", side_effect=AssertionError("交接重试不得重新执行文件步骤")):
            self.assertEqual(self.favorite(True, False)[0], 200)
        self.assertFalse(self.marker()["pending"])
        self.assertEqual([row["event_id"] for row in events(self.library)
                          if row.get("plan_id") == plan_id and row.get("files")], file_events)

    def test_stop_log_failure_keeps_ban_and_recovers_before_new_request(self):
        plan, plan_id = self.capture_plan()
        original = self.brief.read_bytes()
        self.brief.write_bytes(original + b"\nUser edit after planning.\n")
        append = history._append_event
        journal = self.journal_path(plan_id)

        def fail_stop_log(root, state, event):
            if journal.exists() and json.loads(journal.read_bytes()).get("state") == "stopping":
                raise OSError("隔离测试停止记录已保存，停止日志暂不可写")
            return append(root, state, event)

        with patch.object(history, "_append_event", side_effect=fail_stop_log):
            with self.assertRaises(fs.AtlasError):
                execution.apply_plan(plan, plan_id)
        self.assertTrue(self.marker()["pending"])
        self.brief.write_bytes(original)
        with patch.object(fs, "execute_step", side_effect=AssertionError("已进入停止阶段的旧计划不得重写资料")):
            with self.assertRaises(fs.AtlasError):
                execution.apply_plan(plan, plan_id)
        self.assertFalse(frontmatter(self.brief)["fav"])
        self.assertEqual(self.favorite(True, False)[0], 200)
        rejected = self.apply(plan, ok=False)
        self.assertIn("停止", json.dumps(rejected, ensure_ascii=False))

    def test_failed_stop_checkpoint_cannot_release_pending_request(self):
        plan, plan_id = self.capture_plan()
        self.brief.write_bytes(self.brief.read_bytes() + b"\nUser edit.\n")
        write = fs.atomic_write
        journal = self.journal_path(plan_id)

        def fail_stop_checkpoint(path, data, *args, **kwargs):
            if path == journal and json.loads(data).get("state") == "stopping":
                raise OSError("隔离测试无法保存停止记录")
            return write(path, data, *args, **kwargs)

        with patch.object(fs, "atomic_write", side_effect=fail_stop_checkpoint):
            with self.assertRaises(fs.AtlasError):
                execution.apply_plan(plan, plan_id)
        self.assertTrue(self.marker()["pending"])
        self.assertFalse(frontmatter(self.brief)["fav"])
        self.assertEqual(self.favorite(True, False)[0], 200)
        self.assertNotEqual(self.marker()["plan_id"], plan_id)

    def test_favorite_plan_cannot_enable_git_from_cli(self):
        plan, _ = self.capture_plan()
        value = json.loads(plan.read_bytes())
        value["auto_commit"] = True
        value.pop("plan_id")
        value["plan_id"] = fs.digest(value)
        incompatible = self.write_json("incompatible-favorite.json", value)
        before = self.library_payloads()
        rejected = self.apply(incompatible, ok=False)
        self.assertIn("收藏", json.dumps(rejected, ensure_ascii=False))
        self.assertEqual(self.library_payloads(), before)
        self.assertEqual(self.favorite(True, False)[0], 200)

    def test_apply_lock_failure_does_not_classify_or_stop_plan(self):
        plan, plan_id = self.capture_plan()
        before = self.library_payloads()
        with fs.apply_lock(self.library):
            self.apply(plan, ok=False)
        self.assertFalse(self.journal_path(plan_id).exists())
        self.assertEqual(self.library_payloads(), before)
        result = self.apply(plan)
        self.assertEqual(result["status"], "applied")
        self.assertTrue(frontmatter(self.brief)["fav"])

    def test_incomplete_legacy_record_and_completed_legacy_record_remain_usable(self):
        plan, plan_id = self.interrupt_save()
        journal = self.journal_path(plan_id)
        old = json.loads(journal.read_bytes())
        old.pop("resource_before", None)
        old.pop("task_owner", None)
        journal.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.apply(plan)["status"], "applied")
        self.assertFalse(self.marker()["pending"])
        completed = json.loads(journal.read_bytes())
        completed.pop("tail_finished", None)
        journal.write_text(json.dumps(completed, ensure_ascii=False), encoding="utf-8")
        before = self.library_payloads()
        self.assertEqual(self.apply(plan)["status"], "already_applied")
        self.assertEqual(self.library_payloads(), before)

    def test_inspection_does_not_treat_released_favorite_marker_as_execution(self):
        self.assertEqual(self.favorite(True, False)[0], 200)
        findings = self.call("inspect", "--library", self.library, "--detail")["findings"]
        self.assertFalse(any(row["kind"] in {"incomplete_apply", "pending_favorite", "invalid_journal"}
                             for row in findings), findings)
        before = self.snapshot()
        self.assertEqual(execution.execution_findings(self.library), [])
        self.assertEqual(self.snapshot(), before, "执行状态查询必须只读")

    def test_corrupt_favorite_marker_is_reported_and_preserved(self):
        self.marker_path.write_bytes(b"{broken-marker")
        before = self.library_payloads()
        self.assertEqual(self.favorite(True, False)[0], 409)
        self.assertEqual(self.marker_path.read_bytes(), b"{broken-marker")
        self.assertEqual(self.library_payloads(), before)
        findings = execution.execution_findings(self.library)
        self.assertTrue(any(row["kind"] == "invalid_favorite_request" for row in findings), findings)

    def test_malformed_saved_plan_cannot_release_request(self):
        plan, _ = self.capture_plan()
        value = json.loads(plan.read_bytes())
        value["operations"][0].pop("before")
        value.pop("plan_id")
        value["plan_id"] = fs.digest(value)
        broken = self.write_json("structurally-invalid-favorite.json", value)
        request = {"plan": str(broken), "plan_id": value["plan_id"], "pending": True}
        self.marker_path.write_text(json.dumps(request), encoding="utf-8")
        before = self.library_payloads()
        self.assertEqual(self.favorite(True, False)[0], 409)
        self.assertEqual(self.marker(), request, "结构不明的计划不能被判为可安全停止")
        self.assertEqual(self.library_payloads(), before)

    def test_corrupt_task_record_returns_error_and_keeps_recovery(self):
        _, plan_id = self.interrupt_save()
        task = history.task_path(self.library, plan_id)
        original = task.read_bytes()
        task.write_bytes(b"[]")
        before = self.library_payloads()
        request = self.marker()
        self.assertEqual(self.favorite(False, True)[0], 409)
        self.assertEqual(task.read_bytes(), b"[]")
        self.assertEqual(self.marker(), request)
        self.assertEqual(self.library_payloads(), before)
        task.write_bytes(original)
        self.assertEqual(self.favorite(False, True)[0], 200)

    def test_missing_task_record_after_write_does_not_recreate_deduplication_state(self):
        _, plan_id = self.interrupt_save()
        task = history.task_path(self.library, plan_id)
        saved = self.work / "missing-task-record.json"
        task.rename(saved)
        before = self.library_payloads()
        request = self.marker()
        self.assertEqual(self.favorite(True, False)[0], 409)
        self.assertFalse(task.exists(), "缺失的去重状态不能通过新建同名任务掩盖")
        self.assertEqual(self.marker(), request)
        self.assertEqual(self.library_payloads(), before)
        saved.rename(task)
        self.assertEqual(self.favorite(True, False)[0], 200)
        keys = [row["event_key"] for row in events(self.library)
                if row.get("plan_id") == plan_id and row.get("files") and row.get("event_key")]
        self.assertEqual(len(keys), len(set(keys)))
