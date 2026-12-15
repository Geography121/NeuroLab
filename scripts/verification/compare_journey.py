"""从研究分支回到两份原件，用已保存的对比提出独立问题。"""
import hashlib
import json
import sqlite3
import sys

from verify import ROOT, require


def hashes(proof):
    return {f.relative_to(proof).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in (proof / "trial").glob("*/*") if f.is_file()}


def check_comparison(call, read, step, proof):
    original = hashes(proof)
    step('#open-calendar', "q('.day-thought') && document.querySelectorAll('.day-run').length===2", "22a-calendar")
    require(read("q('#day-log').innerText.includes('67 次放电') && q('#day-log').innerText.includes('0 次放电')"),
            "日历未对应两条实验原件")
    call("Emulation.setDeviceMetricsOverride", width=360, height=810, deviceScaleFactor=1, mobile=False)
    try:
        step(None, "document.documentElement.scrollWidth<=innerWidth", "22b-calendar-mobile")
    finally:
        call("Emulation.clearDeviceMetricsOverride")
    step('.day-run a[href*="/lab/trial/"]', "location.pathname.startsWith('/lab/trial/')", "22c-original")
    step('a.brand-name', "q('#resume-question')", "23-home")
    step('.logbook a[href="/lab/"]', "q('#compare-runs button') && q('button[value=stop]')", "24-records")
    step('button[value=stop]', "q('#compare-runs button') && !q('button[value=stop]')", "25-stopped")
    keys = read("['a','b'].map(n=>q('#compare-runs select[name='+n+']').value)")
    require(len(set(keys)) == 2, "默认选择应当是两次不同运行")
    ready = "q('#compare-results') && q('#ask-compare') && q('#compare-a') && q('#compare-b')"
    step('#compare-runs button', ready, "26-compare")
    step('#common-window', "q('#raster input').max==='20' && q('#tally').innerText.includes('20 ms')", "26-common")
    step('#full-window', "q('#tally').innerText.includes('67 次') && q('#tally').innerText.includes('0 次')", "26-full")
    require(all(read("document.body.innerText.includes('" + k + "')") for k in keys), "两条运行编号未完整展示")
    call("Emulation.setDeviceMetricsOverride", width=360, height=810, deviceScaleFactor=1, mobile=False)
    try:
        step(None, "document.documentElement.scrollWidth<=innerWidth", "27-narrow")
    finally:
        call("Emulation.clearDeviceMetricsOverride")
    step("#ask-compare", "q('#id_title') && q('#return-compare')", "28-ask")
    call("Input.insertText", text="只有观察时长改变，计数频率为什么也变了？")
    step(".question-compose button", "q('.question-view h1')?.innerText.includes('计数频率') && q('#return-compare')", "29-saved")
    step("#return-compare", ready, "30-reopened")
    require(read("['a','b'].map(k=>new URL(location.href).searchParams.get(k))") == keys, "返回时 A/B 顺序变动")
    require(original == hashes(proof), "对比修改了原件")


def audit(proof):
    sys.path.insert(0, str(ROOT))
    from lab.experiments.lif_run import verify_lif_run
    db = sqlite3.connect(":memory:")
    try:
        db.deserialize((proof / "sample.sqlite3").read_bytes())
        rows = db.execute("""select q.parent_id, e.record_id from core_experimentlink e
            join core_researchquestion q on q.id=e.question_id where e.kind='run'""").fetchall()
        source, = [json.loads(row[0]) for row in db.execute(
            "select source from core_researchquestion where json_extract(source,'$.kind')='compare'")]
        require(len(rows) == 2 and len(source["records"]) == 2, "原件或关联数量不符")
        result = {}
        for parent, key in rows:
            folder = proof / "trial" / key
            report = verify_lif_run(folder)
            data = json.loads((folder / "run.json").read_bytes())
            expected = 2000 if parent else 20
            record, = [r for r in source["records"] if r["key"] == key]
            require(report.ok and expected == record["duration_ms"] == data["simulation"]["duration_ms"],
                    "研究问题与原始观察窗不一致")
            result[key] = dict(duration=expected, checks=len(report.checks), count=record["count"])
        return result
    finally:
        db.close()
