"""可停止的独立 LIF 工具，只接收固定的数值参数。"""
from http.cookies import SimpleCookie
import os
from pathlib import Path
import re
import secrets
import sys
import threading
from urllib.parse import parse_qs, urlencode
from wsgiref.simple_server import make_server, WSGIRequestHandler

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from lab.apps.standard_ui import DURATIONS, PRESET_MS, render
from lab.experiments.lif_snapshots import Snapshots
from lab.sim.lif import LIFParams, analytic_rate_hz, simulate


def calculate(fields):
    def number(name, low, high):
        value = float(fields[name][0])
        if not low <= value <= high:
            raise ValueError(name)
        return value

    current = number("current_na", 0, 2)
    duration = number("duration_ms", min(DURATIONS), max(DURATIONS))
    if duration not in DURATIONS:
        raise ValueError("duration_ms")
    params = LIFParams(tau_m_ms=number("tau_m_ms", 5, 30),
                       v_threshold_mv=number("v_threshold_mv", -65, -45),
                       t_refractory_ms=number("t_refractory_ms", 0, 5))
    result = simulate(params, current, duration_ms=duration)
    return dict(current_na=current, duration_ms=duration, params=params, result=result,
                analytic_rate_hz=analytic_rate_hz(params, current))


DEFAULT = parse_qs("current_na=0.4&duration_ms=1000&tau_m_ms=10&v_threshold_mv=-55&t_refractory_ms=2")
PRESETS = {
    f"{pa}-{ms}": (pa / 1000, ms)
    for pa in (350, 370, 375, 380, 400, 450, 500, 600)
    for ms in PRESET_MS
}


def application(port, path, secret, output, origin):
    host = f"127.0.0.1:{port}"
    token = secrets.token_hex(32)
    default = calculate(DEFAULT)
    store = Snapshots(output)

    def handle(env, start):
        headers = [("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                   ("X-Frame-Options", "DENY"), ("Content-Type", "text/html; charset=utf-8")]

        def reply(body, status="200 OK"):
            start(status, headers)
            return [body.encode()]

        if env.get("HTTP_HOST") != host:
            return reply("仅允许本机访问", "403 Forbidden")
        route = env["PATH_INFO"]
        method = env["REQUEST_METHOD"]
        if route == path + "/health" and method == "GET":
            return reply('{"status":"healthy"}')
        if route != path + "/":
            return reply("页面不存在", "404 Not Found")
        def context_of(fields):
            values = fields.get("context", [""])
            if len(values) != 1 or not re.fullmatch(r"[A-Za-z0-9_.:~-]{0,512}", values[0]):
                raise ValueError("无效上下文")
            if secret in values[0] or token in values[0]:
                raise ValueError("凭据不能用作上下文")
            return values[0]

        def redirect(context, key="", preset=""):
            query = {}
            if context:
                query["context"] = context
            if key:
                query["snapshot"] = key
            if preset:
                query["preset"] = preset
            headers.append(("Location", path + "/" + ("?" + urlencode(query) if query else "")))
            return reply("", "303 See Other")

        try:
            query = parse_qs(env["QUERY_STRING"], keep_blank_values=True, max_num_fields=4)
            context = context_of(query)
            preset = query.get("preset", [""])[0]
            if "preset" in query and (method != "GET" or "snapshot" in query
                                      or len(query["preset"]) != 1 or preset not in PRESETS):
                raise ValueError("无效预设")
        except ValueError:
            return reply("入口参数无效，请重新进入。", "400 Bad Request")
        if method == "GET" and query.get("access_token") == [secret]:
            headers.append(("Set-Cookie", f"lab={secret}; Path={path}/; HttpOnly; SameSite=Strict"))
            return redirect(context, preset=preset)
        cookies = SimpleCookie(env.get("HTTP_COOKIE", ""))
        if "lab" not in cookies or cookies["lab"].value != secret:
            return reply("请从 NeuroLab 重新进入实验。", "403 Forbidden")
        headers[1] = ("Referrer-Policy", "same-origin")
        def page(data, key="", message="", status="200 OK"):
            url = ""
            back = "/lab/"
            # 回访只携带问题编号，签名上下文仍仅供确认实验归属。
            question = context.partition(":")[0]
            if re.fullmatch(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", question):
                back = f"/research/{question}/"
            elif preset:
                pa, ms = preset.split("-")
                if pa != "370":
                    back = f"/lab/grid/?pa={pa}&ms={ms}"
            if key and store.published(key, context):
                message = "已保存隔离试运行 " + key
                url = origin + "/lab/trial/" + key + "/"
                if context:
                    url += "?" + urlencode({"context": context})
            return reply(render(data, token, message, url, key=key, context=context, back=origin + back,
                                history=store.history(context)), status)

        if method == "GET":
            if preset:
                current, duration = PRESETS[preset]
                return page(calculate(dict(DEFAULT, current_na=[current], duration_ms=[duration])))
            key = query.get("snapshot", [""])[0]
            try:
                return page(store.read(key, context) if key else default, key)
            except (OSError, ValueError, KeyError, TypeError):
                return reply("快照或已保存记录缺失、损坏或归属不符，请返回核对原件。", "409 Conflict")
        if method != "POST" or env.get("HTTP_ORIGIN") != "http://" + host:
            return reply("请从本机实验页面操作。", "403 Forbidden")
        try:
            size = int(env.get("CONTENT_LENGTH") or 0)
            if not 0 < size <= 4096:
                raise ValueError
            fields = parse_qs(env["wsgi.input"].read(size).decode(), max_num_fields=16)
            if fields.get("token") != [token]:
                return reply("本次会话已失效，请重新进入。", "403 Forbidden")
            context = context_of(fields)
            action = fields["action"][0]
            if action not in ("preview", "run", "review", "save"):
                raise ValueError
            if action in ("preview", "run"):
                snapshot = calculate(fields)
            else:
                key = fields["snapshot"][0]
                if len(fields["snapshot"]) != 1:
                    raise ValueError
        except (ValueError, KeyError, RuntimeError):
            return reply("参数不在有效范围，请返回修改。", "400 Bad Request")
        try:
            if action == "preview":
                return page(snapshot)
            if action == "run":
                key = store.create(snapshot, context)
            elif action == "save":
                store.publish(key, context)
            return redirect(context, key)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            return reply("操作未完成。请检查隔离目录、磁盘空间、原件和问题归属。返回后可重试原快照。", "503 Service Unavailable")
    return handle


class LocalRequest(WSGIRequestHandler):
    def log_message(self, *args):
        # 避免将一次性入口记录在访问日志。
        pass

    def setup(self):
        self.request.settimeout(1)
        super().setup()

    def handle(self):
        try:
            super().handle()
        except TimeoutError:
            # 浏览器可能预建一条没有实际请求的空连接。
            pass


def main():
    secret = sys.stdin.readline().strip()
    if not secret:
        raise SystemExit(1)
    port = int(sys.argv[1])
    app = application(port, sys.argv[2], secret, Path(os.environ["NEUROLAB_TRIAL_RUNS"]),
                      os.environ["NEUROLAB_RETURN"])
    with make_server("127.0.0.1", port, app, handler_class=LocalRequest) as http:
        def stop():
            sys.stdin.read(1)
            http.shutdown()
        threading.Thread(target=stop, daemon=True).start()
        http.serve_forever(poll_interval=.1)


if __name__ == "__main__":
    main()
