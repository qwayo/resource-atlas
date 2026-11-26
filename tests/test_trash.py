"""隔离回收、续跑、到期保全和入口同步。"""

from datetime import timedelta
from errno import EXDEV
import json
import os
from pathlib import Path
from unittest.mock import patch

from test_atlas import AtlasTestSupport, frontmatter

import atlas_fs as fs
import atlas_history as history
from atlas_search import search
import atlas_trash as trash


class TrashTests(AtlasTestSupport):
    def catalog(self):
        return json.loads((self.library / ".atlas/catalog.json").read_text(encoding="utf-8"))["resources"]

    def test_archive_follows_views_and_restores_alongside_new_resource(self):
        self.init()
        source = self.work / "source.md"
        source.write_text("隔离原文", encoding="utf-8")
        draft = self.draft()
        draft["metadata"]["fav"] = True
        draft["originals"] = [{"path": str(source)}]
        resource = self.collect(draft)
        identifier = frontmatter(resource / "brief.md")["id"]
        (resource / "手写.md").write_text("用户补写", encoding="utf-8")
        archived = trash.trash_resource(self.library, identifier)
        listing = trash.list_trash(self.library)
        self.assertFalse(resource.exists())
        self.assertTrue(source.exists())
        self.assertEqual(self.catalog(), [])
        self.assertEqual(search(self.library, "sample")["results"], [])
        self.assertEqual(listing["entries"][0]["days_remaining"], 30)
        self.assertEqual(listing["operations"][0]["task_id"], archived["task_id"])
        duplicate = self.write_json("duplicate-draft.json", draft)
        result = self.call("collect-plan", "--library", self.library, "--draft", duplicate, "--out", self.work / "dup.json")
        self.assertEqual(result["status"], "restore_candidate")
        self.assertEqual(result["candidates"][0]["entry_id"], archived["entry_id"])

        self.collect(self.draft("another"), "another")
        trash.restore_resource(self.library, archived["entry_id"])
        self.assertEqual((resource / "手写.md").read_text(encoding="utf-8"), "用户补写")
        restored = next(row for row in self.catalog() if row["id"] == identifier)
        self.assertTrue(restored["fav"])
        self.assertTrue(restored["documents"]["report"].endswith("report.md"))
        self.assertEqual(len(self.catalog()), 2)
        self.assertEqual(search(self.library, "sample")["results"][0]["id"], identifier)
        self.assertEqual(trash.list_trash(self.library)["entries"], [])

    def test_restore_reports_conflict_and_preserves_archive(self):
        self.init()
        resource = self.collect(self.draft())
        identifier = frontmatter(resource / "brief.md")["id"]
        entry = trash.trash_resource(self.library, identifier)
        resource.mkdir(parents=True, exist_ok=True)
        occupied = resource / "在用.txt"
        occupied.write_text("保留内容", encoding="utf-8")
        with self.assertRaisesRegex(fs.AtlasError, "位置已被占用"):
            trash.restore_resource(self.library, entry["entry_id"])
        self.assertEqual(occupied.read_text(encoding="utf-8"), "保留内容")
        listing = trash.list_trash(self.library)
        self.assertEqual(listing["entries"][0]["entry_id"], entry["entry_id"])
        self.assertEqual(listing["operations"][0]["outcome"], "failed")

    def test_retry_after_move_uses_original_plan(self):
        self.init()
        resource = self.collect(self.draft())
        identifier = frontmatter(resource / "brief.md")["id"]
        execute_step = fs.execute_step

        def interrupted(root, plan_id, operation, work):
            execute_step(root, plan_id, operation, work)
            if operation.get("resource_transfer") == "trash":
                raise OSError("隔离中断")

        with patch.object(fs, "execute_step", interrupted):
            with self.assertRaises(fs.AtlasError):
                trash.trash_resource(self.library, identifier)
        self.assertFalse(resource.exists())
        result = trash.trash_resource(self.library, identifier)
        self.assertEqual(trash.trash_resource(self.library, identifier)["task_id"], result["task_id"])
        self.assertEqual(len(trash.list_trash(self.library)["entries"]), 1)
        self.assertEqual(len(trash.list_trash(self.library)["operations"]), 1)

    def test_expiry_moves_archive_outside_library_and_keeps_history(self):
        self.init()
        resource = self.collect(self.draft())
        identifier = frontmatter(resource / "brief.md")["id"]
        then = history.now() - timedelta(days=30)
        with patch.object(history, "now", return_value=then):
            archived = trash.trash_resource(self.library, identifier)
        entry_id = archived["entry_id"]
        with self.assertRaisesRegex(fs.AtlasError, "超过恢复期限"):
            trash.restore_resource(self.library, entry_id)
        self.assertEqual(trash.purge_expired(self.library)["moved"], 1)
        target = self.work / "recycle" / f"library-trash-{entry_id}" / "archive" / "brief.md"
        self.assertEqual(frontmatter(target)["id"], identifier)
        self.assertEqual(trash.list_trash(self.library)["entries"], [])
        self.assertEqual(trash.list_trash(self.library)["operations"][0]["id"], identifier)

    def test_cross_volume_expiry_resumes_after_destination_is_verified(self):
        self.init()
        resource = self.collect(self.draft())
        identifier = frontmatter(resource / "brief.md")["id"]
        then = history.now() - timedelta(days=30)
        with patch.object(history, "now", return_value=then):
            entry_id = trash.trash_resource(self.library, identifier)["entry_id"]
        source = self.library / ".atlas/trash" / entry_id
        target = self.work / "recycle" / f"library-trash-{entry_id}"
        rename, unlink = os.rename, Path.unlink

        def cross_volume(origin, destination):
            if origin == source:
                raise OSError(EXDEV, "隔离跨盘测试")
            return rename(origin, destination)

        def interrupted(path, *args, **kwargs):
            if path == source / "archive/report.md":
                raise OSError("隔离中断")
            return unlink(path, *args, **kwargs)

        with patch.object(os, "rename", cross_volume), patch.object(Path, "unlink", interrupted):
            with self.assertRaisesRegex(OSError, "隔离中断"):
                trash.purge_expired(self.library)
        self.assertEqual(frontmatter(target / "archive/brief.md")["id"], identifier)
        self.assertEqual(trash.purge_expired(self.library)["moved"], 1)
        self.assertFalse(source.exists())
