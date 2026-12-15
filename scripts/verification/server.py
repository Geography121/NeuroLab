"""隔离的 Django 实例。默认只读，研究演练显式开放有限的写入路径。"""
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
from wsgiref.simple_server import make_server

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"


def build():
    digest = hashlib.sha256()
    for path in sorted(WEB.rglob("*")):
        if path.suffix in {".py", ".js", ".css", ".html", ".gz"} and path.is_file():
            digest.update(path.relative_to(WEB).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def main():
    temp = Path(sys.argv[1]).resolve(strict=True)
    if temp.parent != ROOT / ".verify-neurolab" or not temp.name.startswith("tmp-"):
        raise ValueError("隔离目录不正确")
    sys.path.insert(0, str(WEB))
    os.environ.update(DJANGO_SETTINGS_MODULE="config.settings", NEUROLAB_DB=":memory:",
                      NEUROLAB_NOTES_ROOT=str(temp / "notes"), NEUROLAB_RUNS_ROOT=str(temp / "runs"),
                      NEUROLAB_ZOTERO_API_ROOT="http://127.0.0.1:0/api/")
    import django
    from django.conf import settings
    # 项目默认将数据库名称转为 Path，Django 仅把字符串识别为内存库。
    settings.DATABASES["default"]["NAME"] = ":memory:"
    research = len(sys.argv) >= 3
    phase = sys.argv[3] if len(sys.argv) > 3 else ""
    if phase not in {"", "capture", "recover", "linked", "replay", "studio", "branches", "preset", "dates"}:
        raise ValueError("未知研究演练阶段")
    settings.NEUROLAB_RESEARCH_ENABLED = research
    settings.TRIAL_RUNS_ROOT = temp / "trial"
    if research:
        proof = Path(sys.argv[2]).resolve(strict=True)
        if proof.parent != temp.parent or not proof.name.startswith("proof-"):
            raise ValueError("演练必须在独立证据目录中进行")
        settings.TRIAL_RUNS_ROOT = proof / "trial"
        settings.STUDIO_ROOT = proof / "studio"
        sample = proof / "sample.sqlite3"
        if sample.resolve() != sample:
            raise ValueError("拒绝使用重定向样本")
    django.setup()
    if research:
        # 试验工具也使用独立端口，可与用户运行中的工具共存。
        import socket
        from core.lab_service import service
        with socket.socket() as slot:
            slot.bind(("127.0.0.1", 0))
            service.port = slot.getsockname()[1]
    from django.apps import apps
    from django.db import connection
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.wsgi import get_wsgi_application

    settings.ZOTERO_DEEPLINK_ENABLED = False
    if str(connection.settings_dict["NAME"]) != ":memory:":
        raise RuntimeError("拒绝使用磁盘数据库")
    if phase in {"recover", "replay"}:
        connection.ensure_connection()
        connection.connection.deserialize(sample.read_bytes())
        if connection.connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("样本完整性检查失败")
    else:
        with connection.schema_editor() as editor:
            for model in apps.get_app_config("core").get_models():
                editor.create_model(model)
    if phase == "dates":
        from dates_journey import seed
        seed()
    app = StaticFilesHandler(get_wsgi_application())
    before = connection.connection.total_changes
    version = build()
    paths = []

    def readonly(env, start):
        path = env["PATH_INFO"]
        paths.append([env["REQUEST_METHOD"], path])
        if phase == "studio" and env["REQUEST_METHOD"] != "GET" and path != "/lab/personal/":
            start("403 Forbidden", [])
            return [b""]
        if phase in {"replay", "dates"} and (env["REQUEST_METHOD"] != "GET" or path == "/lab/standard/"):
            start("403 Forbidden", [])
            return [b""]
        writable = research and ((phase == "studio" and path == "/lab/personal/") or path == "/lab/standard/" or
            path.startswith(("/research/", "/journal/", "/activity/", "/lab/trial/", "/links/")))
        if phase in {"capture", "recover"} and (path == "/lab/standard/" or path.startswith("/lab/trial/") or
                      (phase == "recover" and env["REQUEST_METHOD"] != "GET")):
            start("403 Forbidden", [])
            return [b""]
        if not (writable and env["REQUEST_METHOD"] in ("GET", "POST")) and (env["REQUEST_METHOD"] != "GET" or not (
            path in {"/", "/courses/", "/lab/", "/lab/scope/", "/lab/grid/", "/lab/compare/", "/atlas/", "/notes/", "/papers/"}
            or path.startswith("/static/")
        )):
            start("404 Not Found", [])
            return [b""]

        def stamp(status, headers, exc_info=None):
            return start(status, headers + [("X-Verify-Instance", str(os.getpid())),
                                            ("X-Verify-Build", version)], exc_info)
        return app(env, stamp)

    with make_server("127.0.0.1", 0, readonly) as http:
        print(json.dumps(dict(pid=os.getpid(), port=http.server_port, build=version)), flush=True)

        def stop():
            sys.stdin.buffer.read(1)
            http.shutdown()
        threading.Thread(target=stop, daemon=True).start()
        http.serve_forever(poll_interval=0.1)
    if research:
        from core.lab_service import service
        service.stop()
        if phase == "studio":
            from core.studio_service import service as studio
            studio.stop()
        print("".join(getattr(service, "diagnostics", [])), file=sys.stderr)
    if phase in {"capture", "linked", "branches", "preset"}:
        with sample.open("xb") as dest:
            dest.write(connection.connection.serialize())
    print(json.dumps(dict(writes=connection.connection.total_changes - before, requests=paths)))


if __name__ == "__main__":
    main()
