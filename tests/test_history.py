"""操作历史与可恢复备份回收的隔离行为验证。"""

from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import yaml

from test_atlas import AtlasTestSupport
import atlas_backups
import atlas_fs
import atlas_execution
import atlas_history as history


def events(root):
    rows = []
    for path in (root / ".atlas/journal/history/details").glob("*.json"):
        rows.extend(json.loads(path.read_text(encoding="utf-8"))["events"])
    return sorted(rows, key=lambda row: row["time"])


class HistoryTests(AtlasTestSupport):
    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.library), "-c", "core.autocrlf=false", *args],
                              check=True, capture_output=True, env=self.env)

    def init_git(self):
        self.config["git"]["enabled"] = True
        self.init()
        self.git("config", "user.name", "Atlas Test")
        self.git("config", "user.email", "atlas-test@example.invalid")
        self.git("config", "core.autocrlf", "false")
        self.git("add", ".")
        self.git("commit", "-m", "isolated baseline")

    def enable_auto_commit(self):
        config = self.library / ".atlas/config.yaml"
        value = yaml.safe_load(config.read_text(encoding="utf-8"))
        value["git"]["auto_commit"] = True
        config.write_text(yaml.safe_dump(value, allow_unicode=True), encoding="utf-8")
        self.git("add", ".atlas/config.yaml")
        self.git("commit", "-m", "enable isolated auto commit")

    def update(self, draft, *, apply=True):
        path = self.write_json("update-draft.json", draft)
        plan = self.work / "update-plan.json"
        self.call("update-plan", "--library", self.library, "--resource", "编程/sample", "--draft", path, "--out", plan)
        return self.apply(plan) if apply else plan

    def test_on_demand_midnight_grouping_and_retry_history(self):
        self.assertFalse(self.library.exists())
        with patch.object(history, "now", return_value=datetime(2026, 11, 16, 23, 59, tzinfo=history.SHANGHAI)):
            task = history.begin(self.library, "collect", "跨日研究")
            history.record(self.library, task["task_id"], "读取来源", "failed", "来源暂时不可达")
        with patch.object(history, "now", return_value=datetime(2026, 11, 17, 0, 1, tzinfo=history.SHANGHAI)):
            history.begin(self.library, "collect", "继续同一任务", task["task_id"])
            history.finish(self.library, task["task_id"], "success", "重新读取成功")
        files = sorted((self.library / ".atlas/logs").rglob("*.md"))
        self.assertEqual(files, [history.summary_path(self.library, task["task_id"], "collect")])
        for day in ("2026-11-16", "2026-11-17"):
            self.assertEqual([row["task_id"] for row in history.query_date(self.library, day)["tasks"]], [task["task_id"]])
        rows = events(self.library)
        self.assertEqual({row["task_id"] for row in rows}, {task["task_id"]})
        self.assertEqual([row["outcome"] for row in rows], ["started", "failed", "started", "success"])
        self.assertEqual(rows[-1]["attempt"], 2)

    def test_log_tracks_resource_fields_and_external_observations(self):
        self.init()
        resource = self.collect(self.draft(mode="light"))
        self.update(self.draft(mode="full"))
        rows = events(self.library)
        fields = [change["fields"] for row in rows for change in row.get("changes", [])]
        self.assertTrue(any(value.get("mode") == {"before": "light", "after": "full"} for value in fields))
        brief = resource / "brief.md"
        brief.write_text(brief.read_text(encoding="utf-8").replace("fav: false", "fav: true"), encoding="utf-8")
        before = brief.read_bytes()
        result = self.call("inspect", "--library", self.library, "--log")
        self.assertEqual(brief.read_bytes(), before)
        self.assertEqual(result["logging"]["status"], "recorded")
        fields = [change["fields"] for row in events(self.library) for change in row.get("changes", [])]
        self.assertTrue(any(value.get("fav") == {"before": False, "after": True} for value in fields))

    def test_research_failure_without_a_plan_and_unfinished_detection(self):
        self.init()
        first = self.call("task-start", "--library", self.library, "--kind", "collect", "--summary", "读取失效来源")
        self.call("task-finish", "--library", self.library, "--task-id", first["task_id"], "--outcome", "failed", "--summary", "未取得原文")
        pending = self.call("task-start", "--library", self.library, "--kind", "update", "--summary", "中途退出")
        result = self.call("inspect", "--library", self.library, "--detail")
        self.assertTrue(any(row.get("task_id") == pending["task_id"] for row in result["findings"]))
        self.assertFalse(any(row.get("task_id") == first["task_id"] for row in result["findings"]))
        self.assertTrue(any(row["summary"] == "未取得原文" and row["outcome"] == "failed" for row in events(self.library)))

    def test_inspection_is_read_only_until_explicitly_logged(self):
        self.init()
        (self.library / ".atlas/apply.lock").rename(self.work / "previous-apply.lock")
        before = self.snapshot()
        summary = self.call("inspect", "--library", self.library)
        self.assertTrue(summary["read_only"])
        self.assertNotIn("changes", summary["git"])
        self.assertEqual(self.snapshot(), before)
        logged = self.call("inspect", "--library", self.library, "--log")
        rows = [row for row in events(self.library) if row["task_id"] == logged["logging"]["task_id"]]
        self.assertEqual(rows[-1]["outcome"], "unchanged")
        before = self.snapshot()
        self.call("validate", "--library", self.library)
        self.assertEqual(self.snapshot(), before)

    def test_log_failure_before_write_blocks_resource_mutation(self):
        self.init()
        draft = self.write_json("draft.json", self.draft())
        plan = self.work / "plan.json"
        self.call("collect-plan", "--library", self.library, "--draft", draft, "--out", plan)
        data = json.loads(plan.read_text(encoding="utf-8"))
        config = (self.library / ".atlas/config.yaml").read_bytes()
        with patch.object(history, "_append_event", side_effect=OSError("日志不可写")):
            with self.assertRaises(history.HistoryWriteError):
                atlas_execution.apply_plan(plan, data["plan_id"])
        self.assertFalse((self.library / "编程/sample").exists())
        self.assertEqual((self.library / ".atlas/config.yaml").read_bytes(), config)
        self.apply(plan)
        self.assertTrue((self.library / "编程/sample/brief.md").is_file())
        ids = [row["event_id"] for row in events(self.library)]
        self.assertEqual(len(ids), len(set(ids)), "待补写事件重复进入日志")

    def test_log_failure_after_file_steps_blocks_finalization_and_resumes(self):
        self.init()
        self.collect(self.draft())
        draft = self.draft()
        draft["research"]["summary"] = "本次新研究摘要"
        plan = self.update(draft, apply=False)
        data = json.loads(plan.read_text(encoding="utf-8"))
        append = history._append_event
        def fail_file_event(root, state, event):
            if event["phase"] == "文件变更":
                raise OSError("写入后日志故障")
            return append(root, state, event)
        with patch.object(history, "_append_event", side_effect=fail_file_event):
            with self.assertRaises(atlas_fs.AtlasError) as raised:
                atlas_execution.apply_plan(plan, data["plan_id"])
        journal = json.loads((self.library / f".atlas/journal/{data['plan_id']}.json").read_text(encoding="utf-8"))
        self.assertEqual(len(journal["completed"]), len(data["operations"]))
        self.assertFalse(journal["finished"])
        self.assertEqual(raised.exception.details["logging"]["status"], "failed")
        first_completed = list(journal["completed"])
        applied = self.apply(plan)
        for index in first_completed:
            name = data["operations"][index]["path"]
            self.assertEqual(atlas_fs.state_of(self.library / name), data["operations"][index]["after"])
        task_id = applied["logging"]["task_id"]
        rows = [row for row in events(self.library) if row["task_id"] == task_id]
        self.assertEqual(rows[-1]["outcome"], "success")

    def test_auto_commit_tracks_logs_and_keeps_git_outcome_separate(self):
        self.init_git()
        self.enable_auto_commit()
        self.collect(self.draft())
        tracked = self.git("ls-files", ".atlas/logs").stdout
        self.assertTrue(tracked)
        self.assertTrue(any(row.get("results", {}).get("git", {}).get("status") == "committed"
                            for row in events(self.library)))
        self.assertEqual(self.git("status", "--porcelain").stdout, b"", "收尾结果只写执行记录")

    def test_batch_commits_once_and_finished_task_can_be_read_again(self):
        self.init_git()
        self.enable_auto_commit()
        before = self.git("rev-parse", "HEAD").stdout.strip()
        task = self.call("task-start", "--library", self.library, "--kind", "collect", "--summary", "批量收录")
        task_id = task["task_id"]
        for slug in ("first", "second"):
            draft = self.write_json(f"{slug}-draft.json", self.draft(slug))
            plan_path = self.work / f"{slug}-plan.json"
            plan = self.call("collect-plan", "--library", self.library, "--draft", draft, "--out", plan_path)
            apply = ("apply", "--plan", plan_path, "--approved", plan["plan_id"], "--task-id", task_id)
            self.assertEqual(self.call(*apply)["git"]["status"], "pending")
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), before)
        finish = ("task-finish", "--library", self.library, "--task-id", task_id,
                  "--outcome", "partial", "--summary", "两项已经验收，第三项来源不可用")
        result = self.call(*finish)
        self.assertEqual(result["git"]["status"], "committed")
        self.assertEqual(self.git("rev-list", "--count", before.decode("ascii") + "..HEAD").stdout.strip(), b"1")
        self.assertEqual(self.call(*finish)["git"]["commit"], result["git"]["commit"])
        self.assertEqual(self.call(*apply)["git"]["commit"], result["git"]["commit"])
        self.assertEqual(self.git("status", "--porcelain").stdout, b"")

    def test_git_resumes_if_commit_landed_before_task_result(self):
        self.init_git()
        self.enable_auto_commit()
        draft = self.write_json("git-crash-draft.json", self.draft())
        plan_path = self.work / "git-crash-plan.json"
        plan = self.call("collect-plan", "--library", self.library, "--draft", draft, "--out", plan_path)
        with patch.object(history, "_finish_state", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                atlas_execution.apply_plan(plan_path, plan["plan_id"])
        saved = self.git("rev-parse", "HEAD").stdout.strip()
        self.assertEqual(self.apply(plan_path)["git"]["commit"].encode("ascii"), saved)
        self.assertEqual(self.git("status", "--porcelain").stdout, b"")

    def test_existing_unstaged_change_to_shared_state_stays_out_of_commit(self):
        self.init_git()
        self.enable_auto_commit()
        before = self.git("rev-parse", "HEAD").stdout
        shared = self.library / ".atlas/state.json"
        original = shared.read_bytes() + b"\n"
        shared.write_bytes(original)
        draft = self.write_json("baseline-draft.json", self.draft())
        plan_path = self.work / "baseline-plan.json"
        plan = self.call("collect-plan", "--library", self.library, "--draft", draft, "--out", plan_path)
        result = self.apply(plan_path, ok=False)
        self.assertEqual(result["git"]["status"], "failed")
        self.assertEqual(result["git"]["path"], ".atlas/state.json")
        self.assertEqual(self.git("rev-parse", "HEAD").stdout, before)
        saved = self.library / f".atlas/backups/{plan['plan_id']}/replaced/.atlas/state.json"
        self.assertEqual(saved.read_bytes(), original)

    def test_git_failure_does_not_misreport_resource_failure(self):
        self.init_git()
        self.collect(self.draft())
        self.enable_auto_commit()
        draft = self.draft()
        draft["research"]["summary"] = "已更新但提交失败"
        plan = self.update(draft, apply=False)
        data = json.loads(plan.read_text(encoding="utf-8"))
        with patch.object(atlas_fs, "git_commit", side_effect=atlas_fs.AtlasError("模拟提交失败")):
            with self.assertRaises(atlas_fs.AtlasError) as raised:
                atlas_execution.apply_plan(plan, data["plan_id"])
        self.assertEqual(raised.exception.details["resources"]["status"], "success")
        self.assertEqual(raised.exception.details["git"]["status"], "failed")
        self.assertTrue((self.library / f".atlas/backups/{data['plan_id']}/replaced").exists())
        task_id = raised.exception.details["logging"]["task_id"]
        rows = [row for row in events(self.library) if row["task_id"] == task_id]
        self.assertEqual(rows[-1]["results"]["git"]["status"], "failed")

    def test_only_git_covered_finished_backups_are_recycled(self):
        self.init_git()
        resource = self.collect(self.draft())
        self.git("add", ".")
        self.git("commit", "-m", "saved original research")
        old_report = (resource / "report.md").read_bytes()
        self.enable_auto_commit()
        draft = self.draft()
        draft["research"]["summary"] = "更新后的研究"
        result = self.update(draft)
        moved = result["recycle"]["moved"]
        report = next(row for row in moved if row["source"].endswith("report.md"))
        self.assertEqual(Path(report["destination"]).read_bytes(), old_report)
        self.assertFalse(Path(report["source"]).exists())
        self.assertTrue(Path(result["recycle"]["manifest"]).is_file())
        # 已结束计划不再依赖被回收的旧版副本，重复 apply 仍幂等。
        self.assertEqual(self.apply(self.work / "update-plan.json")["status"], "already_applied")

    def test_uncommitted_and_incomplete_backups_are_retained(self):
        self.init_git()
        resource = self.collect(self.draft())
        self.git("add", ".")
        self.git("commit", "-m", "saved original research")
        report = resource / "report.md"
        raw = report.read_bytes() + b"\nUncommitted user note.\n"
        report.write_bytes(raw)
        plan = self.work / "rebuild.json"
        self.call("reindex-plan", "--library", self.library, "--out", plan,
                  "--preserve-and-rebuild", "编程/sample/report.md")
        result = self.apply(plan)
        saved = Path(result["backup"]) / "replaced/编程/sample/report.md"
        self.assertEqual(saved.read_bytes(), raw)
        self.assertTrue(any(row["path"] == str(saved) for row in result["recycle"]["retained"]))
        journal = Path(result["journal"])
        value = json.loads(journal.read_text(encoding="utf-8"))
        value["finished"] = False
        journal.write_text(json.dumps(value), encoding="utf-8")
        cleanup = self.call("recycle-backups", "--library", self.library)
        self.assertTrue(any("未结束" in row["reason"] for row in cleanup["retained"]))
        self.assertEqual(saved.read_bytes(), raw)

    def test_recycle_rejects_library_destination(self):
        self.init_git()
        self.collect(self.draft())
        draft = self.draft()
        draft["research"]["summary"] = "替换生成物"
        self.update(draft)
        config = dict(self.config)
        config["storage"] = {"recycle_root": str(self.library / "recycle")}
        with self.assertRaises(atlas_fs.AtlasError):
            atlas_backups.recycle_backups(self.library, config)
        self.assertFalse((self.library / "recycle").exists())

    def test_manual_research_and_apply_share_one_task(self):
        self.init()
        task = self.call("task-start", "--library", self.library, "--kind", "collect", "--summary", "完整研究与验证")
        draft = self.write_json("draft.json", self.draft())
        plan_path = self.work / "plan.json"
        plan = self.call("collect-plan", "--library", self.library, "--draft", draft, "--out", plan_path)
        self.call("apply", "--plan", plan_path, "--approved", plan["plan_id"], "--task-id", task["task_id"])
        self.call("task-finish", "--library", self.library, "--task-id", task["task_id"], "--outcome", "success", "--summary", "来源与产物已验证")
        rows = [row for row in events(self.library) if row["task_id"] == task["task_id"]]
        self.assertEqual(sum(row["phase"] == "任务开始" for row in rows), 1)
        self.assertEqual(rows[-1]["summary"], "来源与产物已验证")

    def test_unborn_git_keeps_all_backups(self):
        self.config["git"]["enabled"] = True
        self.init()
        self.collect(self.draft())
        draft = self.draft()
        draft["research"]["summary"] = "尚未建立 Git 快照的更新"
        result = self.update(draft)
        self.assertEqual(result["recycle"]["status"], "retained")
        self.assertIn("尚无可达提交", result["recycle"]["reason"])
        self.assertNotIn("保留 0 项", history.result_text(result["recycle"]))
        self.assertTrue((Path(result["backup"]) / "replaced/编程/sample/report.md").is_file())
        self.assertFalse((self.work / "recycle").exists())

    def test_concurrent_log_writers_preserve_all_events(self):
        def run_task(index):
            task = history.begin(self.library, "collect", f"并行研究 {index}")
            history.finish(self.library, task["task_id"], "success", f"完成 {index}")
            return task["task_id"]
        with ThreadPoolExecutor(max_workers=3) as workers:
            task_ids = list(workers.map(run_task, range(6)))
        rows = events(self.library)
        self.assertEqual(len(rows), 12)
        for task_id in task_ids:
            self.assertEqual([row["outcome"] for row in rows if row["task_id"] == task_id], ["started", "success"])

    def test_recovery_material_survives_recycle_log_failure(self):
        self.init_git()
        resource = self.collect(self.draft())
        self.git("add", ".")
        self.git("commit", "-m", "saved research")
        draft = self.draft()
        draft["research"]["summary"] = "更新后日志故障"
        plan = self.update(draft, apply=False)
        data = json.loads(plan.read_text(encoding="utf-8"))
        original = (resource / "report.md").read_bytes()
        append = history._append_event
        def fail_recycle(root, state, event):
            if event["phase"] == "准备回收备份":
                raise OSError("回收日志无法写入")
            return append(root, state, event)
        with patch.object(history, "_append_event", side_effect=fail_recycle):
            with self.assertRaises(atlas_fs.AtlasError) as raised:
                atlas_execution.apply_plan(plan, data["plan_id"])
        saved = self.library / f".atlas/backups/{data['plan_id']}/replaced/编程/sample/report.md"
        self.assertEqual(saved.read_bytes(), original)
        self.assertEqual(raised.exception.details["resources"]["status"], "success")
        result = self.apply(plan)
        self.assertEqual(result["resources"]["status"], "success")
        self.assertTrue(any(row["source"] == str(saved) for row in result["recycle"]["moved"]))

    def test_crash_after_files_keeps_original_attribute_baseline(self):
        self.init()
        draft = self.write_json("crash-draft.json", self.draft())
        plan_path = self.work / "crash-plan.json"
        self.call("collect-plan", "--library", self.library, "--draft", draft, "--out", plan_path)
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        record = history.record
        def crash_before_summary(root, task_id, phase, *args, **kwargs):
            if phase == "资源处理":
                raise KeyboardInterrupt("模拟所有文件写完后进程退出")
            return record(root, task_id, phase, *args, **kwargs)
        with patch.object(history, "record", side_effect=crash_before_summary):
            with self.assertRaises(KeyboardInterrupt):
                atlas_execution.apply_plan(plan_path, plan["plan_id"])
        self.apply(plan_path)
        rows = [row for row in events(self.library) if row["task_id"] == plan["plan_id"]]
        self.assertFalse(any(row["phase"] == "执行前观察" and row.get("changes") for row in rows),
                         "自己的中断写入不能被解释为外部修改")
        summary = next(row for row in rows if row["phase"] == "资源处理")
        fields = summary["changes"][0]["fields"]
        self.assertEqual(fields["title"], {"before": None, "after": "测试资源 sample"})

    def test_recycle_log_failure_reports_files_already_moved(self):
        self.init_git()
        self.collect(self.draft())
        self.git("add", ".")
        self.git("commit", "-m", "saved research")
        draft = self.draft()
        draft["research"]["summary"] = "验证移动后的日志故障"
        plan_path = self.update(draft, apply=False)
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        append = history._append_event
        def fail_after_move(root, state, event):
            if event["phase"] == "备份已移入回收目录":
                raise OSError("移动已完成，日志写入失败")
            return append(root, state, event)
        with patch.object(history, "_append_event", side_effect=fail_after_move):
            with self.assertRaises(atlas_fs.AtlasError) as raised:
                atlas_execution.apply_plan(plan_path, plan["plan_id"])
        result = raised.exception.details["recycle"]
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["moved"]), 1)
        moved = result["moved"][0]
        self.assertFalse(Path(moved["source"]).exists())
        self.assertEqual(atlas_fs.state_of(Path(moved["destination"])), moved["git"]["fingerprint"])
        self.assertTrue(Path(result["manifest"]).is_file())
        self.assertEqual(raised.exception.details["resources"]["status"], "success")
        self.apply(plan_path)
        moved_events = [row for row in events(self.library) if row["phase"] == "备份已移入回收目录"
                        and row["results"]["recycle"]["destination"] == moved["destination"]]
        self.assertEqual(len(moved_events), 1)

    def test_resume_without_argument_preserves_outer_task_ownership(self):
        self.init()
        task = self.call("task-start", "--library", self.library, "--kind", "collect", "--summary", "研究和验证尚待完成")
        task_files = set((self.library / ".atlas/journal/tasks").glob("*.json"))
        draft_path = self.write_json("outer-draft.json", self.draft())
        draft_bytes = draft_path.read_bytes()
        plan_path = self.work / "outer-plan.json"
        self.call("collect-plan", "--library", self.library, "--draft", draft_path, "--out", plan_path)
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        execute = atlas_fs.execute_step
        def fail_after_step(*args, **kwargs):
            execute(*args, **kwargs)
            raise OSError("中断外层管理任务的文件应用")
        with patch.object(atlas_fs, "execute_step", side_effect=fail_after_step):
            with self.assertRaises(atlas_fs.AtlasError):
                atlas_execution.apply_plan(plan_path, plan["plan_id"], task_id=task["task_id"])
        draft_path.write_bytes(draft_bytes + b"\n")
        self.apply(plan_path, ok=False)
        self.assertTrue(atlas_fs.read_json(history.task_path(self.library, task["task_id"]))["active"])
        draft_path.write_bytes(draft_bytes)
        result = self.apply(plan_path)
        self.assertEqual(result["logging"]["task_id"], task["task_id"])
        self.assertEqual(set((self.library / ".atlas/journal/tasks").glob("*.json")), task_files,
                         "挂接既有任务不能按操作类型或摘要另建任务")
        self.assertTrue(atlas_fs.read_json(history.task_path(self.library, task["task_id"]))["active"])
        self.assertFalse(any(row["phase"] == "任务结束" for row in events(self.library) if row["task_id"] == task["task_id"]))
        self.call("task-finish", "--library", self.library, "--task-id", task["task_id"], "--outcome", "success", "--summary", "验证完成")
        self.assertFalse(atlas_fs.read_json(history.task_path(self.library, task["task_id"]))["active"])

    def test_completed_step_without_log_is_recovered_exactly_once(self):
        self.init()
        draft_path = self.write_json("step-draft.json", self.draft())
        plan_path = self.work / "step-plan.json"
        self.call("collect-plan", "--library", self.library, "--draft", draft_path, "--out", plan_path)
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        journal_path = self.library / f".atlas/journal/{plan['plan_id']}.json"
        write = atlas_fs.atomic_write
        def crash_after_checkpoint(path, data, *args, **kwargs):
            write(path, data, *args, **kwargs)
            if path == journal_path:
                journal = json.loads(data)
                if journal["completed"] == [0] and journal["pending"] is None:
                    raise KeyboardInterrupt("完成步骤已落盘，日志尚未登记")
        with patch.object(atlas_fs, "atomic_write", side_effect=crash_after_checkpoint):
            with self.assertRaises(KeyboardInterrupt):
                atlas_execution.apply_plan(plan_path, plan["plan_id"])
        target = self.library / plan["operations"][0]["path"]
        completed_bytes = target.read_bytes()
        self.apply(plan_path)
        self.apply(plan_path)
        self.assertEqual(target.read_bytes(), completed_bytes)
        records = [row for row in events(self.library) if row.get("plan_id") == plan["plan_id"]
                   and any(item["path"] == plan["operations"][0]["path"] for item in row.get("files", []))]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["phase"], "文件变更")

    def test_failure_log_reports_pending_file_that_was_written(self):
        self.init()
        self.collect(self.draft())
        draft = self.draft()
        draft["research"]["summary"] = "报告已经写入，但步骤确认前发生中断。"
        plan_path = self.update(draft, apply=False)
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        execute = atlas_fs.execute_step
        report_name = "编程/sample/report.md"

        def interrupt_after_report(root, plan_id, operation, work):
            result = execute(root, plan_id, operation, work)
            if operation["path"] == report_name:
                raise OSError("隔离测试在报告写入后、完成检查点前中断")
            return result

        with patch.object(atlas_fs, "execute_step", side_effect=interrupt_after_report):
            with self.assertRaises(atlas_fs.AtlasError):
                atlas_execution.apply_plan(plan_path, plan["plan_id"])
        self.assertIn(draft["research"]["summary"], (self.library / report_name).read_text(encoding="utf-8"))
        failures = [row for row in events(self.library)
                    if row.get("plan_id") == plan["plan_id"] and row["outcome"] in {"failed", "partial"}]
        self.assertTrue(any(file["path"] == report_name for row in failures for file in row.get("files", [])),
                        "失败日志必须说明已经落盘但仍待核实的报告变更")
        self.apply(plan_path)
        completed = [row for row in events(self.library)
                     if row.get("plan_id") == plan["plan_id"] and row["phase"] == "文件变更"
                     and any(file["path"] == report_name for file in row.get("files", []))]
        self.assertEqual(len(completed), 1)

    def test_log_written_before_checkpoint_is_not_duplicated_next_day(self):
        task = history.begin(self.library, "collect", "检查跨日幂等补记")
        save = history._save
        def crash_before_final_state(root, state):
            if not state.get("pending_event") and "one-step" in state.get("recorded_keys", {}):
                raise KeyboardInterrupt("日志已写，去重标记尚未落盘")
            return save(root, state)
        with patch.object(history, "now", return_value=datetime(2026, 11, 16, 23, 59, tzinfo=history.SHANGHAI)):
            with patch.object(history, "_save", side_effect=crash_before_final_state):
                with self.assertRaises(KeyboardInterrupt):
                    history.record(self.library, task["task_id"], "文件变更", "success", "原始结果", event_key="one-step")
        with patch.object(history, "now", return_value=datetime(2026, 11, 17, 0, 1, tzinfo=history.SHANGHAI)):
            history.record(self.library, task["task_id"], "文件变更", "success", "补记同一步骤", event_key="one-step")
        rows = [row for row in events(self.library) if row.get("event_key") == "one-step"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["summary"], "原始结果")
        self.assertTrue(rows[0]["time"].startswith("2026-11-16T23:59"))

    def pending_git_backups(self):
        self.init_git()
        self.collect(self.draft())
        self.git("add", ".")
        self.git("commit", "-m", "saved versions for recycle faults")
        draft = self.draft()
        draft["research"]["summary"] = "制造待回收副本"
        with patch.object(atlas_backups, "recycle_backups", return_value={"status": "retained", "moved": [], "retained": [], "errors": []}):
            path = self.update(draft, apply=False)
            plan = json.loads(path.read_text(encoding="utf-8"))
            atlas_execution.apply_plan(path, plan["plan_id"])
        return plan

    def test_standalone_recycle_final_log_failure_keeps_actual_progress(self):
        self.pending_git_backups()
        append = history._append_event
        def fail_final_summary(root, state, event):
            if event["phase"] == "回收结果":
                raise OSError("最终回收日志不可写")
            return append(root, state, event)
        with patch.object(history, "_append_event", side_effect=fail_final_summary):
            with self.assertRaises(history.HistoryWriteError) as raised:
                history.recycle_library(self.library, self.config)
        result = raised.exception.details["recycle"]
        self.assertEqual(result["status"], "recycled")
        self.assertTrue(result["moved"])
        self.assertTrue(Path(result["manifest"]).is_file())
        self.assertEqual(raised.exception.details["logging"], "failed")
        for moved in result["moved"]:
            self.assertEqual(atlas_fs.state_of(Path(moved["destination"])), moved["git"]["fingerprint"])

    def test_git_query_timeout_preserves_prior_recycle_progress(self):
        plan = self.pending_git_backups()
        versions = atlas_backups.git_versions
        calls = 0
        def timeout_on_second_file(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise subprocess.TimeoutExpired("git", 60)
            return versions(*args, **kwargs)
        with patch.object(atlas_backups, "git_versions", side_effect=timeout_on_second_file):
            result = atlas_backups.recycle_backups(self.library, self.config, plan_ids=[plan["plan_id"]])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["moved"]), 1)
        self.assertTrue(result["errors"])
        self.assertTrue(Path(result["manifest"]).is_file())
        moved = result["moved"][0]
        self.assertFalse(Path(moved["source"]).exists())
        self.assertEqual(atlas_fs.state_of(Path(moved["destination"])), moved["git"]["fingerprint"])
