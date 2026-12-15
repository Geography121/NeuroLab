"""本机个人实验工作台。主站只负责启动，编辑内容仅交给此独立进程。"""
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server, WSGIRequestHandler

from . import BASE, checked

UI = Path(__file__).parent / "ui"
ASSETS = {"": ("index.html", "text/html"), "studio.js": ("studio.js", "text/javascript"),
          "studio.css": ("studio.css", "text/css")}


class PrivateHandler(WSGIRequestHandler):
    def log_message(self, *args):
        # 入口路径含本次进程的随机凭证，不写入日志。
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)


def application(port, token, origin, studio):
    host = f"127.0.0.1:{port}"
    prefix = "/studio-" + token + "/"
    if not re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]{1,5}", origin):
        raise ValueError("返回站点必须为本机地址")

    def handle(env, start):
        def respond(value, status="200 OK", mime="application/json"):
            if mime == "application/json":
                value = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            start(status, [
                ("Content-Type", mime + "; charset=utf-8"),
                ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                ("Cross-Origin-Resource-Policy", "same-origin"),
                ("Content-Security-Policy", "default-src 'none'; script-src 'self'; "
                 "style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; "
                 "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"),
            ])
            return [value]

        path = env["PATH_INFO"]
        method = env["REQUEST_METHOD"]
        if (env.get("HTTP_HOST") != host or env.get("REMOTE_ADDR") != "127.0.0.1"
                or not secrets.compare_digest(path[:len(prefix)].encode(), prefix.encode())):
            return respond({"error": "请从实验记录页重新进入。"}, "403 Forbidden")
        route = path[len(prefix):]
        if method == "GET" and route in ASSETS:
            filename, mime = ASSETS[route]
            return respond((UI / filename).read_bytes(), mime=mime)

        if (env.get("HTTP_X_NEUROLAB") != "studio"
                or env.get("HTTP_SEC_FETCH_SITE", "same-origin") != "same-origin"
                or env.get("HTTP_ORIGIN", "" if method == "POST" else "http://" + host) != "http://" + host):
            return respond({"error": "请求来源无效，请重新打开编辑器。"}, "403 Forbidden")
        try:
            if method == "GET" and route == "api/start":
                return respond(dict(code=studio.template(), versions=studio.list_versions(),
                                    back=origin + "/lab/"))
            if method == "GET" and route == "api/version":
                query = parse_qs(env.get("QUERY_STRING", ""), max_num_fields=1)
                return respond(studio.read(query["id"][0]))
            if method == "POST" and route == "api/run":
                size = int(env.get("CONTENT_LENGTH") or 0)
                if (not 0 < size <= 1024 * 1024 or
                        env.get("CONTENT_TYPE", "").split(";")[0].lower() != "application/json"):
                    return respond({"error": "请求格式或大小不正确。"}, "400 Bad Request")
                data = json.loads(env["wsgi.input"].read(size))
                if (not isinstance(data, dict) or set(data) - {"code", "restore"}
                        or not isinstance(data.get("code"), str)):
                    return respond({"error": "请提交完整的 Python 草稿。"}, "400 Bad Request")
                if "restore" in data:
                    if not isinstance(data["restore"], str):
                        return respond({"error": "缺少有效版本编号。"}, "400 Bad Request")
                    return respond(studio.run(data["code"], restore=data["restore"]))
                return respond(studio.run(data["code"]))
        except (KeyError, UnicodeError, json.JSONDecodeError, RecursionError):
            return respond({"error": "内容或版本编号无效。"}, "400 Bad Request")
        except (ValueError, RuntimeError) as exc:
            return respond({"error": str(exc)[:400]}, "422 Unprocessable Entity")
        except Exception:
            return respond({"error": "本次操作失败，请检查历史版本和存储空间。"}, "500 Internal Server Error")
        return respond({"error": "未知操作。"}, "404 Not Found")

    return handle


def main():
    from .studio import Studio
    token = sys.stdin.buffer.readline(100).decode("ascii").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise ValueError("启动凭证无效")
    root = checked(Path(os.environ["NEUROLAB_STUDIO_ROOT"]))
    if not root.is_relative_to(BASE) or root == BASE:
        raise ValueError("工作目录不在个人副本范围")
    studio = Studio(root)
    with make_server("127.0.0.1", 0, None, handler_class=PrivateHandler) as server:
        server.set_app(application(server.server_port, token, os.environ["NEUROLAB_RETURN"], studio))

        def close_on_exit():
            sys.stdin.buffer.read(1)
            server.shutdown()

        threading.Thread(target=close_on_exit, daemon=True).start()
        print(json.dumps({"port": server.server_port}), flush=True)
        server.serve_forever(poll_interval=.1)


if __name__ == "__main__":
    main()
