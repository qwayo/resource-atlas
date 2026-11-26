"""按资料库定位、复用和停止本机网页服务。"""

from contextlib import contextmanager
from hashlib import sha256
from hmac import compare_digest, digest as hmac_digest
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
from secrets import token_hex
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep
import webbrowser

from atlas_fs import AtlasError, absolute, atomic_write, checked, file_lock, json_text


INSTANCE_PATH = "/api/service/instance"
STOP_PATH = "/api/service/stop"
CHALLENGE = "X-Atlas-Challenge"
PROOF = "X-Atlas-Proof"
START_TIMEOUT = 10
STOP_TIMEOUT = 5


def runtime_path(root):
    location = os.environ.get("RESOURCE_ATLAS_RUNTIME")
    if not location:
        if os.name == "nt":
            location = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Resource Atlas"
        else:
            location = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "resource-atlas"
    identity = os.path.normcase(str(checked(absolute(root)).resolve(strict=True)))
    return checked(absolute(location)) / "service" / sha256(os.fsencode(identity)).hexdigest()


def proof(secret, purpose, challenge):
    return hmac_digest(secret, f"{purpose}:{challenge}".encode("ascii"), "sha256").hex()


@contextmanager
def register_instance(server):
    """记录已绑定的实例，注册锁随监听生命周期持有。"""
    base = runtime_path(server.root)
    with file_lock(base.with_suffix(".instance.lock"), "此资料库已有本机网页服务。"):
        secret = token_hex(32)
        state = {"port": server.server_address[1], "secret": secret}
        atomic_write(base.with_suffix(".json"), json_text(state).encode("utf-8"))
        server.instance_secret = bytes.fromhex(secret)
        server.instance_stopping = False
        yield


def finish_serving(server):
    # 先等待正在写入的收藏或回收操作结束，再退出 HTTP 循环。
    with server.write_lock:
        server.shutdown()


def handle_management(handler):
    """本机 CLI 用一次性随机挑战验证实例。浏览器请求无法授权停止。"""
    method = handler.command
    path = handler.path
    is_probe = method in {"GET", "HEAD"} and path == INSTANCE_PATH
    is_stop = method == "POST" and path == STOP_PATH
    if not (is_probe or is_stop):
        return False

    server = handler.server
    secret = getattr(server, "instance_secret", None)
    hosts = handler.headers.get_all("Host", [])
    origins = handler.headers.get_all("Origin", [])
    challenges = handler.headers.get_all(CHALLENGE, [])
    if not secret:
        handler.send_json({"message": "没有已登记的服务实例。"}, status=HTTPStatus.NOT_FOUND)
    elif (len(hosts) != 1 or hosts[0].lower() not in server.allowed_hosts
          or (origins and origins != ["http://" + hosts[0]])
          or len(challenges) != 1 or not re.fullmatch(r"[0-9a-f]{32}", challenges[0])):
        handler.send_json({"message": "服务管理请求无效。"}, status=HTTPStatus.FORBIDDEN)
    elif is_probe:
        status = "stopping" if server.instance_stopping else "running"
        handler.send_json({"status": status, "proof": proof(secret, status, challenges[0])})
    else:
        signatures = handler.headers.get_all(PROOF, [])
        if (origins != ["http://" + hosts[0]] or handler.headers.get_all("Content-Length", []) != ["0"]
                or handler.headers.get_all("Transfer-Encoding", []) or len(signatures) != 1
                or not re.fullmatch(r"[0-9a-f]{64}", signatures[0])
                or not compare_digest(signatures[0], proof(secret, "stop", challenges[0]))):
            handler.send_json({"message": "服务停止请求未通过验证。"}, status=HTTPStatus.FORBIDDEN)
        else:
            first_request = not server.instance_stopping
            server.instance_stopping = True
            try:
                handler.send_json({"status": "stopping", "proof": proof(secret, "stopping", challenges[0])})
            finally:
                if first_request:
                    Thread(target=finish_serving, args=(server,), daemon=True).start()
    return True


def read_state(base):
    from atlas_server import open_regular, read_snapshot

    try:
        with open_regular(base.with_suffix(".json")) as (stream, info):
            if info.st_size > 512:
                return None
            state = json.loads(read_snapshot(stream, info))
        port, key = state["port"], state["secret"]
        if type(port) is int and 1 <= port <= 65535 and re.fullmatch(r"[0-9a-f]{64}", key):
            return port, bytes.fromhex(key)
    except (AtlasError, OSError, KeyError, TypeError, ValueError, RecursionError):
        pass
    return None


def request_status(state, *, stopping=False):
    port, secret = state
    challenge = token_hex(16)
    headers = {CHALLENGE: challenge}
    if stopping:
        headers.update({"Origin": f"http://127.0.0.1:{port}", "Content-Length": "0",
                        PROOF: proof(secret, "stop", challenge)})
    connection = HTTPConnection("127.0.0.1", port, timeout=0.8)
    try:
        connection.request("POST" if stopping else "GET", STOP_PATH if stopping else INSTANCE_PATH, headers=headers)
        response = connection.getresponse()
        if response.status != HTTPStatus.OK:
            return None
        data = json.loads(response.read(512))
        status, received = data["status"], data["proof"]
        allowed = ("stopping",) if stopping else ("running", "stopping")
        if (status in allowed and isinstance(received, str) and received.isascii()
                and compare_digest(received, proof(secret, status, challenge))):
            return status
    except (HTTPException, OSError, KeyError, TypeError, ValueError, RecursionError):
        pass
    finally:
        connection.close()
    return None


def verified_instance(base):
    state = read_state(base)
    return (state, request_status(state)) if state is not None else (None, None)


def start_instance(root, base, port):
    cli = Path(__file__).with_name("atlas.py").resolve()
    command = [sys.executable, "-X", "utf8", str(cli), "serve", "--library", str(root), "--port", str(port)]
    detached = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
                if os.name == "nt" else {"start_new_session": True})
    log = checked(base.with_suffix(".log"))
    with log.open("wb") as output:
        process = subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL, stdout=output,
                                   stderr=subprocess.STDOUT, **detached)
    deadline = monotonic() + START_TIMEOUT
    while monotonic() < deadline:
        state, status = verified_instance(base)
        if status == "running":
            # 调用者可以退出，仍在运行的调用者会在子进程退出后回收句柄。
            Thread(target=process.wait, daemon=True).start()
            return state
        if process.poll() is not None:
            break
        sleep(0.1)
    if process.poll() is None:
        # 只回收本调用创建、且未通过就绪检查的子进程。
        process.terminate()
        process.wait(timeout=2)
    with log.open("rb") as output:
        details = output.read(4096).decode("utf-8", errors="replace").strip()
    raise AtlasError("无法启动资料库网页服务。", log=str(log), error=details)


def wait_for_stop(base, state):
    deadline = monotonic() + STOP_TIMEOUT
    while monotonic() < deadline:
        try:
            with file_lock(base.with_suffix(".instance.lock"), "服务仍在停止。"):
                return True
        except AtlasError:
            current = read_state(base)
            if current is not None and current != state:
                return True
        sleep(0.1)
    return False


def open_library(root, port=None):
    from atlas_server import viewer_port

    root = checked(absolute(root))
    if port is not None and (type(port) is not int or not 0 <= port <= 65535):
        raise AtlasError("服务端口必须是 0 到 65535 的整数。")
    base = runtime_path(root)
    with file_lock(base.with_suffix(".launch.lock"), "此资料库正在启动或停止，请稍后重试。", wait=True):
        state, status = verified_instance(base)
        if status == "stopping":
            if not wait_for_stop(base, state):
                raise AtlasError("资料库网页服务正在停止，请稍后再打开。")
            state, status = verified_instance(base)
        reused = status == "running"
        if not reused:
            state = start_instance(root, base, viewer_port(root) if port is None else port)
    url = f"http://127.0.0.1:{state[0]}/"
    try:
        opened = webbrowser.open(url, new=2)
    except (OSError, webbrowser.Error):
        opened = False
    return {"status": "running", "library": str(root), "url": url, "reused": reused, "browser_opened": opened}


def stop(root):
    root = checked(absolute(root))
    base = runtime_path(root)
    result = {"library": str(root)}
    with file_lock(base.with_suffix(".launch.lock"), "此资料库正在启动或停止，请稍后重试。", wait=True):
        state, status = verified_instance(base)
        if status is None:
            return {**result, "status": "not_running"}
        if status == "running" and request_status(state, stopping=True) != "stopping":
            raise AtlasError("服务未确认停止请求，请稍后重试。")
        return {**result, "status": "stopped" if wait_for_stop(base, state) else "stopping"}
