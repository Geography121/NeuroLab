"""双击启动主站，仅在确认首页可用后交给浏览器。"""
import hashlib
import http.client
import os
from pathlib import Path
import socket
import threading
import time

URL = "http://127.0.0.1:8000/"
HEADER = "X-NeuroLab-Version"


def fingerprint(root=Path(__file__).resolve().parent):
    """只标记站点代码和界面，不把实验记录、数据库或笔记纳入版本。"""
    digest = hashlib.sha256()
    for pattern in ("launch.py", "config/*.py", "core/*.py", "templates/**/*.html",
                    "core/static/**/*.js", "core/static/**/*.css", "core/static/**/*.html"):
        for path in sorted(root.glob(pattern)):
            if not path.name.startswith("test"):
                digest.update(path.relative_to(root).as_posix().encode())
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:20]


def version_header(get_response):
    """启动器专用中间件，保留启动时的版本，避免旧进程误报为当前版本。"""
    from django.conf import settings
    version = settings.NEUROLAB_VERSION

    def respond(request):
        response = get_response(request)
        response[HEADER] = version
        return response

    return respond


def probe(version):
    conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=1)
    try:
        conn.request("GET", "/")
        response = conn.getresponse()
        if response.status != 200 or "NeuroLab｜首页" not in response.read(65536).decode("utf8", "replace"):
            return "busy"
        return "ready" if response.getheader(HEADER) == version else "old"
    except (OSError, http.client.HTTPException):
        return "busy"
    finally:
        conn.close()


def show(version):
    for _ in range(60):
        if probe(version) == "ready":
            print("网站已就绪。如果浏览器没有自动打开，请访问", URL)
            os.startfile(URL)
            return
        time.sleep(.25)
    print("首页尚未就绪，请检查上方提示。")


def main():
    version = fingerprint()
    # Windows 连接空端口可能先超时。仅尝试绑定，不监听、不接收连接。
    with socket.socket() as check:
        try:
            check.bind(("127.0.0.1", 8000))
        except OSError:
            state = probe(version)
        else:
            state = "free"
    if state == "ready":
        os.startfile(URL)
    elif state == "old":
        print("检测到旧版或手动启动的 NeuroLab。请关闭原来的 NeuroLab 启动窗口，再双击打开。")
        return 1
    elif state == "busy":
        print("本机端口 8000 已占用或站点没有正常响应。请稍后重试，或检查端口占用。未停止任何程序。")
        return 1
    else:
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
        from django.conf import settings
        from django.core.management import execute_from_command_line
        settings.NEUROLAB_VERSION = version
        settings.MIDDLEWARE = [f"{__name__}.version_header", *settings.MIDDLEWARE]
        print("正在启动 NeuroLab。使用期间可最小化本窗口，关闭此窗口即可停止网站。")
        threading.Thread(target=show, args=(version,), daemon=True).start()
        execute_from_command_line(["manage.py", "runserver", "127.0.0.1:8000", "--noreload"])


if __name__ == "__main__":
    raise SystemExit(main())
