"""验证资料库本机快捷方式的生成、移库修复和操作反馈。"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import yaml

from test_atlas import AtlasTestSupport

from atlas_fs import AtlasError
from atlas_shortcuts import TITLES, run_shortcut


@unittest.skipIf(os.environ.get("RESOURCE_ATLAS_SKIP_SHORTCUTS") == "1",
                 "英文 ANSI 代码页无法可靠处理中文快捷方式")
@unittest.skipUnless(os.name == "nt", "需要 Windows Shell 快捷方式支持")
class ShortcutTests(AtlasTestSupport):
    def shell_link(self, path):
        script = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($env:ATLAS_TEST_LINK)
$link | Select-Object TargetPath, Arguments, WorkingDirectory | ConvertTo-Json
"""
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                env={**self.env, "ATLAS_TEST_LINK": str(path)}, encoding="utf-8",
                                capture_output=True, check=True, timeout=20)
        return json.loads(result.stdout)

    def check_links(self, result):
        self.assertEqual(result["status"], "ready")
        self.assertEqual(Path(result["directory"]), self.library / ".atlas/local")
        for action, title in TITLES.items():
            path = Path(result["shortcuts"][action])
            self.assertEqual(path, self.library / ".atlas/local" / f"{title}.lnk")
            link = self.shell_link(path)
            self.assertEqual(Path(link["TargetPath"]), Path(sys.executable).with_name("pythonw.exe"))
            self.assertEqual(Path(link["WorkingDirectory"]), self.library)
            args = ["-X", "utf8", str(self.skill / "scripts/atlas_shortcuts.py"), action, str(self.library)]
            self.assertEqual(link["Arguments"], subprocess.list2cmdline(args))

    def test_new_library_generates_shortcuts_and_moved_library_repairs_them(self):
        self.library = self.work / "库 & 原位置"
        plan = self.work / "init.json"
        config = self.work / "config.yaml"
        config.write_text(yaml.safe_dump(self.config, allow_unicode=True), encoding="utf-8")
        self.call("init-plan", "--library", self.library, "--config", config, "--out", plan)
        self.assertFalse(self.library.exists())
        self.check_links(self.apply(plan)["portal_shortcuts"])
        self.assertIn("/local/", (self.library / ".atlas/.gitignore").read_text(encoding="utf-8").splitlines())
        moved = self.work / "库的新位置"
        self.library.rename(moved)
        self.library = moved
        previous_catalog = (self.library / ".atlas/catalog.json").read_bytes()
        self.check_links(self.call("portal-shortcuts", "--library", self.library))
        self.assertEqual((self.library / ".atlas/catalog.json").read_bytes(), previous_catalog)

    @unittest.skipUnless(shutil.which("git"), "需要 Git 来核对快捷方式忽略规则")
    def test_legacy_library_generation_preserves_rules_and_refuses_tracked_links(self):
        internal = self.library / ".atlas"
        internal.mkdir(parents=True)
        (internal / "config.yaml").write_text(yaml.safe_dump(self.config, allow_unicode=True), encoding="utf-8")
        ignore = internal / ".gitignore"
        previous = b"/apply.lock\r\n/custom/\r\n!/local/"
        ignore.write_bytes(previous)

        def git(*args):
            return subprocess.run(["git", "-C", str(self.library), *args], env=self.env,
                                  capture_output=True, check=True, timeout=20)

        git("init", "--quiet")
        result = self.call("portal-shortcuts", "--library", self.library)
        self.check_links(result)
        self.assertEqual(ignore.read_bytes(), previous + b"\r\n/local/\r\n")
        paths = [Path(path).relative_to(self.library).as_posix() for path in result["shortcuts"].values()]
        git("check-ignore", "--", *paths)
        snapshot = [(self.library / path).read_bytes() for path in paths]
        self.assertEqual(self.call("portal-shortcuts", "--library", self.library), result)
        self.assertEqual([(self.library / path).read_bytes() for path in paths], snapshot)
        git("add", "--force", "--", paths[0])
        before = (self.library / paths[0]).read_bytes()
        denied = self.call("portal-shortcuts", "--library", self.library, ok=False)
        self.assertEqual(denied["paths"], [paths[0]])
        self.assertEqual((self.library / paths[0]).read_bytes(), before)


class ShortcutFeedbackTests(unittest.TestCase):
    def test_open_and_stop_use_service_results(self):
        library = Path.cwd()
        with (patch("atlas_shortcuts.configured_root", return_value=library),
              patch("atlas_shortcuts.notify") as notify,
              patch("atlas_service.open_library", return_value={"browser_opened": True}) as open_library,
              patch("atlas_service.stop") as stop):
            self.assertEqual(run_shortcut("open", library), 0)
            open_library.assert_called_once_with(library)
            notify.assert_not_called()
            open_library.return_value = {"browser_opened": False, "url": "http://127.0.0.1:9350/"}
            self.assertEqual(run_shortcut("open", library), 0)
            self.assertIn(open_library.return_value["url"], notify.call_args.args[0])
            for status, text in (("stopped", "已停止"), ("not_running", "本来就未运行"), ("stopping", "待保存完成")):
                with self.subTest(status=status):
                    stop.return_value = {"status": status}
                    self.assertEqual(run_shortcut("stop", library), 0)
                    self.assertIn(text, notify.call_args.args[0])
            stop.side_effect = AtlasError("无法确认停止")
            self.assertEqual(run_shortcut("stop", library), 2)
            self.assertIn("无法确认停止", notify.call_args.args[0])
            self.assertTrue(notify.call_args.kwargs["error"])
