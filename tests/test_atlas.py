"""隔离资料库集成测试；测试产物保留在 ATLAS_TEST_ROOT，不做永久清理。"""
from __future__ import annotations

import hashlib
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
import uuid
from unittest.mock import patch

import yaml


REPO = Path(__file__).resolve().parents[1]
PROJECT = REPO / "skills" / "resource-atlas"
sys.path.insert(0, str(PROJECT / "scripts"))

import atlas_execution

def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frontmatter(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8-sig").split("---", 2)[1])


class AtlasTestSupport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        location = os.environ.get("ATLAS_TEST_ROOT")
        if not location:
            raise RuntimeError("请将 ATLAS_TEST_ROOT 设置为隔离任务目录；测试不会清理该目录")
        cls.run_root = Path(location).resolve() / ("run-" + uuid.uuid4().hex[:10])
        cls.run_root.mkdir(parents=True)

    def setUp(self):
        self.work = self.run_root / self._testMethodName
        self.work.mkdir()
        self.library = self.work / "library"
        self.skill = self.work / "技能目录"
        shutil.copytree(PROJECT / "scripts", self.skill / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(PROJECT / "assets", self.skill / "assets")
        self.cli = self.skill / "scripts/atlas.py"
        skill_patch = patch("atlas_store.SKILL", self.skill)
        skill_patch.start()
        self.addCleanup(skill_patch.stop)
        self.env = os.environ.copy()
        self.env.update(TEMP=str(self.work), TMP=str(self.work), PYTHONDONTWRITEBYTECODE="1",
                        RESOURCE_ATLAS_CONFIG_DIR=str(self.work / "atlas-config"))
        self.config = yaml.safe_load((PROJECT / "assets/default-config.yaml").read_text(encoding="utf-8"))
        self.config["git"]["enabled"] = False
        self.config["storage"]["temp_root"] = str(self.work / "temp")
        self.config["storage"]["recycle_root"] = str(self.work / "recycle")

    def call(self, *args, ok=True, cwd=None):
        process = subprocess.run([sys.executable, str(self.cli), *map(str, args)], cwd=cwd or self.work,
                                 env=self.env, text=True, encoding="utf-8", capture_output=True)
        if ok:
            self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        else:
            self.assertNotEqual(process.returncode, 0, process.stdout + process.stderr)
        try:
            return json.loads(process.stdout)
        except json.JSONDecodeError:
            self.fail("CLI 未返回 JSON: " + process.stdout + process.stderr)

    def write_json(self, name, data):
        path = self.work / name
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def init(self):
        candidate = self.work / "config.yaml"
        candidate.write_text(yaml.safe_dump(self.config, allow_unicode=True), encoding="utf-8")
        plan = self.work / "init.json"
        self.call("init-plan", "--library", self.library, "--config", candidate, "--out", plan)
        self.assertFalse(self.library.exists(), "规划阶段修改了待初始化的库")
        self.apply(plan)

    def apply(self, plan, ok=True, approved=None):
        plan_id = json.loads(Path(plan).read_text(encoding="utf-8"))["plan_id"]
        return self.call("apply", "--plan", plan, "--approved", approved or plan_id, ok=ok)

    def draft(self, slug="sample", mode="full", types=None):
        return {
            "mode": mode, "slug": slug,
            "metadata": {"title": "测试资源 " + slug, "domain": "编程", "types": types or ["Skill", "CLI"],
                         "source": "https://example.com/" + slug, "fav": False, "tags": []},
            "research": {
                "schema_version": 1, "summary": "用于验证隔离资料处理的资源。", "analogy": "像一份附带出处的档案。",
                "use_when": ["隔离验证"], "prerequisites": ["本地可读"], "limitations": ["仅测试资料，不是真实项目研究"],
                "sources": [{"id": "s1", "label": "测试来源", "location": "https://example.com/" + slug,
                             "kind": "user-input", "observed_at": "2026-11-15", "note": "测试来源对应关系"}],
                "items": [{"id": "entry", "name": "entry/", "kind": "directory", "summary": "测试入口", "description": "有来源的测试说明",
                           "use_when": "验收时", "size_bytes": None, "size_note": "未测量", "source_ids": ["s1"]}]
            }, "originals": [], "assets": []
        }

    def collect(self, draft, name="collect", adopt=None):
        draft_path = self.write_json(name + "-draft.json", draft)
        plan = self.work / (name + ".json")
        args = ["collect-plan", "--library", self.library, "--draft", draft_path, "--out", plan]
        if adopt:
            args.extend(["--adopt", adopt])
        self.call(*args)
        self.apply(plan)
        return self.library / draft["metadata"]["domain"] / draft["slug"]

    def snapshot(self):
        if not self.library.exists():
            return {}
        return {p.relative_to(self.library).as_posix(): digest(p) for p in self.library.rglob("*") if p.is_file() and ".git" not in p.parts}


class AtlasIntegrationTests(AtlasTestSupport):
    def test_plan_requires_matching_approval_and_no_prewrite(self):
        plan = self.work / "init.json"
        config = self.work / "config.yaml"
        config.write_text(yaml.safe_dump(self.config), encoding="utf-8")
        self.call("init-plan", "--library", self.library, "--config", config, "--out", plan)
        self.assertFalse(self.library.exists())
        self.apply(plan, ok=False, approved="not-the-reviewed-plan")
        self.assertFalse(self.library.exists())
        self.apply(plan)
        self.assertTrue((self.library / ".atlas/config.yaml").is_file())
        self.assertTrue((self.library / "INDEX.md").is_file())

    def test_light_article_preserves_original_and_user_properties(self):
        self.init()
        article = self.work / "article.md"
        raw = b"---\ntitle: Original\nfav: true\ncreated: 2021-01-02\n---\n\nOriginal content.\n"
        article.write_bytes(raw)
        draft = self.draft("article", "light", ["文章"])
        draft["metadata"].update(fav=True, created="2021-01-02", author=["author"], custom_user_field="keep")
        draft["originals"] = [{"path": str(article), "note": "原始文章"}]
        resource = self.collect(draft)
        self.assertEqual(article.read_bytes(), raw)
        originals = [p for p in (resource / "original").rglob("*") if p.is_file() and p.read_bytes() == raw]
        self.assertTrue(originals, "未找到逐字节保留的原件")
        self.assertFalse((resource / "report.md").exists())
        self.assertFalse((resource / "research.json").exists())
        brief = resource / "brief.md"
        metadata = frontmatter(brief)
        self.assertIs(metadata["fav"], True)
        self.assertEqual(metadata["custom_user_field"], "keep")
        self.assertEqual(str(metadata["created"]), "2021-01-02")
        with brief.open("a", encoding="utf-8") as stream:
            stream.write("\n用户自写段落，请保留。\n")
        before = brief.read_bytes()
        plan = self.work / "reindex.json"
        self.call("reindex-plan", "--library", self.library, "--out", plan)
        self.apply(plan)
        self.assertEqual(brief.read_bytes(), before)
        self.assertFalse((resource / "report.md").exists())

    def test_full_report_metadata_and_sources(self):
        self.init()
        draft = self.draft()
        draft["metadata"]["title"] = '资源 </script><script>window.ATTACK=1</script>'
        resource = self.collect(draft)
        report = (resource / "report.md").read_text(encoding="utf-8")
        self.assertNotIn("</script><script>window.ATTACK", report)
        self.assertIn("## 结构与能力", report)
        self.assertIn("(brief.md)", report)
        self.assertIn("(report.md)", (resource / "brief.md").read_text(encoding="utf-8"))
        self.assertFalse((resource / "report.html").exists())
        research = json.loads((resource / "research.json").read_text(encoding="utf-8"))
        self.assertEqual(research["sources"][0]["id"], "s1")
        self.assertNotIn("fav", research)
        self.call("validate", "--library", self.library)

    def test_stale_input_and_tampered_plan_stop_before_writing(self):
        self.init()
        original = self.work / "source.txt"
        original.write_text("before", encoding="utf-8")
        draft = self.draft()
        draft["originals"] = [{"path": str(original), "note": "input"}]
        draft_path = self.write_json("draft.json", draft)
        plan = self.work / "collect.json"
        self.call("collect-plan", "--library", self.library, "--draft", draft_path, "--out", plan)
        before = self.snapshot()
        original.write_text("after", encoding="utf-8")
        rejected = self.apply(plan, ok=False)
        after_rejection = self.snapshot()
        changed = {name for name in before.keys() | after_rejection.keys() if before.get(name) != after_rejection.get(name)}
        self.assertTrue(changed)
        self.assertTrue(all(name.startswith((".atlas/logs/", ".atlas/journal/tasks/", ".atlas/journal/history/details/")) for name in changed),
                        "过期计划只能留下失败日志，不能修改资源")
        self.assertEqual(rejected["logging"]["status"], "recorded")
        tampered = json.loads(plan.read_text(encoding="utf-8"))
        tampered["summary"] = "changed after review"
        tampered_path = self.write_json("tampered.json", tampered)
        self.apply(tampered_path, ok=False)
        self.assertEqual(after_rejection, self.snapshot(), "篡改计划不能依据其库路径写入任何内容")

    def test_report_manual_edit_blocks_rebuild_without_overwrite(self):
        self.init()
        resource = self.collect(self.draft())
        report = resource / "report.md"
        with report.open("a", encoding="utf-8") as stream:
            stream.write("\n<!-- user manual edit -->\n")
        expected = report.read_bytes()
        self.call("reindex-plan", "--library", self.library, "--out", self.work / "reindex.json", ok=False)
        self.assertEqual(report.read_bytes(), expected)

    def test_update_preserves_id_properties_user_body_and_versions(self):
        self.init()
        resource = self.collect(self.draft())
        brief = resource / "brief.md"
        old = frontmatter(brief)
        text = brief.read_text(encoding="utf-8").replace("fav: false", "fav: true")
        text = "\ufeff" + text.replace("---\n", "---\n# 用户属性备注，请保留\n", 1)
        text += "\n用户补充：只用本机版本。\n"
        brief.write_text(text, encoding="utf-8")
        prefix = brief.read_bytes().split(b"<!-- atlas:generated:start -->", 1)[0]
        draft = self.draft()
        draft["metadata"].update(title="不应该覆盖用户的标题", fav=False)
        draft["research"]["summary"] = "更新后的研究结论。"
        dp = self.write_json("update-draft.json", draft)
        plan = self.work / "update.json"
        self.call("update-plan", "--library", self.library, "--resource", "编程/sample", "--draft", dp, "--out", plan)
        self.apply(plan)
        current = frontmatter(brief)
        self.assertEqual(current["id"], old["id"])
        self.assertEqual(current["title"], old["title"])
        self.assertIs(current["fav"], True)
        self.assertIn("用户补充：只用本机版本。", brief.read_text(encoding="utf-8"))
        self.assertIn("更新后的研究结论", brief.read_text(encoding="utf-8"))
        self.assertEqual(brief.read_bytes().split(b"<!-- atlas:generated:start -->", 1)[0], prefix)
        self.assertTrue(any((self.library / ".atlas/backups").rglob("brief.md")))

    def test_adopt_preserves_initial_tree(self):
        self.init()
        adopted = self.library / "编程" / "manual"
        (adopted / "nested").mkdir(parents=True)
        (adopted / "notes.txt").write_bytes(b"human notes\r\n")
        (adopted / "nested" / "data.bin").write_bytes(bytes(range(32)))
        resource = self.collect(self.draft("manual", "light", ["文档"]), adopt=adopted)
        saved_notes = list((resource / "original").rglob("notes.txt"))
        saved_data = list((resource / "original").rglob("data.bin"))
        self.assertEqual(len(saved_notes), 1)
        self.assertEqual(len(saved_data), 1)
        self.assertEqual(saved_notes[0].read_bytes(), b"human notes\r\n")
        self.assertEqual(saved_data[0].read_bytes(), bytes(range(32)))

    def test_traversal_rejected_without_writing_outside_library(self):
        self.init()
        draft = self.draft()
        draft["metadata"]["domain"] = "../escape"
        dp = self.write_json("bad-draft.json", draft)
        self.call("collect-plan", "--library", self.library, "--draft", dp, "--out", self.work / "bad.json", ok=False)
        self.assertFalse((self.work / "escape").exists())

    def test_prompt_without_images_remains_partial(self):
        self.init()
        draft = self.draft("prompt", "full", ["提示词"])
        draft["research"]["prompt_kind"] = "image"
        resource = self.collect(draft)
        research = json.loads((resource / "research.json").read_text(encoding="utf-8"))
        self.assertEqual(research["status"], "partial")
        self.assertIn("partial", json.dumps(self.call("inspect", "--library", self.library, "--detail"), ensure_ascii=False))

    def test_text_prompt_does_not_require_image(self):
        self.init()
        draft = self.draft("text-prompt", "full", ["提示词"])
        draft["research"]["prompt_kind"] = "text"
        resource = self.collect(draft)
        research = json.loads((resource / "research.json").read_text(encoding="utf-8"))
        self.assertEqual(research["status"], "complete")

    def test_committed_and_ignored_inputs_are_discovered(self):
        self.config["git"]["enabled"] = True
        self.init()
        def git(*args):
            return subprocess.run(["git", "-C", str(self.library), *args], check=True, capture_output=True, env=self.env)
        git("config", "user.name", "Atlas Test")
        git("config", "user.email", "atlas-test@example.invalid")
        (self.library / "编程/new-committed").mkdir(parents=True)
        (self.library / "编程/new-committed/note.md").write_text("human input", encoding="utf-8")
        (self.library / ".gitignore").write_text("ignored/\n", encoding="utf-8")
        git("add", ".")
        git("commit", "-m", "isolated fixture")
        self.assertEqual(git("status", "--porcelain").stdout, b"")
        (self.library / "编程/ignored").mkdir()
        (self.library / "编程/ignored/new.txt").write_text("ignored input", encoding="utf-8")
        result = json.dumps(self.call("inspect", "--library", self.library, "--detail"), ensure_ascii=False)
        self.assertIn("new-committed", result)
        self.assertIn("ignored", result)

    def test_interrupted_apply_resumes_after_written_step(self):
        self.init()
        dp = self.write_json("draft.json", self.draft())
        plan_path = self.work / "collect.json"
        self.call("collect-plan", "--library", self.library, "--draft", dp, "--out", plan_path)
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        sys.path.insert(0, str(PROJECT / "scripts"))
        import atlas_fs
        execute = atlas_fs.execute_step
        triggered = False
        def fail_after_write(*args, **kwargs):
            nonlocal triggered
            result = execute(*args, **kwargs)
            if not triggered:
                triggered = True
                raise OSError("isolated test: interrupted after side effect")
            return result
        with patch.object(atlas_fs, "execute_step", fail_after_write):
            with self.assertRaises(atlas_fs.AtlasError):
                atlas_execution.apply_plan(plan_path, plan["plan_id"])
        self.apply(plan_path)
        self.assertTrue((self.library / "编程/sample/brief.md").is_file())
        self.call("validate", "--library", self.library)
        before = self.snapshot()
        self.apply(plan_path)
        self.assertEqual(self.snapshot(), before, "重复应用已完成计划产生额外改写")

    def test_auto_commit_preserves_unrelated_staging(self):
        self.config["git"].update(enabled=True, auto_commit=False)
        self.init()
        def git(*args):
            return subprocess.run(["git", "-C", str(self.library), *args], check=True, capture_output=True, env=self.env)
        git("config", "user.name", "Atlas Test")
        git("config", "user.email", "atlas-test@example.invalid")
        git("add", ".")
        git("commit", "-m", "isolated baseline")
        config_path = self.library / ".atlas/config.yaml"
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        config["git"]["auto_commit"] = True
        config_path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
        git("add", ".atlas/config.yaml")
        git("commit", "-m", "enable isolated auto commit")
        unrelated = self.library / "unrelated.txt"
        unrelated.write_text("staged version", encoding="utf-8")
        git("add", "unrelated.txt")
        staged_before = git("show", ":unrelated.txt").stdout
        unrelated.write_text("unstaged version", encoding="utf-8")
        self.collect(self.draft())
        self.assertEqual(git("show", ":unrelated.txt").stdout, staged_before)
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "unstaged version")
        committed = git("show", "--pretty=format:", "--name-only", "HEAD").stdout.decode("utf-8")
        self.assertNotIn("unrelated.txt", committed)

    def test_cross_path_adopt_leaves_one_resource_and_keeps_original(self):
        self.init()
        legacy = self.library / "articles" / "old-folder"
        (legacy / "empty-folder").mkdir(parents=True)
        (legacy / "input.md").write_text("original content", encoding="utf-8")
        draft = self.draft("new-home", "light", ["文章"])
        resource = self.collect(draft, adopt=legacy)
        self.assertFalse(legacy.exists())
        originals = list((resource / "original").rglob("input.md"))
        self.assertEqual(len(originals), 1)
        self.assertEqual(originals[0].read_text(encoding="utf-8"), "original content")
        self.assertTrue(any((resource / "original").rglob("empty-folder")))

    def test_explicit_generated_rebuild_keeps_edited_version(self):
        self.init()
        resource = self.collect(self.draft())
        report = resource / "report.md"
        edited = report.read_bytes() + b"\n<!-- manually adjusted -->\n"
        report.write_bytes(edited)
        plan = self.work / "rebuild.json"
        self.call("reindex-plan", "--library", self.library, "--out", plan,
                  "--preserve-and-rebuild", "编程/sample/report.md")
        self.assertEqual(report.read_bytes(), edited, "规划阶段改写了手改报告")
        self.apply(plan)
        self.assertNotEqual(report.read_bytes(), edited)
        backups = [p for p in (self.library / ".atlas/backups").rglob("report.md") if p.read_bytes() == edited]
        self.assertTrue(backups, "手改版本没有留在恢复目录")

    def test_duplicate_source_returns_existing_resource_without_writes(self):
        self.init()
        self.collect(self.draft())
        draft = self.draft("another-name")
        draft["metadata"]["source"] = "https://example.com/sample"
        before = self.snapshot()
        result = self.call("collect-plan", "--library", self.library, "--draft", self.write_json("duplicate.json", draft), "--out", self.work / "duplicate-plan.json")
        self.assertEqual(result["status"], "reuse_candidate")
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.library / "编程/another-name").exists())

    def test_image_prompt_asset_copy_and_model_record(self):
        self.init()
        png = self.work / "unknown--01.png"
        png.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aJ1sAAAAASUVORK5CYII="))
        draft = self.draft("image-prompt", "full", ["提示词"])
        draft["research"]["prompt_kind"] = "image"
        draft["assets"] = [{"path": str(png), "name": png.name, "model": "unknown", "origin": "user", "source": "隔离测试图"}]
        draft["research"]["items"] = [{"id": "result", "name": "效果", "kind": "image", "summary": "测试图片", "prompt": "fixture prompt", "image": "assets/unknown--01.png", "model": "unknown", "source_ids": ["s1"]}]
        resource = self.collect(draft)
        research = json.loads((resource / "research.json").read_text(encoding="utf-8"))
        self.assertEqual(research["status"], "complete")
        self.assertEqual(research["assets"][0]["model"], "unknown")
        self.assertEqual((resource / "assets/unknown--01.png").read_bytes(), png.read_bytes())

    def test_uncited_research_item_is_not_marked_complete(self):
        self.init()
        draft = self.draft()
        draft["research"]["items"][0]["source_ids"] = []
        resource = self.collect(draft)
        research = json.loads((resource / "research.json").read_text(encoding="utf-8"))
        self.assertEqual(research["status"], "partial")

    def test_measure_reports_scope_and_incomplete_limit(self):
        folder = self.work / "measured"
        folder.mkdir()
        (folder / "a.txt").write_bytes(b"abc")
        (folder / "b.txt").write_bytes(b"12345")
        full = self.call("measure", "--path", folder, "--depth", 1)
        self.assertEqual(full["metric"], "logical_file_bytes")
        self.assertEqual(full["size_bytes"], 8)
        self.assertIs(full["complete"], True)
        partial = self.call("measure", "--path", folder, "--depth", 1, "--max-files", 1)
        self.assertIs(partial["complete"], False)

    def test_cross_adopt_copies_image_before_moving_its_source(self):
        self.init()
        old = self.library / "legacy" / "prompt-folder"
        old.mkdir(parents=True)
        png = old / "unknown--01.png"
        png.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aJ1sAAAAASUVORK5CYII="))
        expected = png.read_bytes()
        (old / "prompt.txt").write_text("fixture prompt", encoding="utf-8")
        draft = self.draft("adopted-prompt", "full", ["提示词"])
        draft["research"]["prompt_kind"] = "image"
        draft["assets"] = [{"path": str(png), "name": png.name, "model": "unknown", "origin": "user", "source": "本地fixture"}]
        resource = self.collect(draft, adopt=old)
        self.assertFalse(old.exists())
        self.assertEqual((resource / "assets/unknown--01.png").read_bytes(), expected)
        self.assertEqual(len(list((resource / "original").rglob("unknown--01.png"))), 1)
        self.call("validate", "--library", self.library)

    def test_new_content_inside_managed_resource_remains_pending(self):
        self.init()
        resource = self.collect(self.draft())
        (resource / "new-input").mkdir()
        (resource / "new-input/user-note.md").write_text("unprocessed new content", encoding="utf-8")
        result = json.dumps(self.call("inspect", "--library", self.library, "--detail"), ensure_ascii=False)
        self.assertIn("extras", result)
        plan = self.work / "reindex.json"
        self.call("reindex-plan", "--library", self.library, "--out", plan)
        self.apply(plan)
        after = json.dumps(self.call("inspect", "--library", self.library, "--detail"), ensure_ascii=False)
        self.assertIn("extras", after, "重建索引错误地把未摄入内容当作已处理")

    def test_adopt_keeps_existing_brief_user_attributes(self):
        self.init()
        old = self.library / "legacy" / "existing"
        old.mkdir(parents=True)
        original_meta = {"schema_version": 1, "id": "ra-human", "title": "Human title", "domain": "编程", "types": ["文章"],
                         "source": "https://example.com/original", "fav": True, "created": "2022-01-01", "tags": ["important"], "custom_user_field": "human"}
        (old / "brief.md").write_text("---\n" + yaml.safe_dump(original_meta, allow_unicode=True) + "---\n\nHuman body.\n", encoding="utf-8")
        resource = self.collect(self.draft("adopted", "light", ["Skill"]), adopt=old)
        actual = frontmatter(resource / "brief.md")
        for key in ("id", "title", "types", "source", "fav", "tags", "custom_user_field"):
            self.assertEqual(actual[key], original_meta[key], key)
        self.assertIn("Human body.", (resource / "brief.md").read_text(encoding="utf-8"))

    def test_article_inherits_unknown_attributes(self):
        self.init()
        source = self.work / "article.md"
        source.write_text("---\ntitle: Article\nsource: https://example.com/original-article\nfav: true\ntags: [saved]\ncreated: 2022-02-02\nrating: 4\ncustom_user_field: keep\n---\nBody.\n", encoding="utf-8")
        draft = self.draft("legacy-article", "light", ["文章"])
        draft["metadata"] = {"domain": "编程", "types": ["文章"]}
        draft["originals"] = [{"path": str(source), "note": "原文章"}]
        resource = self.collect(draft)
        metadata = frontmatter(resource / "brief.md")
        self.assertEqual(metadata["rating"], 4)
        self.assertEqual(metadata["custom_user_field"], "keep")
        self.assertIs(metadata["fav"], True)

    def test_validate_detects_missing_file_inside_original_tree(self):
        self.init()
        source = self.work / "input-tree"
        source.mkdir()
        (source / "a.txt").write_text("a", encoding="utf-8")
        (source / "b.txt").write_text("b", encoding="utf-8")
        draft = self.draft()
        draft["originals"] = [{"path": str(source), "note": "原始目录"}]
        resource = self.collect(draft)
        saved = next((resource / "original").rglob("b.txt"))
        recovery = self.work / "recoverable-test-removal"
        recovery.mkdir()
        saved.rename(recovery / "b.txt")
        result = self.call("validate", "--library", self.library, ok=False)
        self.assertFalse(result["valid"])
        self.assertIn("original", json.dumps(result, ensure_ascii=False))


class AtlasPortalStorageTests(AtlasTestSupport):
    def catalog(self):
        return json.loads((self.library / ".atlas/catalog.json").read_text(encoding="utf-8"))

    def reindex(self, name, *flags, ok=True):
        path = self.work / (name + ".json")
        result = self.call("reindex-plan", "--library", self.library, "--out", path, *flags, ok=ok)
        return path, result

    def save_state(self, path, data):
        path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    def legacy_fixture(self, *, without_portal=False):
        self.init()
        resource = self.collect(self.draft())
        (resource / "report.md").rename(self.work / "fixture-converted-report.md")
        legacy = resource / "report.html"
        raw = b"<!doctype html>\r\n<title>Legacy fixture</title>\r\n"
        legacy.write_bytes(raw)
        brief = resource / "brief.md"
        text = brief.read_bytes().replace(b"(report.md)", b"(report.html)")
        user_text = "\n用户原有简报补充。\n".encode("utf-8")
        brief.write_bytes(text + user_text)
        generated = text.split(b"<!-- atlas:generated:start -->\n", 1)[1].split(b"<!-- atlas:generated:end -->", 1)[0]
        state_path = self.library / ".atlas/state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["generated"].pop("编程/sample/report.md")
        state["generated"]["编程/sample/report.html"] = {
            "role": "report", "fingerprint": {"kind": "file", "sha256": digest(legacy), "bytes": len(raw)}}
        previous = state["resources"][frontmatter(brief)["id"]]
        previous["generated_brief"] = hashlib.sha256(generated).hexdigest()
        previous.pop("updated")
        if without_portal:
            held = self.work / "fixture-portal-outputs"
            for name in (".atlas/catalog.json", ".atlas/portal/app.js", ".atlas/portal/styles.css", ".atlas/portal/ui.js", ".atlas/portal/shared.css", "index.html", "start-atlas.py"):
                target = held / name
                target.parent.mkdir(parents=True, exist_ok=True)
                (self.library / name).rename(target)
                state["generated"].pop(name)
        self.save_state(state_path, state)
        return resource, raw, user_text

    def test_init_generates_portal_and_launcher_supports_skill_override(self):
        self.config["viewer"].update(page_size=7, obsidian_vault="测试库")
        self.init()
        catalog = self.catalog()
        self.assertEqual(catalog["schema_version"], 1)
        self.assertEqual(catalog["obsidian"], {"vaultName": "测试库"})
        self.assertEqual(catalog["page_size"], 7)
        self.assertEqual(catalog["resources"], [])
        self.assertRegex(catalog["revision"], r"^[0-9a-f]{64}$")
        self.assertIsInstance(catalog["generated_at"], str)
        state = json.loads((self.library / ".atlas/state.json").read_text(encoding="utf-8"))
        for name in (".atlas/catalog.json", ".atlas/portal/app.js", ".atlas/portal/styles.css", ".atlas/portal/ui.js", ".atlas/portal/shared.css", "index.html", "start-atlas.py"):
            self.assertEqual(state["generated"][name]["fingerprint"]["sha256"], digest(self.library / name))
        fake_skill = self.work / "覆盖的技能 & 测试"
        (fake_skill / "scripts").mkdir(parents=True)
        (fake_skill / "scripts/atlas.py").write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\n", encoding="utf-8")
        process = subprocess.run([sys.executable, str(self.library / "start-atlas.py")], cwd=self.work,
                                 env={**self.env, "RESOURCE_ATLAS_SKILL": str(fake_skill)},
                                 text=True, encoding="utf-8", capture_output=True)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(json.loads(process.stdout), ["serve", "--library", str(self.library), "--open"])
        findings = self.call("inspect", "--library", self.library, "--detail")["findings"]
        self.assertFalse(any(row["kind"] == "unprocessed_input" for row in findings), findings)

    def test_catalog_reflects_collect_and_update_without_extra_reindex(self):
        self.init()
        resource = self.collect(self.draft(mode="light"))
        row = self.catalog()["resources"][0]
        self.assertEqual((row["mode"], row["status"]), ("light", "complete"))
        self.assertEqual(row["documents"], {"brief": "编程/sample/brief.md"})
        updated = self.draft()
        updated["research"]["summary"] = "新版说明\n  覆盖 *标记* 和 <文本>。"
        updated["research"]["items"][0]["source_ids"] = []
        path = self.work / "upgrade.json"
        self.call("update-plan", "--library", self.library, "--resource", "编程/sample", "--out", path,
                  "--draft", self.write_json("upgrade-draft.json", updated))
        self.apply(path)
        revised = self.catalog()["resources"][0]
        self.assertEqual(revised["id"], row["id"])
        self.assertEqual((revised["mode"], revised["status"]), ("full", "partial"))
        self.assertEqual(revised["summary"], "新版说明 覆盖 *标记* 和 <文本>。")
        self.assertEqual(revised["documents"]["report"], "编程/sample/report.md")
        self.assertTrue((resource / "report.md").is_file())
        self.call("validate", "--library", self.library)

    def test_catalog_only_uses_file_types_and_preserves_research_fingerprints(self):
        self.init()
        resource = self.collect(self.draft())
        brief = resource / "brief.md"
        edited_brief = brief.read_bytes().replace(b"fav: false", b"fav: true") + b"\nUser note.\n"
        brief.write_bytes(edited_brief)
        report = resource / "report.md"
        edited_report = report.read_bytes() + b"\nManual report paragraph.\n"
        report.write_bytes(edited_report)
        original_state = json.loads((self.library / ".atlas/state.json").read_text(encoding="utf-8"))["resources"]
        sys.path.insert(0, str(PROJECT / "scripts"))
        import atlas_fs
        import atlas_store

        real_digest = atlas_fs.file_digest

        def no_payload_digest(path):
            if self.library in path.parents:
                self.assertNotIn(path.name, {"report.md", "research.json"})
                self.assertFalse({"original", "assets"} & set(path.relative_to(self.library).parts))
            return real_digest(path)

        with patch.object(atlas_fs, "file_digest", no_payload_digest), patch.object(atlas_store, "inventory", side_effect=AssertionError):
            plan = atlas_store.reindex_plan(self.library, catalog_only=True)
            self.assertFalse(plan["conflicts"])
            self.assertTrue(any(row["path"] == ".atlas/catalog.json" for row in plan["operations"]))
            self.assertFalse(any(row["path"].startswith("编程/sample/") for row in plan["operations"]))
            atlas_execution.apply_plan(self.write_json("catalog-only.json", plan), plan["plan_id"])
        state = json.loads((self.library / ".atlas/state.json").read_text(encoding="utf-8"))
        identifier = frontmatter(brief)["id"]
        previous = original_state[identifier]
        revised = state["resources"][identifier]
        self.assertEqual({key for key in previous.keys() | revised.keys() if previous.get(key) != revised.get(key)},
                         {"metadata", "user_text"})
        self.assertIs(self.catalog()["resources"][0]["fav"], True)
        self.assertEqual(brief.read_bytes(), edited_brief)
        self.assertEqual(report.read_bytes(), edited_report)
        catalog_path = self.library / ".atlas/catalog.json"
        catalog = self.catalog()
        catalog["generated_at"] = "2023-01-07T12:00:00+00:00"
        self.save_state(catalog_path, catalog)
        state["generated"][".atlas/catalog.json"]["fingerprint"].update(sha256=digest(catalog_path), bytes=catalog_path.stat().st_size)
        self.save_state(self.library / ".atlas/state.json", state)
        _, result = self.reindex("catalog-no-op", "--catalog-only")
        self.assertEqual(result["operations"], [])

    def test_catalog_only_resolves_fav_and_user_text_with_pending_research_unchanged(self):
        self.init()
        light = self.collect(self.draft("light", "light"), "light")
        source = self.work / "input.txt"
        source.write_bytes(b"original fixture")
        draft = self.draft("pending")
        draft["originals"] = [{"path": str(source), "note": "隔离原件"}]
        pending = self.collect(draft, "pending")

        light_brief = light / "brief.md"
        light_text = light_brief.read_bytes().replace(b"fav: false", b"fav: true") + b"\nUser note.\n"
        light_brief.write_bytes(light_text)
        pending_brief = pending / "brief.md"
        pending_text = pending_brief.read_text(encoding="utf-8").replace("title: 测试资源 pending", "title: 改过标题").replace(
            "用于验证隔离资料处理的资源。", "受管理段落已手改。") + "\nUser note.\n"
        pending_brief.write_bytes(pending_text.encode("utf-8"))
        (pending / "original/files/input.txt").write_bytes(b"changed original fixture")
        research_path = pending / "research.json"
        research = json.loads(research_path.read_text(encoding="utf-8"))
        self.save_state(research_path, {**research, "summary": "研究记录已手改。"})

        before = self.call("inspect", "--library", self.library, "--detail")["findings"]
        changes = {row["path"]: set(row["changes"]) for row in before if "changes" in row}
        self.assertEqual(changes["编程/light"], {"fav", "user_text"})
        self.assertEqual(changes["编程/pending"], {"metadata", "user_text", "generated_brief", "original", "research"})
        plan, _ = self.reindex("acknowledge-catalog", "--catalog-only")
        self.apply(plan)

        after = self.call("inspect", "--library", self.library, "--detail")["findings"]
        changes = {row["path"]: set(row["changes"]) for row in after if "changes" in row}
        self.assertNotIn("编程/light", changes)
        self.assertEqual(changes["编程/pending"], {"metadata", "generated_brief", "original", "research"})
        self.assertTrue(any(row["kind"] == "generated_conflict" and row["path"] == "编程/pending/brief.md" for row in after))
        self.assertFalse(any(row["kind"].startswith("catalog_stale") for row in after), after)
        indexed = {row["path"]: row for row in self.catalog()["resources"]}
        self.assertIs(indexed["编程/light"]["fav"], True)
        self.assertEqual(light_brief.read_bytes(), light_text)
        self.assertEqual(pending_brief.read_bytes(), pending_text.encode("utf-8"))

    def test_catalog_only_stops_if_document_disappears_after_plan(self):
        self.init()
        resource = self.collect(self.draft())
        brief = resource / "brief.md"
        brief.write_bytes(brief.read_bytes().replace(b"fav: false", b"fav: true"))
        path, _ = self.reindex("catalog-only", "--catalog-only")
        (resource / "report.md").rename(self.work / "held-report.md")
        before = self.snapshot()
        result = self.apply(path, ok=False)
        self.assertIn("report.md", result.get("input", ""))
        after = self.snapshot()
        changed = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
        self.assertTrue(all(name.startswith((".atlas/logs/", ".atlas/journal/tasks/", ".atlas/journal/history/details/")) for name in changed),
                        "过期入口计划只能记录失败，不能改写资料")
        self.assertEqual(result["logging"]["status"], "recorded")

    def test_catalog_findings_cover_stale_fields_duplicates_and_pending_inputs(self):
        self.init()
        resource = self.collect(self.draft())
        manual = self.library / "编程/手写档案"
        manual.mkdir()
        metadata = {"schema_version": 1, "id": "ra-user-brief", "title": "手写档案", "domain": "编程",
                    "types": ["文档"], "source": "https://example.com/user", "fav": False, "tags": [],
                    "created": "2026-01-03", "description": "用户摘要。"}
        (manual / "brief.md").write_text("---\n" + yaml.safe_dump(metadata, allow_unicode=True) + "---\n用户正文。\n", encoding="utf-8")
        pending = self.library / "编程/新增原始内容"
        pending.mkdir()
        (pending / "input.txt").write_bytes(b"user input fixture")
        catalog = self.catalog()
        row = catalog["resources"][0]
        row["summary"] = "过期摘要"
        catalog["resources"] += [dict(row), {**row, "id": "ra-extra", "path": "编程/不存在"}]
        catalog_path = self.library / ".atlas/catalog.json"
        self.save_state(catalog_path, catalog)
        manual_catalog = catalog_path.read_bytes()
        held_report = self.work / "held-report.md"
        (resource / "report.md").rename(held_report)
        findings = self.call("inspect", "--library", self.library, "--detail")["findings"]
        validation = self.call("validate", "--library", self.library, ok=False)
        expected = {"catalog_broken_link", "catalog_duplicate_resource", "catalog_extra_resource",
                    "catalog_missing_detail", "catalog_missing_resource", "catalog_stale_resource"}
        self.assertTrue(expected <= {row["kind"] for row in findings}, findings)
        self.assertTrue(expected <= {row["kind"] for row in validation["issues"]}, validation)
        self.assertTrue(any(row["kind"] == "unprocessed_input" and row["path"] == "编程/新增原始内容" for row in findings))
        held_report.rename(resource / "report.md")
        path, _ = self.reindex("preserve-catalog", "--catalog-only", "--preserve-and-rebuild", ".atlas/catalog.json")
        applied = self.apply(path)
        self.assertEqual((Path(applied["backup"]) / "replaced/.atlas/catalog.json").read_bytes(), manual_catalog)
        rows = {row["id"]: row for row in self.catalog()["resources"]}
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows["ra-user-brief"]["summary"], "用户摘要。")
        self.assertEqual((rows["ra-user-brief"]["mode"], rows["ra-user-brief"]["status"]), ("unknown", "unprocessed"))
        state = json.loads((self.library / ".atlas/state.json").read_text(encoding="utf-8"))
        self.assertNotIn("ra-user-brief", state["resources"])
        self.assertEqual(list(pending.iterdir()), [pending / "input.txt"])
        self.call("validate", "--library", self.library)

    def test_legacy_html_migration_requires_approved_reindex_and_preserves_bytes(self):
        resource, raw, user_text = self.legacy_fixture(without_portal=True)
        legacy = resource / "report.html"
        original_brief = (resource / "brief.md").read_bytes()
        findings = self.call("inspect", "--library", self.library, "--detail")["findings"]
        self.assertTrue(any(row["kind"] == "missing_portal" for row in findings))
        nav, result = self.reindex("catalog-only", "--catalog-only")
        self.assertFalse(any(row["path"].startswith("编程/sample/") for row in result["operations"]))
        self.apply(nav)
        row = self.catalog()["resources"][0]
        self.assertEqual(row["status"], "partial")
        self.assertNotIn("report", row["documents"])
        self.assertEqual(legacy.read_bytes(), raw)
        self.assertEqual((resource / "brief.md").read_bytes(), original_brief)
        plan, result = self.reindex("migrate")
        self.assertTrue(any(row["action"] == "archive" and row["path"] == "编程/sample/report.html" for row in result["operations"]))
        self.apply(plan, ok=False, approved="different-approved-plan")
        self.assertEqual(legacy.read_bytes(), raw)
        sys.path.insert(0, str(PROJECT / "scripts"))
        import atlas_fs

        execute = atlas_fs.execute_step

        def interrupted_after_archive(root, plan_id, operation, work):
            execute(root, plan_id, operation, work)
            if operation["action"] == "archive" and operation["path"] == "编程/sample/report.html":
                raise OSError("隔离测试在旧报告归档后中断")

        with patch.object(atlas_fs, "execute_step", interrupted_after_archive):
            with self.assertRaises(atlas_fs.AtlasError):
                atlas_execution.apply_plan(plan, result["plan_id"])
        applied = self.apply(plan)
        self.assertFalse(legacy.exists())
        self.assertEqual((Path(applied["backup"]) / "replaced/编程/sample/report.html").read_bytes(), raw)
        revised_brief = (resource / "brief.md").read_bytes()
        self.assertIn(b"(report.md)", revised_brief)
        self.assertTrue(revised_brief.endswith(user_text))
        self.assertEqual(self.catalog()["resources"][0]["status"], "complete")
        self.call("validate", "--library", self.library)

    def test_legacy_html_manually_edited_conflicts_then_archives_on_update(self):
        resource, raw, user_text = self.legacy_fixture()
        legacy = resource / "report.html"
        edited = raw + b"\r\n<p>manual detail</p>\r\n"
        legacy.write_bytes(edited)
        draft = self.write_json("migration-research.json", self.draft())
        path = self.work / "update.json"
        command = ("update-plan", "--library", self.library, "--resource", "编程/sample", "--draft", draft, "--out", path)
        result = self.call(*command, ok=False)
        self.assertTrue(any(row["kind"] == "generated_conflict" and row["path"] == "编程/sample/report.html" for row in result["conflicts"]))
        self.apply(path, ok=False)
        self.assertEqual(legacy.read_bytes(), edited)
        self.call(*command, "--preserve-and-rebuild", "编程/sample/report.html")
        applied = self.apply(path)
        self.assertFalse(legacy.exists())
        self.assertEqual((Path(applied["backup"]) / "replaced/编程/sample/report.html").read_bytes(), edited)
        self.assertTrue((resource / "brief.md").read_bytes().endswith(user_text))
        self.call("validate", "--resource", resource)
        self.call("validate", "--library", self.library)

    def test_same_path_adopt_archives_legacy_html_with_original_tree(self):
        self.init()
        for mode in ("light", "full"):
            with self.subTest(mode=mode):
                slug = f"old-{mode}"
                resource = self.library / "编程" / slug
                resource.mkdir(parents=True)
                legacy = resource / "report.html"
                original = f"<!doctype html>\r\n<title>Original {mode} report</title>\r\n".encode("ascii")
                legacy.write_bytes(original)
                other = resource / "notes.html"
                other.write_bytes(b"other original notes")
                draft = self.write_json(f"adopt-{mode}-draft.json", self.draft(slug, mode))
                plan = self.work / f"adopt-{mode}.json"
                planned = self.call("collect-plan", "--library", self.library, "--draft", draft, "--adopt", resource, "--out", plan)
                self.assertTrue(any(row["action"] == "archive" and row["path"] == f"编程/{slug}/report.html"
                                    for row in planned["operations"]))
                self.apply(plan, ok=False, approved="different-approved-plan")
                self.assertEqual(legacy.read_bytes(), original)
                applied = self.apply(plan)
                self.assertFalse(legacy.exists())
                self.assertEqual((Path(applied["backup"]) / "replaced/编程" / slug / "report.html").read_bytes(), original)
                self.assertEqual(next((resource / "original").rglob("report.html")).read_bytes(), original)
                self.assertEqual(other.read_bytes(), b"other original notes")
                self.assertEqual((resource / "report.md").is_file(), mode == "full")
                self.call("validate", "--library", self.library)


if __name__ == "__main__":
    unittest.main()
