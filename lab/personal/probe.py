"""仅测试隔离编辑器的回环启动、认证和关闭。令牌不写入证据。"""
import _thread
import json
import os
import runpy
import secrets
import socket
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler

from . import checked, create, workspace
from .__main__ import editor_args


def child():
    def stop():
        sys.stdin.buffer.read(1)
        _thread.interrupt_main()

    threading.Thread(target=stop, daemon=True).start()
    directory = checked(workspace(sys.argv[3]) / "draft")
    sys.argv = [*editor_args(int(sys.argv[2])), "--token-password", os.environ.pop("PROBE_SECRET")]
    os.chdir(directory)
    runpy.run_module("marimo", run_name="__main__")


def probe(browser=None):
    root = create()
    token = secrets.token_urlsafe(32)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    opener = build_opener(ProxyHandler({}))
    proc = subprocess.Popen([sys.executable, "-B", "-m", "lab.personal.probe", "serve", str(port),
                             root.name], env=dict(os.environ, PROBE_SECRET=token),
                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    def listen():
        for line in proc.stderr:
            message = line.decode(errors="replace").replace(token, "***")
            if "Error" in message or "Exception" in message:
                print(message[:200], flush=True)
    threading.Thread(target=listen, daemon=True).start()
    print(root.name, flush=True)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(90):
            if proc.poll() is not None:
                raise RuntimeError("编辑器未启动")
            try:
                with opener.open(url + "/health", timeout=2) as result:
                    if result.status == 200:
                        break
            except URLError:
                time.sleep(.2)
        else:
            raise TimeoutError("编辑器未就绪")
        checks = {}
        for name, suffix in [("anonymous", ""), ("wrong", "?access_token=wrong"),
                             ("authorized", "?access_token=" + token)]:
            try:
                with opener.open(url + "/api/status" + suffix, timeout=5) as result:
                    checks[name] = result.status
            except HTTPError as error:
                checks[name] = error.code
        if (checks["authorized"] != 200 or
                any(checks[k] not in {401, 403} for k in ("anonymous", "wrong"))):
            raise RuntimeError(str(checks))
        if browser:
            browser(root, url, token)
    finally:
        proc.communicate(timeout=12)
    with (root / "editor-check.json").open("x", encoding="utf8") as f:
        json.dump(checks, f)
    print(root.name, checks)


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        child()
    else:
        probe()
