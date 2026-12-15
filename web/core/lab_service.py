"""单用户网站只管理自己启动的一个标准实验进程。"""
import atexit
import http.client
import os
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import time
from urllib.parse import urlencode
from uuid import UUID

from django.conf import settings
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / ".venv-lab/Scripts/python.exe"
WORKER = ROOT / "lab/apps/worker.py"
HOST = "127.0.0.1"


class ServiceError(Exception):
    pass


class StandardLab:
    def __init__(self, port=2718):
        self.port = port
        self.lock = threading.RLock()
        self.child = None
        self.path = ""
        self.token = ""

    def ready(self):
        if self.child is None or self.child.poll() is not None:
            return False
        conn = http.client.HTTPConnection(HOST, self.port, timeout=2)
        try:
            conn.request("GET", self.path + "/health")
            res = conn.getresponse()
            return res.status == 200 and b'"healthy"' in res.read(128)
        except (OSError, http.client.HTTPException):
            return False
        finally:
            conn.close()

    def status(self):
        with self.lock:
            if self.child is None:
                return "未启动"
            if self.child.poll() is not None:
                return "实验工具已退出，请重新打开。已保存的结果仍可查看。"
            return "运行中" if self.ready() else "工具暂时没有响应，请停止后重新打开。"

    def stop(self):
        with self.lock:
            child = self.child
            if child is not None:
                child.stdin.close()
                try:
                    child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    raise ServiceError("工具尚未退出，请稍后刷新。没有结束其他进程。")
                self.child = None
                self.token = ""

    def start(self, origin):
        with self.lock:
            if self.child is not None:
                if self.ready():
                    return self.url()
                if self.child.poll() is None:
                    raise ServiceError("工具没有响应，请先停止本次实验工具，再重新打开。")
                self.stop()
            if not PYTHON.is_file() or not WORKER.is_file():
                raise ServiceError("缺少实验环境或启动文件，请核对 .venv-lab 和 lab/apps。")
            with socket.socket() as sock:
                try:
                    sock.bind((HOST, self.port))
                except OSError:
                    raise ServiceError(f"端口 {self.port} 已被占用，请检查原实验窗口，释放后再试。未停止其他程序。")
            self.token = secrets.token_urlsafe(32)
            self.path = "/lif-" + secrets.token_hex(12)
            output = Path(settings.TRIAL_RUNS_ROOT)
            if not output.is_relative_to(ROOT / ".verify-neurolab") or output.resolve() != output:
                raise ServiceError("隔离记录目录异常，请检查项目内的验证目录。")
            try:
                self.child = subprocess.Popen(
                    [PYTHON, "-B", WORKER, str(self.port), self.path], cwd=ROOT,
                    env=dict(os.environ, NEUROLAB_TRIAL_RUNS=str(output), NEUROLAB_RETURN=origin,
                             MPLCONFIGDIR=str(output.parent / "mpl")),
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                def listen(child, secret):
                    from collections import deque
                    try:
                        self.diagnostics = deque(maxlen=12)
                        for line in child.stderr:
                            self.diagnostics.append(line.decode(errors="replace").replace(secret, "***")[:300])
                    finally:
                        child.stderr.close()
                threading.Thread(target=listen, args=(self.child, self.token), daemon=True).start()
                self.child.stdin.write((self.token + "\n").encode())
                self.child.stdin.flush()
            except OSError:
                self.stop()
                raise ServiceError("无法启动实验工具，请检查实验环境与本机运行权限。")
            deadline = time.monotonic() + 18
            while time.monotonic() < deadline and self.child.poll() is None:
                if self.ready():
                    return self.url()
                time.sleep(.15)
            self.stop()
            raise ServiceError("实验启动失败，请核对 .venv-lab 科学计算环境和端口占用，然后重试。")

    def url(self):
        return f"http://{HOST}:{self.port}{self.path}/?access_token={self.token}"


service = StandardLab()
atexit.register(service.stop)


def source_preset(source):
    """从已保存的来源恢复输入，不采信表单提交的模型结果。"""
    from .lif_grid import cell
    kind = source.get("kind")
    if kind == "scope":
        pa = source.get("state", {}).get("pa")
        if pa not in (370, 375, 380, 400):
            raise ValueError
        return f"{pa}-100"
    if kind == "grid":
        pa, ms = source.get("pa"), source.get("ms")
    elif kind == "window":
        pa, ms = 400, source.get("duration_ms")
    else:
        raise ValueError
    cell(pa, ms)
    return f"{pa}-{ms}"


@require_POST
def control(request):
    if request.META.get("REMOTE_ADDR") not in ("127.0.0.1", "::1"):
        return render(request, "core/lab_error.html", {"reason": "仅允许本机操作。"}, status=403)
    try:
        if request.POST.get("action") == "stop":
            service.stop()
            return redirect("lab_index")
        if request.POST.get("action") != "start":
            return render(request, "core/lab_error.html", {"reason": "未知操作。"}, status=400)
        question = request.POST.get("question")
        extra = {}
        if any(len(request.POST.getlist(k)) > 1 for k in ("question", "action", "preset")):
            return render(request, "core/lab_error.html", {"reason": "请只选择一组实验条件。"}, status=400)
        if question:
            from .research_views import require_research
            from .research_models import ResearchQuestion
            from .link_views import make_context
            require_research(request)
            try:
                node = ResearchQuestion.objects.get(pk=UUID(question))
            except (ValueError, ResearchQuestion.DoesNotExist):
                return render(request, "core/lab_error.html", {"reason": "原问题不存在，请重新选择。"}, status=400)
            extra["context"] = make_context(node)
        if "preset" in request.POST:
            try:
                supplied = request.POST["preset"]
                if question:
                    if supplied not in ("source", "alternate", "reference"):
                        raise ValueError
                    extra["preset"] = source_preset(node.source)
                    if supplied == "reference":
                        ref = node.source.get("reference")
                        if node.source["kind"] != "grid" or not isinstance(ref, dict):
                            raise ValueError
                        extra["preset"] = source_preset(dict(kind="grid", pa=ref.get("pa"), ms=ref.get("ms")))
                    elif supplied == "alternate":
                        if node.source["kind"] not in ("grid", "window"):
                            raise ValueError
                        pa, ms = extra["preset"].split("-")
                        extra["preset"] = pa + ("-20" if ms == "1000" else "-1000")
                else:
                    from .lif_grid import PA, MS
                    if supplied not in {f"{pa}-{ms}" for pa in PA for ms in MS}:
                        raise ValueError
                    extra["preset"] = supplied
            except (ValueError, TypeError, AttributeError):
                return render(request, "core/lab_error.html", {"reason": "无法恢复这组条件，请重新选择。"}, status=400)
        target = service.start("http://127.0.0.1:" + str(int(request.get_port())))
        response = redirect(target + ("&" + urlencode(extra) if extra else ""))
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response
    except ServiceError as exc:
        return render(request, "core/lab_error.html", {"reason": str(exc)}, status=503)
