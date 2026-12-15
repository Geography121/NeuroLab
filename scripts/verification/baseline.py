"""W0 端到端边界检查。产物只写新证据目录，保留每次输出。"""
import hashlib
import json
import os
from pathlib import Path
import runpy
import secrets
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

from server import ROOT
from verify import require


def serve():
    import threading
    import _thread

    def stop():
        sys.stdin.buffer.read(1)
        _thread.interrupt_main()

    threading.Thread(target=stop, daemon=True).start()
    sys.argv = ["marimo", *sys.argv[2:], "--token-password", os.environ.pop("PROBE_SECRET")]
    runpy.run_module("marimo", run_name="__main__")


def probe(mode, path, port):
    token = secrets.token_urlsafe(32)
    proc = subprocess.Popen([sys.executable, "-B", __file__, "serve", mode, str(path),
                             "--headless", "--host", "127.0.0.1", "--port", str(port), "--token"],
                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=dict(os.environ, PROBE_SECRET=token), cwd=path.parent)
    opener = build_opener(ProxyHandler({}))
    url = f"http://127.0.0.1:{port}/"
    try:
        for _ in range(100):
            require(proc.poll() is None, mode + " 服务退出")
            try:
                with opener.open(url + "?access_token=" + token, timeout=2) as res:
                    if b"marimo" in res.read().lower():
                        return mode
            except URLError:
                time.sleep(.15)
        raise TimeoutError(mode)
    finally:
        proc.communicate(timeout=12)


def check_web():
    sys.path.insert(0, str(ROOT / "web"))
    os.environ.update(DJANGO_SETTINGS_MODULE="config.settings", NEUROLAB_DB=":memory:",
                      NEUROLAB_RUNS_ROOT=sys.argv[2])
    import django
    django.setup()
    from core.lab_runs import load_run_detail
    from django.test import Client
    for key, count in json.load(sys.stdin):
        item = load_run_detail(key).summary
        response = Client(HTTP_HOST="127.0.0.1").get(f"/lab/runs/{key}/")
        require(item.run_id == key and item.spike_count == count and response.status_code == 200
                and key.encode() in response.content, "按标识回读失败")


def main():
    base = ROOT / ".verify-neurolab"
    require(base.resolve() == base, "证据目录重定向")
    out = base / ("w0-" + uuid4().hex)
    out.mkdir(parents=True)
    print(out, flush=True)
    os.environ.update(MPLCONFIGDIR=str(out / "mpl"), TEMP=str(out), TMP=str(out),
                      MARIMO_SKIP_UPDATE_CHECK="1")
    sys.path.insert(0, str(ROOT))
    from lab.experiments.lif_run import create_lif_run
    from lab.apps.lif_app import app
    import marimo
    from types import SimpleNamespace

    source = ROOT / "lab/apps/lif_app.py"
    original = source.read_bytes()
    personal = out / "personal.py"
    personal.write_bytes(original.replace(b"float(current.value)", b"float(current.value) * 0.8", 1))
    require(personal.read_bytes() != original, "副本未修改")
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        with socket.socket() as other:
            require(other.connect_ex(("127.0.0.1", port)) == 0, "未识别占用")
    checks = [probe(mode, path, port) for mode, path in
              [("run", source), ("run", source), ("edit", personal)]]
    print(checks, flush=True)
    _, defaults = app.run()
    overrides = {k: defaults[k] for k in ("current", "tau", "threshold", "duration", "refractory", "advanced")}
    overrides["current"] = SimpleNamespace(value=.4)
    _, changed = app.run(defs=overrides)
    _, custom = runpy.run_path(str(personal))["app"].run()
    values = [d["snapshot"] for d in (defaults, changed, custom)]
    currents = [s["current_na"] for s in values]
    counts = [len(s["result"].spike_times_ms) for s in values]
    require(currents == [.5, .4, .4] and counts[0] != counts[1] == counts[2] == 33, str((currents, counts)))
    require(source.read_bytes() == original, "标准应用被修改")
    runs = out / "runs"
    records = []
    for s in values[:2]:
        row = create_lif_run(params=s["params"], current_na=s["current_na"],
                             duration_ms=s["duration_ms"], runs_root=runs)
        records.append((row.run_id, row.spike_count))
    subprocess.run([ROOT / ".venv/Scripts/python.exe", "-B", __file__, "web", runs],
                   input=json.dumps(records[::-1]), text=True, check=True)
    result = dict(marimo=marimo.__version__, starts=checks, port_conflict_detected=True,
                  currents=currents, counts=counts, web_reverse_read=records[::-1],
                  personal_sha256=hashlib.sha256(personal.read_bytes()).hexdigest())
    (out / "report.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    print(result)


if __name__ == "__main__":
    if sys.argv[1:2] == ["web"]:
        check_web()
    elif sys.argv[1:2] == ["serve"]:
        serve()
    else:
        main()
