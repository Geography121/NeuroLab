"""从教学条件进入标准实验，核对快照、归属、对比与原件。"""
import json
import sqlite3
import sys

from verify import ROOT, require


def exercise(call, read, step, url, proof):
    step(None, "q('#observe-grid') && !q('.obs-controls').hidden", "01-home")
    step("#observe-grid", "q('#grid-experiment') && !q('#grid-graph').hidden", "02-grid")
    step("#g-375-10", "q('#grid-experiment input[name=preset]').value==='375-10'", "03-threshold")
    step("#grid-experiment button", """q('#preview') && q('#result-title').innerText.includes('0.375 nA · 10 ms')
         && q('#result dd').innerText==='0 次' && !q('#save')""", "04-free")
    require(not list((proof / 'snapshots').glob('*/run.json')), '直接预览产生了快照')
    step("#lab-back", "q('#g-375-10[aria-current]') && q('#grid-graph:not([hidden])')", "04b-return")
    step("#g-400-1000", "q('#g-400-1000[aria-current]') && !q('#grid-pin').disabled", "04c-reference")
    step("#grid-pin", "q('#grid-pin').disabled && !q('#grid-reference').hidden", "04d-pin")
    step("#g-400-20", "q('#grid-ask') && q('#grid-why').innerText.includes('27.73')", "05-grid")
    step("#grid-next", """q('#grid-clock').innerText==='27.73 ms'
         && q('#grid-readout').innerText.includes('参考 · 第 1 次放电')
         && q('#grid-readout').innerText.includes('当前 · 已结束，共 0 次')
         && q('#grid-readout').innerText.includes('7.73 ms')""", "05a-first")
    step("#grid-cut", """q('#grid-clock').innerText==='20.00 ms'
         && q('#grid-readout').innerText.includes('到达窗末，共 0 次')""", "05b-cut")
    step("#grid-ask", "q('#id_title') && q('.source-record')", "06-ask")
    call("Input.insertText", text="400 pA 保持一秒会出现放电吗？")
    step(".question-compose button", """q('#source-experiment') && q('#reference-experiment')
         && ['当前格','参考格','20 ms','1000 ms'].every(t=>q('#grid-pair')?.innerText.includes(t))
         && !q('#grid-matched')""", "07-question")
    topic = read("q('#question-experiment input[name=question]').value")
    for index, (selector, ms, count) in enumerate((('#source-experiment',20,0),('#reference-experiment',1000,33)),1):
        expected = f"q('#result-title')?.innerText.includes('0.400 nA · {ms} ms') && q('#result dd').innerText==='{count} 次'"
        step(selector, expected + " && !q('#save')", f"1{index}-preview")
        require(read("q('#lab-back').href") == url + "/research/" + topic + "/", "问题返回入口不符")
        require(len(list((proof / 'trial').glob('*/run.json'))) == index-1, '预览误写原件')
        step("#run", expected + " && q('#save')", f"1{index}-run")
        step("#save", "q('#detail')", f"1{index}-saved")
        step("#detail", f"q('#link-question')?.value==='{topic}'", f"1{index}-owner")
        step("#link-form button", f"document.querySelectorAll('.grid-evidence').length==={index}", f"1{index}-linked")
    step(None, """(q('.grid-evidence').scrollIntoView({block:'center',behavior:'instant'}),
         q('#grid-matched[href]') && q('.grid-evidence').innerText.includes('参考格') &&
         q('.grid-evidence').innerText.includes('33 次'))""", "13-evidence")
    step('#grid-pair > a:first-child', """q('#g-400-20[aria-current]') && q('#g-400-1000.pinned')
         && q('#grid-common').innerText.includes('多出的 33 次')""", "14-return")
    call('Page.navigate', url=url + '/research/' + topic + '/')
    step(None, """q('#grid-matched') && q('#grid-pair').innerText.split('计数一致').length===3""", "15-reopen")
    call("Emulation.setDeviceMetricsOverride", width=360, height=810, deviceScaleFactor=1, mobile=False)
    try:
        step(None, """(q('#grid-pair').scrollIntoView({behavior:'instant'}),
             document.documentElement.scrollWidth<=innerWidth)""", "16-narrow")
    finally:
        call("Emulation.clearDeviceMetricsOverride")
    step('#grid-matched', "q('#compare-results') && q('#tally')?.innerText.includes('33 次')", "20-compare")
    step('#common-window', "q('#tally').innerText.includes('20 ms') && q('#tally').innerText.split('0 次').length===3", "21-common")
    call('Page.navigate', url=url + '/research/' + topic + '/')
    step(None, "q('#journal-form textarea')", "22-question")
    step("#journal-form textarea", "document.activeElement.name==='thought'", "23-thought")
    call("Input.insertText", text="我猜第一下刚好落在短窗外。")
    step("#journal-form input[name=next_step]", "document.activeElement.name==='next_step'", "24-plan")
    call("Input.insertText", text="下次只改变电流。")
    step("#journal-form button", "q('.thought-record')", "25-save")
    step("a.brand-name", """q('#resume-pair') && q('#resume-compare')
         && q('.resume-research').innerText.includes('下次只改变电流。')
         && q('.resume-research').innerText.includes('我猜第一下')""", "26-resume")
    step("#resume-compare", "q('#compare-results') && q('#tally')?.innerText.includes('33 次')", "27-revisit")


def restore(step):
    step(None, """q('#resume-pair') && q('#resume-compare') &&
         q('.resume-research').innerText.includes('下次只改变电流。') &&
         q('.resume-research').innerText.includes('我猜第一下')""", "30-restored")
    step("#resume-question", """q('#grid-matched') &&
         q('#grid-pair').innerText.split('计数一致').length===3""", "31-records")
    step("#review-open", """q('dialog#research-review[open]') &&
         ['我猜第一下刚好落在短窗外。','下次只改变电流。'].every(
             t=>q('#research-review #review-notes')?.innerText.includes(t)) &&
         document.querySelectorAll('#research-review #review-runs a[href]').length===2""", "31a-review")
    step("#review-close", """!q('dialog#research-review[open]') &&
         q('#review-open') && q('#grid-matched')""", "31b-detail")
    step("#grid-matched", "q('#tally')?.innerText.includes('33 次')", "32-results")
    step("#common-window", "q('#tally').innerText.split('0 次').length===3", "33-common")


def audit(proof):
    sys.path.insert(0, str(ROOT))
    from lab.experiments.lif_run import verify_lif_run
    db = sqlite3.connect(":memory:")
    try:
        db.deserialize((proof / 'sample.sqlite3').read_bytes())
        rows = db.execute("""select q.source,e.record_id from core_experimentlink e
            join core_researchquestion q on e.question_id=q.id""").fetchall()
        results = {}
        for source, key in rows:
            grid = json.loads(source)
            require((grid['kind'],grid['pa'],grid['ms']) == ('grid',400,20), '归属错误')
            reference = grid['reference']
            require((reference['pa'], reference['ms']) == (400, 1000), '参考格错误')
            folder = proof / "trial" / key
            run = json.loads((folder / "run.json").read_bytes())
            require(verify_lif_run(folder).ok and run['simulation']['input']['current_na']==0.4, '校验失败')
            results[int(run['simulation']['duration_ms'])] = run['analysis']['spike_count']
        require(len(rows)==2 and results=={20:0,1000:33}, '对照实验不匹配')
        return results
    finally:
        db.close()
