"""管理单个本机个人编辑器，Django 只负责启停。"""
import atexit
import json
import os
from pathlib import Path
from queue import Empty, Queue
import secrets
import subprocess
import threading

from django.conf import settings
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .lab_service import HOST, PYTHON, ROOT, ServiceError


def _read_ready(stream, ready):
    try:
        with stream:
            ready.put(stream.readline(256))
    except OSError:
        ready.put(b"")


class Studio:
    def __init__(self):
        self.lock = threading.RLock()
        self.child = None
        self.url = None

    def running(self):
        with self.lock:
            return self.child is not None and self.child.poll() is None

    def stop(self):
        with self.lock:
            if self.child is None:
                return
            self.url = None
            try:
                self.child.stdin.close()
            except OSError:
                pass  # 子进程可能已关闭管道
            try:
                self.child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                raise ServiceError("个人编辑器还在退出，请稍后再试。") from None
            self.child = None

    def start(self, origin):
        with self.lock:
            if self.running() and self.url:
                return self.url
            self.stop()
            base = ROOT / ".verify-neurolab"
            directory = Path(getattr(settings, "STUDIO_ROOT", base / "studio"))
            if base not in directory.parents or directory.resolve() != directory:
                raise ServiceError("请检查项目内的个人编辑器目录。")
            key = secrets.token_urlsafe(32)
            ready = Queue()
            try:
                self.child = subprocess.Popen(
                    [PYTHON, "-B", "-m", "lab.personal.server"], cwd=ROOT,
                    env=dict(os.environ, NEUROLAB_STUDIO_ROOT=str(directory), NEUROLAB_RETURN=origin),
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                threading.Thread(target=_read_ready, args=(self.child.stdout, ready), daemon=True).start()
                self.child.stdin.write((key + "\n").encode("ascii"))
                self.child.stdin.flush()
                port = json.loads(ready.get(timeout=18))["port"]
                if type(port) is not int or not 0 < port < 65536 or not self.running():
                    raise ValueError
            except (Empty, OSError, ValueError, TypeError, KeyError):
                self.stop()
                raise ServiceError("个人编辑器启动失败，请检查 .venv-lab 和项目目录权限。") from None
            self.url = f"http://{HOST}:{port}/studio-{key}/"
            return self.url


service = Studio()
atexit.register(service.stop)


@require_POST
def control(request):
    def error(reason, status):
        return render(request, "core/lab_error.html", {"reason": reason}, status=status)

    if request.META.get("REMOTE_ADDR") not in ("127.0.0.1", "::1"):
        return error("仅允许本机操作。", 403)
    if request.GET or request.FILES or set(request.POST) - {"action", "csrfmiddlewaretoken"}:
        return error("只接受个人编辑器启停操作。", 400)
    try:
        actions = request.POST.getlist("action")
        if actions == ["stop"]:
            service.stop()
            return redirect("lab_index")
        if actions != ["start"]:
            return error("未知操作。", 400)
        response = redirect(service.start(f"http://{HOST}:{int(request.get_port())}"))
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response
    except ServiceError as exc:
        return error(str(exc), 503)
