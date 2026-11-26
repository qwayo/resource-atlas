"""生成和运行 Windows 本机资料库的网页快捷方式。"""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True

import atlas_fs as fs


LOCAL = ".atlas/local"
TITLES = {"open": "打开资料库", "stop": "停止资料库"}
_CREATE_LINKS = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$entries = $env:ATLAS_SHORTCUT_ENTRIES | ConvertFrom-Json
$shell = New-Object -ComObject WScript.Shell
foreach ($entry in $entries) {
    if ($entry.current) {
        $current = $null
        try { $current = $shell.CreateShortcut($entry.current) } catch { }
        if ($current -and $current.TargetPath -ieq $entry.target -and
            $current.Arguments -ceq $entry.arguments -and $current.WorkingDirectory -ieq $entry.directory -and
            $current.Description -ceq $entry.description) {
            [Console]::WriteLine($entry.action)
            continue
        }
    }
    $shortcut = $shell.CreateShortcut($entry.path)
    $shortcut.TargetPath = $entry.target
    $shortcut.Arguments = $entry.arguments
    $shortcut.WorkingDirectory = $entry.directory
    $shortcut.Description = $entry.description
    $shortcut.Save()
}
"""


def configured_root(value):
    root = fs.checked(fs.absolute(value))
    if fs.path_kind(fs.child(root, ".atlas/config.yaml")) != "file":
        raise fs.AtlasError("找不到此资料库的配置。若已移动资料库，请在新位置重新生成快捷方式。",
                            library=str(root))
    return root


def ensure_local_ignore(root, links):
    if fs.repo_here(root):
        tracked = fs.git_run(root, ["ls-files", "-z", "--", *(path.relative_to(root).as_posix() for path in links)])
        if tracked.returncode:
            raise fs.AtlasError("无法核对快捷方式的 Git 状态。", git_error=fs.git_failure(tracked))
        if tracked.stdout:
            raise fs.AtlasError("快捷方式已被 Git 跟踪，请先核对这些条目。",
                                paths=tracked.stdout.decode("utf-8", errors="replace").rstrip("\0").split("\0"))
    ignore = fs.child(root, ".atlas/.gitignore")
    before = fs.state_of(ignore)
    if before != fs.MISSING and before["kind"] != "file":
        raise fs.AtlasError("资料库的 .atlas/.gitignore 应是普通文件。")
    content = ignore.read_bytes() if before != fs.MISSING else b"/apply.lock\n"
    if content.splitlines()[-1:] != [b"/local/"]:
        newline = b"\r\n" if b"\r\n" in content else b"\n"
        separator = newline if content and not content.endswith(b"\n") else b""
        fs.atomic_write(ignore, content + separator + b"/local/" + newline, before=before)


def write_links(stage, root, target, links, before):
    runner = Path(__file__).resolve()
    entries = [{"action": action, "path": str(stage / path.name), "target": str(target), "directory": str(root),
                "current": str(path) if before[path]["kind"] == "file" else None,
                "arguments": subprocess.list2cmdline(["-X", "utf8", str(runner), action, str(root)]),
                "description": TITLES[action]}
               for action, path in links.items()]
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    env = os.environ.copy()
    env["ATLAS_SHORTCUT_ENTRIES"] = json.dumps(entries, ensure_ascii=True)
    completed = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", _CREATE_LINKS],
                               env=env, encoding="utf-8", errors="replace",
                               capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=25)
    if completed.returncode:
        raise fs.AtlasError("Windows 未能创建网页快捷方式。", error=completed.stderr.strip())
    unchanged = set(completed.stdout.splitlines())
    generated = {}
    for action, path in links.items():
        if action in unchanged and before[path]["kind"] == "file":
            continue
        staged = fs.checked(stage / path.name)
        if fs.path_kind(staged) != "file" or not staged.stat().st_size:
            raise fs.AtlasError("Windows 未生成预期的快捷方式。", path=str(path))
        generated[path] = staged.read_bytes()
    return generated


def generate(value):
    if os.name != "nt":
        raise fs.AtlasError("网页快捷方式适用于 Windows。")
    target = Path(sys.executable).with_name("pythonw.exe")
    if not target.is_file():
        raise fs.AtlasError("当前 Python 环境缺少 pythonw.exe，请用完整的 Windows Python 环境重试。",
                            path=str(target))
    root = configured_root(value)
    local = fs.child(root, LOCAL)
    links = {action: fs.child(root, f"{LOCAL}/{title}.lnk") for action, title in TITLES.items()}
    with fs.apply_lock(root):
        before = {path: fs.state_of(path) for path in links.values()}
        if any(state["kind"] not in {"file", "missing"} for state in before.values()):
            raise fs.AtlasError("快捷方式的位置被占用，请核对同名目录。", path=str(local))
        ensure_local_ignore(root, links.values())
        local.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=local, prefix="shortcuts-") as folder:
            generated = write_links(Path(folder), root, target, links, before)
            for path, data in generated.items():
                fs.atomic_write(path, data, before=before[path])
    return {"status": "ready", "library": str(root), "directory": str(local),
            "shortcuts": {action: str(path) for action, path in links.items()}}


def notify(message, *, error=False):
    from ctypes import windll

    windll.user32.MessageBoxW(None, message, "Resource Atlas", 0x10 if error else 0x40)


def run_shortcut(action, value):
    title = TITLES[action]
    try:
        from atlas_service import open_library, stop

        root = configured_root(value)
        if action == "open":
            result = open_library(root)
            if result["browser_opened"]:
                return 0
            notify(f"资料库已启动。请在浏览器中打开：\n{result['url']}")
        else:
            messages = {"stopped": "资料库网页服务已停止。", "not_running": "资料库网页服务本来就未运行。",
                        "stopping": "正在停止资料库网页服务，待保存完成后会自动退出。"}
            notify(f"{messages[stop(root)['status']]}\n{root}")
        return 0
    except (fs.AtlasError, OSError, ValueError, ImportError, subprocess.SubprocessError) as exc:
        log = getattr(exc, "details", {}).get("log")
        detail = f"\n启动日志：{log}" if log else ""
        notify(f"{title}失败。\n{exc}{detail}\n{value}", error=True)
        return 2


if __name__ == "__main__":
    sys.exit(run_shortcut(*sys.argv[1:]))
