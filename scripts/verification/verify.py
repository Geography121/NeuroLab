"""通过隔离浏览器点击真实页面，保留证据。"""
import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import tempfile
import time
import traceback
from urllib.request import build_opener, ProxyHandler
from uuid import uuid4

from server import ROOT, build

http = build_opener(ProxyHandler({}))


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def until(read, reason):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        value = read()
        if value:
            return value
        time.sleep(.1)
    raise TimeoutError(reason)


def doctor(info, proc):
    # Windows 虚拟环境的启动器与实际服务可能有不同的进程号。
    require(proc.poll() is None and build() == info["build"], "服务或源码不匹配")
    url = "http://127.0.0.1:" + str(info["port"])
    for path, marker in [("/", 'id="resume-scope"'), ("/lab/scope/", 'id="currents"'),
                         ("/static/core/workbench.js", "markers")]:
        with http.open(url + path, timeout=8) as res:
            require(res.headers.get("X-Verify-Instance") == str(info["pid"])
                    and res.headers.get("X-Verify-Build") == info["build"]
                    and marker in res.read().decode(), path + " 未就绪")
    print("READY", url, flush=True)
    return url


def drive(ws, url, proof, log, research, port, secondary=None):
    seq = 0
    signals = []

    def call(method, **params):
        nonlocal seq
        seq += 1
        ws.send(json.dumps(dict(id=seq, method=method, params=params)))
        while True:
            reply = json.loads(ws.recv(timeout=10))
            kind = reply.get("method", "")
            if kind in {"Network.webSocketCreated", "Network.webSocketFrameReceived",
                        "Network.webSocketClosed", "Network.webSocketFrameError",
                        "Runtime.exceptionThrown", "Network.loadingFailed"}:
                signals.append((kind, reply["params"].get("errorText", "")))
            if reply.get("id") == seq:
                require("result" in reply, str(reply.get("error")))
                return reply["result"]

    def read(expression):
        response = call("Runtime.evaluate", expression="(()=>{const q=s=>document.querySelector(s);return "
                        + expression + "})()", returnByValue=True)
        return response["result"].get("value")

    def shot(name):
        data = call("Page.captureScreenshot", format="png")["data"]
        (proof / (name + ".png")).write_bytes(base64.b64decode(data))

    def step(selector, condition, name):
        item = dict(click=selector, expected=condition)
        log.append(item)
        if selector:
            pos = read("(()=>{const el=q(" + json.dumps(selector) + ");"
                       "el.scrollIntoView({block:'center',behavior:'instant'});"
                       "const r=el.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()")
            require(pos, "缺少入口 " + selector)
            for kind in ("mousePressed", "mouseReleased"):
                call("Input.dispatchMouseEvent", type=kind, button="left", clickCount=1, **pos)
        until(lambda: read("document.readyState==='complete' && !!(" + condition + ")"), name + " " + condition)
        item["visible"] = read("({page:location.pathname.startsWith('/studio-')?'/studio/':location.pathname,text:document.body.innerText.slice(0,1200)})")
        shot(name)

    try:
        call("Page.enable")
        if secondary:
            secondary(call, read, step)
            return
        call("Page.navigate", url=url + "/")
        if research:
            call("Network.enable")
            call("Runtime.enable")
            from journey import explore, standard
            if research == "phenomena":
                from compass_journey import check_map
                check_map(call, step)
                step(None, "q('#graph polyline')", "bench")
                step('#paste-open', "!q('#importer').hidden", "paste")
                read(r"q('#pairs').value='0,2\n1,5\n2,9'")
                step('#add-series', "q('#measure').innerText.includes('均值 5.33333')", "overlay")
                read("(()=>{q('#transform').selectedIndex=2;q('#transform').dispatchEvent(new Event('change'));q('#hi').value=1;q('#hi').dispatchEvent(new Event('input'))})()")
                step(None, "q('#measure').innerText.includes('均值 3　')", "difference")
                read("(()=>{q('#count').value=2;q('#project').value='复算验证';q('#memo').value='相邻变化'})()")
                step('#append', "q('#measure').innerText.includes('均值 3.5　')", "pipeline")
                step('#batch', "q('#results table').rows.length===3", "batch")
                step('#commit', "q('#versions a')?.href.includes('project=1')", "version1")
                step('#chain button', "q('#chain').children.length===1", "edit")
                step('#commit', "q('#versions').querySelectorAll('a').length===2", "version2")
                step('#versions button:last-child', "q('#measure').innerText.includes('均值 3.5　')", "apply-version")
                call("Page.navigate", url=url + "/?project=1#bench")
                step(None, "q('#feedback')?.innerText.includes('复算一致') && q('#memo').value==='相邻变化' && q('#measure').innerText.includes('均值 3.5　')", "replayed")
                read("(()=>{q('#transform').selectedIndex=0;q('#transform').dispatchEvent(new Event('change'))})()")
                step('#examples>summary', "q('#examples').open", "examples")
                step(None, "q('#explore-hearing svg circle')", "hearing-start")
                step('a[href="#explore-hearing"]', "q('#explore-hearing input').value==='350'", "hearing")
                step('#explore-hearing button', "q('#explore-hearing output[aria-live]').textContent.includes('1.000')", "aligned")
                require(read("""(()=>{
                    const pane=q('#explore-hearing'), [delay,shift]=pane.querySelectorAll('input');
                    for(let i=-600;i<=600;i+=50){
                        delay.value=i;
                        delay.dispatchEvent(new Event('input',{bubbles:true}));
                        pane.querySelector('button').click();
                        const side=i<0?'右耳先到':i>0?'左耳先到':'同时到达';
                        if(shift.valueAsNumber!==i || pane.querySelector('[aria-live]').textContent!==side+' · 当前相关 1.000')return false;
                    }
                    return true;
                })()"""), "双耳时差与补偿量")
                step('a[href="#explore-decision"]', "q('#explore-decision output').innerText.includes('79.7%')", "decision")
                step('#explore-decision input', "document.activeElement.type==='range'", "threshold")
                for key, code, expected in (("Home", 36, "58.5% · 平均 4.0 步"), ("End", 35, "97.1% · 平均 56.0 步")):
                    for event in ("keyDown", "keyUp"):
                        call("Input.dispatchKeyEvent", type=event, key=key, code=key, windowsVirtualKeyCode=code)
                    step(None, f"q('#explore-decision output').innerText.includes('{expected}')", "decision-"+key)
                step('#explore-decision button', "q('#explore-decision output').innerText.includes('第 2 组') && q('#explore-decision input').value==='16'", "resample")
                step('a[href="#explore-reward"]', "!q('#explore-reward').hidden", "reward")
                for i, value in enumerate(("0.500", "0.750", "0.875", "0.938")):
                    step("#explore-reward [data-give]", f"q('#explore-reward output').textContent.endsWith('→ {value}')", f"reward-{i+1}")
                step("#explore-reward [data-omit]", "q('#explore-reward output').textContent.includes('-0.938 · 预测 0.938 → 0.469')", "omission")
                step("#explore-reward [data-reset]", "q('#explore-reward [data-history]').childElementCount && !q('#explore-reward [data-history] rect')", "reset")
                step('a[href="#explore-edge"]', "q('#explore-edge svg') && q('#explore-edge p').innerText.includes('0.225')", "edge")
                for key in ("direction", "phase"):
                    step(f'a[href="#explore-{key}"]', f"!q('#explore-{key}').hidden", key)
                    step(f'#explore-{key} input', "document.activeElement.type==='range'", key+"-slide")
                    for button in ("Home", "End"):
                        for event in ("keyDown", "keyUp"):
                            call("Input.dispatchKeyEvent", type=event, key=button, code=button,
                                 windowsVirtualKeyCode=36 if button=="Home" else 35)
                        expected = "1.000" if button=="Home" else "0.000"
                        step(None, f"q('#explore-phase output').textContent.includes('{expected}')" if key=="phase"
                             else "q('#explore-direction .ex-readout').textContent.includes('60')", key+button)
                step('#explore-phase .ex-copy>button', "q('#legend').innerText.includes('波')", "snapshot")
                call("Emulation.setDeviceMetricsOverride", width=360, height=810, deviceScaleFactor=1, mobile=False)
                for key in ("edge","direction","phase","hearing","decision","reward"):
                    step(f'a[href="#explore-{key}"]', f"!q('#explore-{key}').hidden && document.documentElement.scrollWidth<=innerWidth", key+"-mobile")
                call("Emulation.clearDeviceMetricsOverride")
                call("Page.navigate", url=url + "/#bench")
                step(None, "q('#measure')?.innerText.includes('14.9772')", "clean")
                step('#append', "q('#chain').innerText.includes('5 点')", "smoothed")
                step('.cm-head a[href="#explore-hearing"]', "!q('#explore-hearing').hidden", "hearing-again")
                step('#explore-hearing button', "q('#explore-hearing output[aria-live]').textContent.includes('1.000')", "peak")
                step('#explore-hearing button:last-of-type', "q('#measure').innerText.includes('最大 1　') && !q('#reuse-flow').hidden", "raw-peak")
                step('#datasets button', "q('#chain').innerText.includes('5 点')", "return-smooth")
                return
            if research == "dates":
                from dates_journey import exercise
                exercise(call, step)
                return
            if research == "preset_restore":
                from preset_journey import restore
                restore(step)
                return
            if research == "preset":
                from preset_journey import exercise
                exercise(call, read, step, url, proof)
                return
            if research == "studio":
                from studio_journey import exercise
                exercise(call, read, step, proof)
                return
            if research in {"linked", "branches"}:
                from journey import linked
                def duplicate(action):
                    from websockets.sync.client import connect
                    address = read("location.href")
                    allowed = "/research/" if research == "branches" else "/lab/trial/"
                    require(address.startswith(url + allowed), "只允许复制本次演练的研究或结果页")
                    tab = call("Target.createTarget", url=address)["targetId"]
                    with connect(f"ws://127.0.0.1:{port}/devtools/page/{tab}", proxy=None,
                                 max_size=10000000, close_timeout=2) as second:
                        drive(second, url, proof, log, research, port, action)
                    call("Page.bringToFront")
                if research == "branches":
                    from two_runs import exercise
                    exercise(call, read, step, url, proof, until, duplicate)
                    from compare_journey import check_comparison
                    check_comparison(call, read, step, proof)
                else:
                    linked(call, read, step, url, proof, until, duplicate)
                return
            if research in {"recover", "replay"}:
                from continuity import recover
                recover(step)
                if research == "replay":
                    record, = (proof / "trial").glob("*/run.json")
                    key = record.parent.name
                    step('section[aria-label="关联实验"] a[href="/lab/trial/' + key + '/"]',
                         "location.pathname==='/lab/trial/" + key + "/' && document.body.innerText.includes('" + key + "') && q('#link-question')?.value",
                         "05-original")
                return
            (standard if research == "standard" else explore)(call, read, step, url, proof, until)
            return
        from portal import check_portal
        check_portal(call, read, shot, log, url)
        step(None, "q('#resume-scope')", "01-home")
        ready = "q('#currents:enabled') && q('#events').innerText.includes('3 次放电') && document.querySelectorAll('#markers circle').length===3"
        step("#resume-scope", ready, "02-default")
        step('#currents button[value="375"]', "q('#events').innerText.includes('没有放电') && !q('#markers circle')", "03-zero")
        step('#currents button[value="400"]', ready, "04-return")
        paired = ready + " && q('#compare').checked && q('#reference').value==='380' && q('#compare-result').innerText.includes('43.31') && q('#sample').innerText.includes('虚线')"
        step("#compare", paired, "05-compare")
        step("a.brand-name", "q('#resume-scope').innerText.includes('对照') && q('#resume-scope').hash.includes('ref=380')", "06-resume")
        step("#resume-scope", paired, "07-restored")
        empty = "document.body.innerText.includes('还没有保存过运行记录')"
        step('.experiment-nav a[href="/lab/"]', empty, "08-empty")
        step('.experiment-nav a[href="/lab/scope/"]', ready, "09-tab")
        step('.experiment-nav a[href="/lab/"]', empty, "10-records")
        step('p a[href="/lab/scope/"]', ready, "11-demo")
        step("a.brand-name", "q('a.index')", "12-home")
        step("a.index", "location.pathname==='/notes/' && q('.nav-item[href=\"/lab/scope/\"]')", "13-notes")
        step('.nav-item[href="/lab/scope/"]', ready, "14-nav")
        step(".window-jump", "location.hash==='#window-study'", "15-predict")
        step("#predict-wait", "q('#predict-wait').checked", "16-choice")
        step("#window-reveal > summary", """q('#window-reveal').open &&
             ['0 次','不可用'].every(s=>q('#window-20').innerText.includes(s)) &&
             ['33 次','33 Hz','27.73 ms','33.64 Hz'].every(s=>q('#window-1000').innerText.includes(s)) &&
             document.querySelectorAll('#window-1000 svg line').length===33 &&
             q('.window-theory').innerText.includes('33.64 Hz')""", "17-windows")
        step(".window-model > summary", "q('.window-model').open && q('.window-model').innerText.includes('ln(16)')", "18-model")
        step(".lif-index a", "location.hash==='#lif-entry'", "19-resources")
        step("#lif-to-paper", "location.hash==='#lif-paper' && q('#lif-original').href.includes('00090')", "20-paper")
        step("#lif-back", "location.hash==='#lif-entry'", "21-back")
        from modules import check_modules
        check_modules(call, read, step, url, until)
    except Exception:
        (proof / "events.json").write_text(json.dumps(signals[-60:]), encoding="utf8")
        shot("failure")
        raise


def browser(temp, proof, url, log, env, research):
    from websockets.sync.client import connect
    chrome = Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"
    edge = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe"
    profile = temp / "profile"
    child = sp.Popen([chrome if chrome.exists() else edge, "--headless=new", "--user-data-dir=" + str(profile),
                      "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
                      "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
                      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                      "--disable-sync", "--disable-extensions", "--disable-gpu", "--window-size=1440,1000",
                      "about:blank"], env=env, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    try:
        portfile = profile / "DevToolsActivePort"
        until(lambda: portfile.exists() and portfile.stat().st_size, "浏览器未启动")
        port = int(portfile.read_text().splitlines()[0])
        with http.open(f"http://127.0.0.1:{port}/json/list", timeout=5) as res:
            target = next(t for t in json.load(res) if t["type"] == "page" and t["url"] == "about:blank")
        with connect(f"ws://127.0.0.1:{port}/devtools/page/" + target["id"],
                     proxy=None, open_timeout=5, close_timeout=2, max_size=10000000) as ws:
            try:
                drive(ws, url, proof, log, research, port)
            finally:
                ws.send('{"id":99999,"method":"Browser.close"}')
    finally:
        try:
            child.wait(8)
        except sp.TimeoutExpired:
            child.terminate()
            child.wait(5)


def run(temp, proof, report, check_only, research):
    env = dict(os.environ, TEMP=str(temp), TMP=str(temp))
    for name in ("runs", "notes"):
        (temp / name).mkdir()
    phase = "replay" if research == "preset_restore" else research
    log = "restore.log" if research == "preset_restore" else "server.log"
    with (proof / log).open("xb") as errors:
        proc = sp.Popen([ROOT / ".venv/Scripts/python.exe", "-B", "-u", Path(__file__).with_name("server.py"), temp,
                         *([proof] if research else []),
                         *([phase] if phase in {"capture", "recover", "linked", "replay", "studio", "branches", "preset", "dates"} else [])],
                        cwd=ROOT, stdin=sp.PIPE, stdout=sp.PIPE, stderr=errors, env=env)
        try:
            line = proc.stdout.readline()
            require(line, "服务启动失败，见 server.log")
            report["instance"] = json.loads(line)
            url = doctor(report["instance"], proc)
            if not check_only:
                browser(temp, proof, url, report["steps"], env, research)
        finally:
            try:
                output, _ = proc.communicate(timeout=8)
            except sp.TimeoutExpired:
                proc.terminate()
                proc.wait(5)
                raise
            if output:
                report.update(json.loads(output))
    require(proc.returncode == 0 and (report.get("writes", 0) >= 2 if research in {"research", "capture", "linked", "branches", "preset"} else report.get("writes") == 0), "数据库写入或服务异常")
    if research == "preset":
        from preset_journey import audit
        report["preset"] = audit(proof)
    if research == "branches":
        from compare_journey import audit
        report["comparison"] = audit(proof)
    report["files"] = [str(p.relative_to(temp)) for n in ("notes", "runs") for p in (temp / n).rglob("*")]
    require(not report["files"] and ((research and research != "dates") or all(m == "GET" for m, _ in report["requests"])), "发现写入或非 GET 请求")
    require(build() == report["instance"]["build"], "验证期间源码有变化")


def cleanup(temp):
    # Windows 浏览器退出后，子进程可能短暂占用临时文件。
    base = ROOT / ".verify-neurolab"
    for attempt in range(2):
        require(temp.resolve() == temp and temp.parent == base and temp.name.startswith("tmp-"), "拒绝清理")
        if not temp.exists():
            return
        try:
            shutil.rmtree(temp)
            return
        except PermissionError as exc:
            if attempt or getattr(exc, "winerror", None) != 32:
                raise
            time.sleep(1)


def main(argv=None):
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--doctor", action="store_true")
    mode.add_argument("--phenomena", dest="research", action="store_const", const="phenomena")
    mode.add_argument("--research", action="store_const", const="research")
    mode.add_argument("--standard", dest="research", action="store_const", const="standard")
    mode.add_argument("--linked", dest="research", action="store_const", const="linked")
    mode.add_argument("--branches", dest="research", action="store_const", const="branches")
    mode.add_argument("--studio", dest="research", action="store_const", const="studio")
    mode.add_argument("--preset", dest="research", action="store_const", const="preset")
    mode.add_argument("--dates", dest="research", action="store_const", const="dates")
    args = parser.parse_args(argv)
    base = ROOT / ".verify-neurolab"
    base.mkdir(exist_ok=True)
    require(base.resolve() == base, "证据目录已重定向")
    proof = base / ("proof-" + uuid4().hex)
    proof.mkdir()
    print(proof, flush=True)
    report = dict(doctor_only=args.doctor, steps=[], passed=False)
    temp = Path(tempfile.mkdtemp(dir=base, prefix="tmp-"))
    try:
        try:
            run(temp, proof, report, args.doctor, args.research)
            if args.research == "preset":
                # 使用新浏览器配置和新服务，只读重开同一份隔离样本。
                restart = Path(tempfile.mkdtemp(dir=base, prefix="tmp-"))
                restored = report["restore"] = dict(steps=[])
                try:
                    run(restart, proof, restored, False, "preset_restore")
                finally:
                    cleanup(restart)
                    restored["cleaned"] = not restart.exists()
                require(all(method == "GET" for method, _ in restored["requests"]), "恢复时出现写入请求")
                report["steps"].extend(restored["steps"])
        finally:
            cleanup(temp)
            report["cleaned"] = not temp.exists()
        shots = sorted(proof.glob("*.png"))
        require(report["cleaned"] and (proof / "server.log").stat().st_size and
                (args.doctor or (len(shots) == len(report["steps"]) > 0 and
                                 all(p.read_bytes().startswith(b"\x89PNG") for p in shots))), "证据不完整")
        report["passed"] = True
    except Exception:
        report["error"] = traceback.format_exc()
        raise
    finally:
        (proof / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print("PASS", len(shots), "PNG")
    return proof


if __name__ == "__main__":
    main()
