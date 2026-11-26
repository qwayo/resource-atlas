"""通过独立技能副本验证资料库登记、选库与库间隔离。"""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

from test_atlas import AtlasTestSupport, PROJECT, REPO


class LibraryRegistryTests(AtlasTestSupport):
    def setUp(self):
        super().setUp()
        self.registry.parent.mkdir()

    @property
    def registry(self):
        return Path(self.env["RESOURCE_ATLAS_CONFIG_DIR"]) / "libraries.txt"

    def test_migrates_legacy_entries_and_uses_local_registry_after_skill_replacement(self):
        self.init()
        self.registry.rename(self.work / "first-registration.txt")
        legacy = self.skill / "libraries.txt"
        original = f"\ufeff{self.library}\n{self.library}{os.sep}\n".encode("utf-8")
        legacy.write_bytes(original)
        self.assertEqual(self.call("doctor")["library"]["path"], str(self.library))
        self.assertFalse(self.registry.exists())
        moved = self.call("libraries", "--migrate", legacy)
        self.assertEqual((moved["status"], moved["added"], moved["registry"]), ("migrated", 1, str(self.registry)))
        self.assertEqual(legacy.read_bytes(), original)
        other = self.work / "另一个资料库"
        legacy.write_bytes(original + f"{other}\n".encode("utf-8"))
        self.assertEqual(self.call("libraries", "--migrate", legacy)["added"], 1)
        self.assertEqual(self.call("libraries", "--migrate", legacy)["status"], "already_migrated")
        legacy.rename(self.work / "previous-skill-registry.txt")
        self.assertEqual([item["path"] for item in self.call("libraries")["libraries"]],
                         [str(self.library), str(other)])

    def init_named_library(self, name):
        self.library = self.work / name
        self.config["library_name"] = name
        self.init()
        return self.library

    def test_empty_registry_and_setup_registration_from_another_directory(self):
        self.env["RESOURCE_ATLAS_HOME"] = str(self.work / "旧环境变量指向的库")
        self.assertEqual(self.call("libraries")["libraries"], [])
        self.registry.write_text("\ufeff\n  \n", encoding="utf-8")
        self.assertIsNone(self.call("doctor")["library"])
        candidate = self.work / "config.yaml"
        candidate.write_text("git: {enabled: false, auto_commit: false}\n", encoding="utf-8")
        plan = self.work / "init.json"
        self.call("init-plan", "--library", self.library, "--config", candidate, "--out", plan)
        self.assertEqual(self.call("libraries")["libraries"], [])
        self.apply(plan, approved="unapproved", ok=False)
        self.assertEqual(self.call("libraries")["libraries"], [])
        result = self.apply(plan)
        self.assertEqual(result["registration"]["status"], "registered")
        self.assertEqual(self.call("doctor")["library"]["path"], str(self.library))
        self.assertTrue(self.call("doctor")["library"]["initialized"])
        self.assertEqual(self.call("inspect")["library"], str(self.library))
        before = self.registry.read_bytes()
        again = self.apply(plan)
        self.assertEqual(again["status"], "already_applied")
        self.assertEqual(again["registration"]["status"], "already_registered")
        self.assertEqual(self.registry.read_bytes(), before)

    def test_multiple_libraries_require_selection_and_cwd_and_explicit_path_take_precedence(self):
        first = self.init_named_library("工作资料")
        second = self.init_named_library("个人阅读")
        entries = self.call("libraries")["libraries"]
        self.assertEqual([(row["name"], row["path"]) for row in entries],
                         [("工作资料", str(first)), ("个人阅读", str(second))])
        result = self.call("doctor", ok=False)
        self.assertEqual(result["status"], "library_selection_required")
        self.assertEqual(set(result["libraries"]), {str(first), str(second)})
        self.assertEqual(self.call("inspect", ok=False)["status"], "library_selection_required")
        nested = second / "工作目录"
        nested.mkdir()
        self.assertEqual(self.call("doctor", cwd=nested)["library"]["path"], str(second))
        self.assertEqual(self.call("doctor", "--library", first, cwd=nested)["library"]["path"], str(first))
        self.registry.write_text(str(first) + "\n", encoding="utf-8")
        self.assertEqual(self.call("doctor", cwd=nested)["library"]["path"], str(second))

    def test_repeated_lines_and_bom_select_one_library(self):
        self.init()
        self.registry.write_text(f"\ufeff\n{self.library}\n  {self.library}{os.sep}  \n\n", encoding="utf-8")
        self.assertEqual(len(self.call("libraries")["libraries"]), 1)
        self.assertEqual(self.call("doctor")["library"]["path"], str(self.library))

    def test_invalid_library_health_is_isolated(self):
        first = self.init_named_library("工作资料")
        second = self.init_named_library("个人阅读")
        self.library = first
        before = self.snapshot()
        (second / "INDEX.md").rename(self.work / "保留的个人阅读索引.md")
        findings = self.call("inspect", "--library", second, "--detail")["findings"]
        self.assertTrue(any(row["path"] == "INDEX.md" for row in findings))
        self.assertFalse(self.call("validate", "--library", second, ok=False)["valid"])
        self.assertEqual(self.snapshot(), before, "另一资料库的巡检不应改变当前库")
        self.assertEqual(self.call("inspect", "--library", first, "--detail")["findings"], [])
        self.assertTrue(self.call("validate", "--library", first)["valid"])
        (second / ".atlas/state.json").write_text("invalid state", encoding="utf-8")
        entries = self.call("libraries")["libraries"]
        self.assertEqual([row["status"] for row in entries], ["configured", "error"])
        self.assertEqual(self.call("inspect", "--library", first, "--detail", "--log")["findings"], [])
        after = self.snapshot()
        changed = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
        self.assertTrue(any(name.startswith(".atlas/logs/") for name in changed))
        self.assertTrue(all(name.startswith((".atlas/logs/", ".atlas/journal/tasks/", ".atlas/journal/history/"))
                            for name in changed), "本库巡检只应更新操作历史与观察记录")

    def test_unavailable_and_malformed_entries_are_reported_individually(self):
        self.init()
        unavailable = self.work / "暂时不可访问的库"
        self.registry.write_text(f"{self.library}\n{unavailable}\nrelative-folder\n", encoding="utf-8")
        entries = self.call("libraries")["libraries"]
        self.assertEqual([row["status"] for row in entries], ["configured", "unavailable", "error"])
        self.assertEqual(self.call("inspect", "--library", self.library, "--detail")["findings"], [])
        self.assertEqual(self.call("doctor", ok=False)["status"], "library_selection_required")

    def test_registration_failure_can_be_retried_after_init_has_finished(self):
        self.registry.mkdir()
        plan = self.work / "init.json"
        candidate = self.work / "config.yaml"
        candidate.write_text("git: {enabled: false, auto_commit: false}\n", encoding="utf-8")
        self.call("init-plan", "--library", self.library, "--config", candidate, "--out", plan)
        result = self.apply(plan, ok=False)
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["registration"]["status"], "failed")
        self.assertTrue(self.call("validate", "--library", self.library)["valid"])
        before = self.snapshot()
        self.registry.rename(self.work / "占用位置文件的目录")
        result = self.apply(plan)
        self.assertEqual(result["status"], "already_applied")
        self.assertEqual(result["registration"]["status"], "registered")
        self.assertEqual(self.snapshot(), before)

    def test_existing_libraries_can_be_registered_concurrently_without_lost_entries(self):
        first = self.init_named_library("工作资料")
        second = self.init_named_library("个人阅读")
        self.registry.write_text("", encoding="utf-8")
        processes = [subprocess.Popen([sys.executable, str(self.cli), "libraries", "--add", str(root)],
                                     cwd=self.work, env=self.env, text=True, encoding="utf-8",
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                     for root in (first, second, first, second)]
        for process in processes:
            output, error = process.communicate(timeout=30)
            self.assertEqual(process.returncode, 0, output + error)
        entries = self.call("libraries")["libraries"]
        self.assertEqual({row["path"] for row in entries}, {str(first), str(second)})
        self.assertEqual(len(self.registry.read_text(encoding="utf-8").splitlines()), 2)
        self.call("libraries", "--add", self.work / "未初始化的库", ok=False)
        self.assertEqual(self.call("libraries")["libraries"], entries)

    def test_distributions_keep_registry_outside_install_directory(self):
        self.init()
        for filename in ("SKILL.md", "requirements.txt"):
            shutil.copy2(PROJECT / filename, self.skill / filename)
        for dirname in ("references", "agents"):
            shutil.copytree(PROJECT / dirname, self.skill / dirname)
        shutil.copy2(REPO / "scripts" / "package_skill.py", self.skill / "scripts" / "package_skill.py")
        archive_path = self.work / "resource-atlas.zip"
        process = subprocess.run([sys.executable, str(self.skill / "scripts/package_skill.py"),
                                  "--out", str(archive_path)], cwd=self.work, env=self.env,
                                 text=True, encoding="utf-8", capture_output=True)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        with zipfile.ZipFile(archive_path) as archive:
            self.assertEqual(archive.read("resource-atlas/libraries.txt"), b"")
            self.assertNotIn("resource-atlas/libraries.lock", archive.namelist())
            self.assertIn("resource-atlas/scripts/atlas_libraries.py", archive.namelist())
            archive.extractall(self.work / "unpacked")
        self.cli = self.work / "unpacked/resource-atlas/scripts/atlas.py"
        self.assertEqual(self.call("doctor")["library"]["path"], str(self.library))
        export = self.work / "publication/skills/resource-atlas"
        process = subprocess.run([sys.executable, str(self.skill / "scripts/package_skill.py"),
                                  "--skill-dir", str(export)], cwd=self.work, env=self.env,
                                 text=True, encoding="utf-8", capture_output=True)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertEqual({path.relative_to(export).as_posix() for path in export.rglob("*") if path.is_file()},
                         {name.removeprefix("resource-atlas/") for name in archive.namelist()
                          if name != "resource-atlas/libraries.txt"})
        self.cli = export / "scripts/atlas.py"
        self.assertEqual(self.call("doctor")["library"]["path"], str(self.library))
        self.env["RESOURCE_ATLAS_CONFIG_DIR"] = str(self.work / "fresh-user-config")
        self.assertEqual(self.call("libraries")["libraries"], [])
        self.assertIsNone(self.call("doctor")["library"])
        self.call("libraries", "--add", self.library)
        self.assertEqual(self.call("doctor")["library"]["path"], str(self.library))
