"""全新服务、全新浏览器复核隔离研究样本。每个阶段均保留独立证据。"""
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import traceback
from uuid import uuid4

from verify import ROOT, cleanup, require, run


def recover(step):
    step(None, """q('#resume-question')?.innerText.includes('只观察二十毫秒够吗？')
         && ['未放电也许只是观察窗太短。','比较一秒的结果'].every(t=>q('.resume-research').innerText.includes(t))""",
         "01-new-browser")
    step("#resume-question", """q('.thought-record')?.innerText.includes('比较一秒的结果')
         && q('.source-record')?.innerText.includes('380 pA')
         && ['进入放电演示','打开实验记录','创建子问题'].every(t=>q('section[aria-label="客观活动"]').innerText.includes(t))""",
         "02-recovered")
    step(None, """(()=>{
        const kind=q('#history-kind');
        kind.value='personal';
        kind.dispatchEvent(new Event('change',{bubbles:true}));
        return q('.research-timeline').innerText.includes('未放电也许只是观察窗太短。')
            && document.querySelectorAll('.research-timeline ol > li:not([hidden])').length===1
            && q('#history-count').innerText.includes('1');
    })()""", "02a-personal")
    step(None, """(()=>{
        const date=q('#history-date'), day=q('.thought-record time').dateTime.slice(0,10);
        date.value=day;
        date.dispatchEvent(new Event('change',{bubbles:true}));
        return date.value===day && q('#history-kind').value==='personal'
            && q('.research-timeline').innerText.includes('未放电也许只是观察窗太短。')
            && !q('.research-timeline').innerText.includes('进入放电演示');
    })()""", "02b-date")
    step("#history-reset", """q('#history-kind').value==='all' && q('#history-date').value==='all'
         && !q('.research-timeline li[hidden]')
         && ['进入放电演示','打开实验记录','创建子问题'].every(t=>q('.research-timeline').innerText.includes(t))""",
         "02c-reset")
    step(".question-tree details > div > a", """q('.question-view h1')?.innerText==='怎样排除观察窗太短？'
         && !q('.thought-record') && !q('section[aria-label="客观活动"] li a')""", "03-child")
    step(".question-view nav a", "q('.thought-record')?.innerText.includes('未放电也许只是观察窗太短。')",
         "04-parent")
    step("#open-calendar", "q('.day-next')?.innerText.includes('比较一秒的结果')", "05-calendar")
    step(".month-grid a[aria-current]", "location.search.includes('day=') && q('.day-thought')", "06-day")
    step(None, "(q('#choose-day').value='2000-02-29')==='2000-02-29'", "06a-choose")
    step(".day-layout button", "location.search==='?day=2000-02-29' && !q('.day-thought') && q('#day-log nav a')", "06b-empty")
    step("#day-log nav a", "q('.day-thought') && q('.day-next')", "06c-return")
    step(".day-thought h3 a", "q('.thought-record')?.innerText.includes('未放电也许只是观察窗太短。')", "07-back")


def audit(data):
    db = sqlite3.connect(":memory:")
    try:
        db.deserialize(data)
        require(not db.execute("pragma foreign_key_check").fetchall(), "问题引用错误")
        counts = {k: db.execute(f"select count(*) from core_{k}").fetchone()[0]
                  for k in ("researchquestion", "journalentry", "researchfocus", "researchactivity")}
        require(list(counts.values()) == [2, 1, 1, 2], f"样本数量异常 {counts}")
        require(db.execute("""select kind from core_researchactivity a join core_journalentry j
                on j.question_id=a.question_id order by a.id""").fetchall() == [("scope",), ("lab_index",)],
                "事件顺序或归属错误")
        return counts
    finally:
        db.close()


def stage(base, mode, prior=None, restored=None):
    proof = base / ("proof-" + uuid4().hex)
    proof.mkdir()
    print(mode, proof, flush=True)
    sample = proof / "sample.sqlite3"
    report = dict(mode=mode, passed=False, steps=[])
    if mode == "replay":
        shutil.copytree(restored / "files" / "trial", proof / "trial")
        with sample.open("xb") as out:
            out.write((restored / "db.sqlite3").read_bytes())
    if prior:
        previous, _ = prior
        report["previous"] = previous.name
        with sample.open("xb") as out:
            out.write((previous / sample.name).read_bytes())
    temp = Path(tempfile.mkdtemp(dir=base, prefix="tmp-"))
    try:
        try:
            run(temp, proof, report, False, mode)
        finally:
            cleanup(temp)
            report["cleaned"] = not temp.exists()
        shots = list(proof.glob("*.png"))
        require(report["cleaned"] and len(shots) == len(report["steps"]) > 0 and
                all(p.read_bytes().startswith(b"\x89PNG") for p in shots), "截图不完整")
        data = sample.read_bytes()
        if mode != "replay":
            report["counts"] = audit(data)
        report["sha256"] = hashlib.sha256(data).hexdigest()
        if prior:
            earlier = prior[1]
            require(report["sha256"] == earlier["sha256"], "恢复样本与第一阶段不符")
            require(report["instance"]["pid"] != earlier["instance"]["pid"], "未重启")
            require(report["instance"]["build"] == earlier["instance"]["build"], "两阶段源码变化")
            require(all(method == "GET" for method, _ in report["requests"]), "恢复时发生非只读请求")
        report["passed"] = True
        return proof, report
    except Exception:
        report["error"] = traceback.format_exc()
        raise
    finally:
        with (proof / "report.json").open("x", encoding="utf8") as dest:
            json.dump(report, dest, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    base = ROOT / ".verify-neurolab"
    base.mkdir(exist_ok=True)
    require(base.resolve() == base, "证据目录重定向")
    capture = stage(base, "capture")
    restored = stage(base, "recover", capture)
    print("PASS", restored[1]["counts"])

