"""只在显式隔离演练中提交中文问题，打开标准工具并核对保存。"""


def explore(call, read, step, url, proof, until):
    step(None, "q('#resume-scope')", "01-home")
    nav = """document.querySelectorAll('.main-nav [aria-current=page]').length===1 &&
        document.querySelectorAll('.main-nav a').length===7 &&
        [...document.querySelectorAll('.main-nav a')].every(a=>{
          const r=a.getBoundingClientRect();
          return r.top>=0 && r.bottom<=innerHeight && r.left>=0 && r.right<=innerWidth
        }) && document.documentElement.scrollWidth<=innerWidth"""
    courses = nav + """ && location.pathname==='/courses/' && q('.main-nav [aria-current]').textContent==='课程'
        && !q('#observe') && q('h1').innerText.includes('课程')"""
    home = nav + " && q('.main-nav [aria-current]').textContent==='首页' && q('#observe')"
    step('.main-nav a[href="/courses/"]', courses, "nav-01-courses")
    step('.main-nav a[href="/notes/"]', nav + " && location.pathname==='/notes/'", "nav-02-notes")
    step('.main-nav a[href="/courses/"]', courses, "nav-03-from-notes")
    step('#course-path a[href$="#lif-entry"]', nav + " && location.hash==='#lif-entry' && q('#lif-entry') && q('.main-nav [aria-current]').textContent==='模拟实验'", "nav-03a-model")
    step('.main-nav a[href="/courses/"]', courses, "nav-03b-from-model")
    step('.main-nav a[href="/"]', home, "nav-04-home")
    step('#shelf a[href="#course-summary"]', "q('#course-summary').checkVisibility()", "nav-04a-preview")
    step('#course-summary a[href="/courses/"]', courses, "nav-04b-all")
    step('.main-nav a[href="/"]', home, "nav-04c-home")
    # 从原有书签打开，浏览器的后退操作应返回此前的首页。
    call("Page.navigate", url=url + "/#courses")
    step(None, courses, "nav-04d-old-bookmark")
    step('#course-path a[href$="#window-study"]', "q('#window-study') && location.hash==='#window-study' && q('#window-title').getBoundingClientRect().top >= q('.site-header').getBoundingClientRect().bottom", "nav-04e-window")
    step('.main-nav a[href="/"]', home, "nav-04f-home")
    call("Emulation.setDeviceMetricsOverride", width=320, height=810, deviceScaleFactor=1, mobile=False)
    try:
        step('.main-nav a[href="/courses/"]', courses, "nav-05-narrow")
        step('.main-nav a[href="/"]', home, "nav-06-narrow-home")
    finally:
        call("Emulation.clearDeviceMetricsOverride")
    step('.main-nav a[href="/research/"]', "q('.question-view h1')?.innerText==='还没有研究问题'", "01a-questions")
    step('.demo-options button', "q('#demo-follow').checkVisibility() && q('#demo-result').innerText.includes('绿色曲线')", "01a-guess")
    step('#demo-reset', "q('#demo-follow').hidden", "01a-reset")
    step('.demo-options button:nth-child(2)', "q('#demo-result').innerText.includes('预测吻合')", "01a-predict")
    step('#demo-follow a', "q('#g-400-20.pinned') && q('#g-400-30[aria-current]')", "01a-verify")
    step('.main-nav a[href="/research/"]', "q('.question-start')", "01a-back")
    step('#review-open', "q('#research-review[open]') && q('#review-current').innerText.includes('27.73') && q('#review-baseline').innerText.includes('电流不够')", "01a-review")
    step('#review-previous-day', "q('#review-baseline').innerText.includes('太短')", "01a-prior")
    step('#review-days button:last-child', "q('#review-baseline').hidden && q('#review-older').disabled", "01a-first")
    step('#review-newer', "q('#review-current').innerText.includes('太短') && !q('#review-baseline').hidden", "01a-later")
    step('#review-close', "!q('#research-review').open", "01a-close")
    step('.question-tree a[href="/research/new/"]', "q('#id_title') && !q('#id_title').value", "01b-independent")
    step('a.brand-name', "q('#resume-scope') && !q('#resume-question')", "01c-home")
    step("#resume-scope", "q('#ask-source button:enabled')", "02-scope")
    step("#compare", "q('#compare').checked", "03-pair")
    step("#ask-source button", "q('#id_title') && q('.source-record').innerText.includes('380 pA')", "04-question")
    call("Input.insertText", text="只观察二十毫秒够吗？")
    step(".question-compose button", "q('.question-view h1')?.innerText==='只观察二十毫秒够吗？'", "05-saved")
    step('.question-view a[href*="?parent="]', "q('#id_parent')?.value", "06-branch")
    call("Input.insertText", text="怎样排除观察窗太短？")
    step(".question-compose button", "q('.question-tree details[open]') && q('.question-view').innerText.includes('怎样排除')", "07-child")
    step('.question-view nav a', "q('.source-record')?.innerText.includes('0.400 nA')", "08-parent")
    step("#journal-form textarea", "document.activeElement.name==='thought'", "08a-note")
    call("Input.insertText", text="未放电也许只是观察窗太短。")
    step("#journal-form input[name=next_step]", "document.activeElement.name==='next_step'", "08b-next")
    call("Input.insertText", text="比较一秒的结果")
    step("#journal-form button", "q('.thought-record')?.innerText.includes('比较一秒的结果')", "08c-record")
    step(".source-record a", "q('#compare')?.checked && q('#reference').value==='380'", "09-source")
    step('.experiment-nav a[href*="/lab/"]:not([aria-current])', """q('button[value=start]') && q('#activity-context')
         && performance.getEntriesByType('resource').some(r=>r.name.endsWith('/activity/') && r.responseStatus===204)""", "10-lab")
    step('[data-free]', "!q('[data-free]') && !location.search.includes('research=')", "11-free")
    step('a.brand-name', "q('#resume-scope')", "12-free-home")
    call("Network.clearBrowserCache")
    call("Network.clearBrowserCookies")
    call("Page.reload", ignoreCache=True)
    step(None, "q('#resume-question') && q('.resume-research').innerText.includes('比较一秒的结果')", "13-continue")
    step('#resume-question', "q('.thought-record')?.innerText.includes('未放电也许只是观察窗太短。') && q('.question-view').innerText.includes('进入放电演示')", "14-journal")


def linked(call, read, step, url, proof, until, duplicate):
    explore(call, read, step, url, proof, until)
    topic = read("q('#question-experiment input[name=question]').value")
    question_path = read("location.pathname")
    step("#default-experiment", "q('#run') && q('#result').innerText.includes('33.64 Hz')", "15-standard")
    step("#run", "q('#result')?.dataset.snapshot && q('#save')", "16-snapshot")
    key = read("q('#result').dataset.snapshot")
    step("#save", "q('#detail') && q('#detail').href.includes('" + key + "')", "17-published")
    step("#detail", "q('#link-question')?.value==='" + topic + "'", "18-confirm")
    step("#link-form button", "q('.question-view')?.innerText.includes('" + key + "')", "19-linked")
    step('section[aria-label="关联实验"] a', "location.pathname==='/lab/trial/" + key + "/' && q('#link-question')?.value==='" + topic + "'", "20-review")
    def choose(send, inspect, click, value, name):
        click("#link-question", "document.activeElement.id==='link-question'", name + "-focus")
        index = inspect("Array.from(q('#link-question').options).findIndex(o=>o.value==='" + value + "')")
        if index not in (1, 2):
            raise RuntimeError("问题选项异常")
        for label, code in [("Home", 36)] + [("ArrowDown", 40)] * index + [("Enter", 13)]:
            for event in ("rawKeyDown", "keyUp"):
                send("Input.dispatchKeyEvent", type=event, key=label, code=label, windowsVirtualKeyCode=code)
        click(None, "q('#link-question').value==='" + value + "'", name + "-choice")

    child = read("Array.from(q('#link-question').options).find(o=>o.value && !o.selected).value")

    def correct(send, inspect, click):
        click(None, "q('#link-question')?.value==='" + topic + "'", "20a-second")
        choose(send, inspect, click, child, "20b")
        click("#link-form button", "q('.question-view h1')?.innerText==='怎样排除观察窗太短？' && q('.question-view').innerText.includes('" + key + "')", "20c-child")

    duplicate(correct)
    step("#link-form button", "document.body.innerText.includes('归属已变更')", "20d-conflict")
    step("#review-link", "location.pathname==='/lab/trial/" + key + "/' && q('#link-question')?.value==='" + child + "'", "20e-preserved")
    choose(call, read, step, topic, "20f")
    step("#link-form button", "location.pathname==='" + question_path + "' && q('.question-view')?.innerText.includes('" + key + "')", "20g-corrected")
    step('section[aria-label="关联实验"] a', "q('#link-question')?.value==='" + topic + "'", "20h-review")
    step('.experiment-nav a[href="/lab/"]', "q('button[value=stop]')", "21-active")
    step("button[value=stop]", "!q('button[value=stop]') && q('button[value=start]')", "22-stop")
    if read("!!q('[data-free]')"):
        step("[data-free]", "!q('[data-free]') && !location.search.includes('research=')", "22a-free")
    step('a.nav-item[href="/atlas/"]', "q('#notebook') && !q('[data-free]') && !location.search.includes('research=')", "23-free-atlas")
    step("a.brand-name", f"""q('#resume-question')?.pathname==='{question_path}'
         && q('.resume-research').innerText.includes('未放电也许只是观察窗太短。')
         && q('.resume-research').innerText.includes('比较一秒的结果')""", "24-linked-home")
    step('.resume-evidence a[href*="/lab/trial/"]', "location.pathname==='/lab/trial/" + key + "/'", "25-direct")
    step("a.brand-name", "q('#resume-question')", "26-back")
    step("#resume-question", "q('.research-timeline')?.innerText.includes('实验归属更新') && q('.thought-record')", "27-timeline")
    step(".tree-drawer summary", "!q('.tree-drawer').open", "28-folded")
    step("a.brand-name", "q('#observe-count')?.textContent==='0 次放电'", "29-observe")
    step('[data-window="100"]', "q('#observe-count').textContent==='3 次放电' && q('#obs-first').textContent==='27.73 ms'", "30-first")
    step('[data-window="1000"]', "q('#observe-count').textContent==='33 次放电'", "31-second")
    step("#observe-ask", "q('.source-record')?.innerText.includes('1000 ms') && q('.source-record').innerText.includes('33 次')", "32-ask")
    step(".source-record a", "q('#observe-count')?.textContent==='33 次放电' && q('#resume-question')", "33-return")
    step('#resume-atlas', "q('#x:enabled') && q('#ask-atlas')", "34-atlas")
    step('.landmarks a[href="#pons"]', "q('#ask-atlas').href.includes('place=pons')", "35-pons")
    step('#cross', "!q('#cross').checked", "36-no-cross")
    step('#ask-atlas', "q('.atlas-return') && q('.source-record').innerText.includes('十字线关闭')", "37-ask-atlas")
    step('.atlas-return', "q('#x:enabled') && !q('#cross').checked && q('#landmark').innerText.includes('脑桥')", "38-restore-atlas")
    step('a.brand-name', "q('#resume-question')", "39-return")
    step('.obs-links a[href$="#lif-entry"]', "q('#ask-model') && location.hash==='#lif-entry'", "40-model")
    step('#ask-model', "q('.source-record')?.innerText.includes('漏电积分发放')", "41-ask-model")
    step('.source-record a', "location.hash==='#lif-entry' && q('#lif-to-paper')", "42-return-model")
    step('#lif-to-paper', "location.hash==='#lif-paper'", "43-reading")
    step('#ask-reading', "q('.source-record')?.innerText.includes('输入位置')", "44-ask-reading")
    step('.source-record a', "location.hash==='#lif-paper' && q('#lif-original')", "45-return-reading")
    step('a.nav-item[href="/research/"]', "q('.question-overview .picked')?.innerText.includes('比较一秒的结果') && q('.picked').innerText.includes('关联实验 1 项')", "46-overview")
    step('.picked .review-entry', "q('#research-review[open] #review-current')?.innerText.includes('比较一秒的结果') && q('#review-runs a')", "47-question")
    step('#review-write', "document.activeElement===q('#journal-form textarea') && !q('#research-review').open", "48-write")
    step('#journal details summary', "!q('#journal > details').open && !q('#journal-form textarea').checkVisibility() && q('.research-timeline').checkVisibility()", "49-close")
    step('.thought-record summary', "!q('.thought-record details').open", "50-history")
    step('.thought-record summary', "q('.thought-record details').open", "51-next")
    step("a.brand-name", "q('#observe-grid') && !q('.obs-controls').hidden", "52-grid-home")
    step('.obs-links a[href$="#factor-study"]', "location.hash==='#factor-study' && q('#factor-study') && q('#g-400-20[aria-current]')", "52a-design")
    step("a.brand-name", "q('#observe-grid') && !q('.obs-controls').hidden", "52b-home")
    step('.obs-links a[href$="#window-trial"]', """q('#scan-diff') && !q('#scan-diff').hidden &&
         q('#scan-extend').textContent.includes('30 ms')""", "52c-trial")
    step('#scan-extend', """q('#scan-change').innerText.includes('27.73 ms') &&
         q('#scan-note').value.includes('原条件') && q('#scan-note').value.includes('20 → 30 ms') &&
         document.querySelectorAll('.trial-rail .changed').length===1""", "52d-change")
    step('#scan-keep', """q('#scan-diff').hidden && q('#scan-readout').innerText.includes('30.00 ms')
         && !q('#scan-note').value.includes('原条件')""", "52e-keep")
    step("a.brand-name", "q('#observe-grid') && !q('.obs-controls').hidden", "52f-home")
    step('[data-window="100"]', "q('#observe-grid').search.includes('ms=100')", "53-choose")
    step('#observe-grid', """q('#g-400-100[aria-current]') && q('#grid-answer').innerText.includes('3 次')
         && q('#grid-rate').innerText==='30.00 Hz' && q('#grid-steady').innerText==='33.64 Hz'
         && document.querySelectorAll('.grid-map a').length===56""", "54-grid")
    step('#g-375-20', "q('#grid-why').innerText.includes('无限接近')", "55-limit")
    for _ in range(2):
        for kind in ("rawKeyDown", "keyUp"):
            call("Input.dispatchKeyEvent", type=kind, key="ArrowDown", code="ArrowDown",
                 windowsVirtualKeyCode=40, nativeVirtualKeyCode=40)
    step(None, """q('#g-400-20:focus') && q('#grid-why').innerText.includes('27.73')
        && q('#grid-rate').innerText==='0.00 Hz' && q('#grid-trace').getTotalLength()>640""", "56-wait")
    step('#grid-pin', """q('#g-400-20:focus') && q('#grid-pin').disabled
         && new URL(location.href).searchParams.get('ref')==='400-20'""", "56a-pin")
    for kind in ("rawKeyDown", "keyUp"):
        call("Input.dispatchKeyEvent", type=kind, key="ArrowRight", code="ArrowRight",
             windowsVirtualKeyCode=39, nativeVirtualKeyCode=39)
    comparison = """q('#g-400-30[aria-current]') && new URL(location.href).searchParams.get('ref')==='400-20'
        && ['参考 · 400 pA · 20 ms · 0 次', '当前 · 400 pA · 30 ms · 1 次', '只改变观察时长',
            '共同前 20 ms，参考 0 次，当前 0 次'].every(t=>q('#grid-reference').innerText.includes(t))"""
    step(None, comparison, "56b-compare")
    previous = read("performance.timeOrigin")
    call("Page.reload", ignoreCache=True)
    step(None, f"performance.timeOrigin!=={previous} && " + comparison, "56c-reload")
    step('#g-375-20', "q('#grid-common').innerText.includes('只有 400 pA')", "56ca-zero")
    step('#grid-next', """q('#grid-next').disabled && q('#grid-clock').innerText==='20.00 ms'
         && q('#grid-readout').innerText.split('共 0 次').length===3""", "56ca-end")
    step('#grid-prev', "q('#grid-prev').disabled && q('#grid-clock').innerText==='0.00 ms'", "56ca-start")
    step('#g-600-20', "q('#grid-clock').innerText==='0.00 ms'", "56ca-equal")
    step('#grid-next', """q('#grid-clock').innerText==='9.81 ms'
         && q('#grid-readout').innerText.includes('当前 · 第 1 次放电')""", "56ca-faster")
    step('#g-600-1000', """q('#grid-verdict').innerText.includes('无法单独归因')
         && q('#grid-common').innerText.includes('当前 1 次')
         && [...document.querySelectorAll('#factor-controls select')].map(e=>e.value).join(',')==='400,600,20,1000'
         && q('#factor-row-0').innerText.includes('33 次')""", "56cb-mixed")
    call("Emulation.setDeviceMetricsOverride", width=360, height=810, deviceScaleFactor=1, mobile=False)
    try:
        step('#g-400-1000', """document.documentElement.scrollWidth<=innerWidth
             && q('#grid-common').innerText.includes('多出的 33 次')
             && document.querySelectorAll('#grid-b i').length===33""", "56cc-long")
    finally:
        call("Emulation.clearDeviceMetricsOverride")
    step('#g-400-30', comparison, "56cd-back")
    step('#grid-clear', """q('#grid-reference').hidden && q('#g-400-30[aria-current]')
         && !new URL(location.href).searchParams.has('ref')""", "56d-clear")
    step('#g-400-20', "q('#g-400-20[aria-current]') && q('#grid-reference').hidden", "56e-restore")
    read("q('#factor-study').scrollIntoView({block:'center',behavior:'instant'})")
    step(None, """Array.from(document.querySelectorAll('#factor-study #factor-cells button'),
         b=>b.querySelector('span').textContent).join('|')===
         '375 pA · 20 ms|375 pA · 100 ms|400 pA · 20 ms|400 pA · 100 ms'""", "56ea-factor")
    step('#factor-align', """document.querySelectorAll('#factor-cells svg.factor-cut').length===2 &&
         q('.factor-cut').style.getPropertyValue('--cut')==='20%'""", "56ea-align")
    # 穷举两档电流与两个时长，用原始网格独立核对四角的显示值。
    total = read("""(()=>{
        const controls=[...document.querySelectorAll('#factor-controls select')];
        const options=i=>Array.from(controls[i].options,o=>Number(o.value));
        const currents=options(0), times=options(2);
        let count=0;
        for(const a of currents) for(const b of currents) if(a<b)
        for(const t of times) for(const u of times) if(t<u) {
          controls.forEach((el,i)=>el.value=[a,b,t,u][i]);
          controls[3].dispatchEvent(new Event('change'));
          const cards=[...document.querySelectorAll('#factor-cells button')];
          if(![[a,t],[a,u],[b,t],[b,u]].every(([p,m],i)=>
            cards[i].querySelector('span').textContent===p+' pA · '+m+' ms' &&
            cards[i].querySelector('b').textContent===q('#g-'+p+'-'+m).textContent+' 次' &&
            !/NaN|Infinity/.test(cards[i].querySelector('path:last-child').getAttribute('d')))) return -1;
          count++;
        }
        return count;
    })()""")
    if total != 588:
        raise AssertionError(f"四格组合核对失败 {total}")
    step('#factor-reset', "!q('#factor-align').checked && q('#factor-row-1').innerText.includes('400 pA')", "56ea-default")
    step('#scan-first', """q('#scan-readout').innerText.includes('27.73')
         && q('#scan-readout').innerText.includes('1 次')
         && q('#scan-link').href.includes('scan=')""", "56ea-scan-first")
    step('#scan-end', "q('#scan-readout').innerText.includes('3 次')", "56ea-scan-end")
    step('#scan-start', "q('#scan-readout').innerText.includes('0 次')", "56ea-scan-start")
    step('#scan-first', "q('#scan-readout').innerText.includes('仅长窗可见')", "56ea-bookmark")
    step('#scan-link', """location.search.includes('scan=') && q('#scan-readout')?.innerText.includes('27.73')
         && q('#scan-readout').innerText.includes('400 pA 已放电 1 次')""", "56ea-reopen")
    step('#scan-trial', """!q('#scan-diff').hidden && !q('#scan-extend').disabled
         && [...document.querySelectorAll('#factor-controls select')].map(e=>e.value).join(',')==='375,400,20,100'
         && q('#scan-readout').innerText.includes('27.73')""", "56ea-trial")
    step('#scan-extend', """[...document.querySelectorAll('#factor-controls select')].map(e=>e.value).join(',')==='375,400,30,100'
         && ['20 → 30 ms','400 pA','0 → 1 次'].every(s=>q('#scan-diff').innerText.includes(s))""", "56ea-extend")
    step('#scan-undo', """q('#scan-diff').hidden
         && [...document.querySelectorAll('#factor-controls select')].map(e=>e.value).join(',')==='375,400,20,100'
         && q('#scan-readout').innerText.includes('27.73')""", "56ea-undo")
    step('.scan summary', """q('#scan-note').value.includes('100 ms 内 3 次')
         && q('#scan-note').value.includes(q('#scan-link').href)""", "56ea-note")
    step('#scan-ask', """q('.scan-record')?.innerText.includes('已越过短窗')
         && q('.scan-record tbody tr:last-child td:last-child').innerText==='3 次'""", "56ea-compose")
    call("Input.insertText", text="短窗结束后多久才出现第一次放电？")
    step('.question-compose button', """q('.question-view h1')?.innerText.includes('短窗结束后')
         && q('.scan-record').innerText.includes('400 pA 累计 1 次')""", "56ea-saved")
    step('#journal-form textarea', "document.activeElement.name==='thought'", "56ea-thought")
    call("Input.insertText", text="短窗可能漏掉了首次放电。")
    step('#journal-form input[name=next_step]', "document.activeElement.name==='next_step'", "56ea-next")
    call("Input.insertText", text="固定电流，把短窗延长到 30 ms")
    step('#journal-form button', "q('.thought-record')?.innerText.includes('漏掉了首次放电')", "56ea-record")
    step('a.brand-name', """q('.resume-research .scan-record')?.innerText.includes('27.73')
         && q('.resume-next').innerText.includes('延长到 30 ms')
         && q('.resume-research').innerText.includes('漏掉了首次放电')""", "56ea-home")
    step('.resume-research .scan-record a', """q('#scan-readout')?.innerText.includes('27.73')
         && q('#g-375-20.pinned') && q('#g-400-100[aria-current]')""", "56ea-restored")
    step('#factor-row-1', "q('#g-400-20.pinned') && q('#g-400-100[aria-current]')", "56eb-row")
    call("Emulation.setDeviceMetricsOverride", width=360, height=810, deviceScaleFactor=1, mobile=False)
    try:
        read("q('#factor-study').scrollIntoView({block:'center',behavior:'instant'})")
        step(None, """innerWidth===360 && document.documentElement.scrollWidth<=innerWidth
             && q('#factor-study').scrollWidth<=q('#factor-study').clientWidth""", "56ec-mobile")
        step('#factor-col-1', """q('#g-375-100.pinned') && q('#g-400-100[aria-current]')
             && new URL(q('#grid-ask').href).searchParams.get('ref')==='375-100'
             && document.documentElement.scrollWidth<=innerWidth""", "56ed-col")
    finally:
        call("Emulation.clearDeviceMetricsOverride")
    step('#grid-clear', """q('#grid-reference').hidden && !q('#g-375-100.pinned')
         && q('#g-400-100:focus') && q('#g-400-100').getBoundingClientRect().bottom<innerHeight""", "56ee-clear")
    step('#g-400-20', "q('#g-400-20[aria-current]') && q('#grid-reference').hidden", "56ef-restore")
    step(None, """q('#grid-boundary').innerText.includes('400 pA')
         && q('#grid-boundary').innerText.includes('450 pA')""", "56f-boundary")
    step('#grid-bracket', "q('#g-400-20.pinned') && q('#g-450-20[aria-current]')", "56g-bracket")
    step('#edge-bars button[value="1000"]', "q('#edge-minimum').innerText.includes('略高于 375 pA')", "56h-long")
    step('#edge-bars button[value="10"]', "q('#edge-window').innerText.includes('10 ms') && q('#g-450-20[aria-current]')", "56h-short")
    step('#grid-bracket', "q('#g-500-10.pinned') && q('#g-600-10[aria-current]')", "56i-bracket")
    step('#grid-clear', "q('#grid-reference').hidden && !q('#g-500-10.pinned')", "56j-clear")
    step('#g-400-20', "q('#g-400-20[aria-current]') && q('#grid-reference').hidden", "56k-restore")
    call("Emulation.setDeviceMetricsOverride", width=360, height=810, deviceScaleFactor=1, mobile=False)
    try:
        step('#edge-bars button[value="20"]', "document.documentElement.scrollWidth<=innerWidth", "57-narrow")
    finally:
        call("Emulation.clearDeviceMetricsOverride")
    step('#grid-ask', "q('.source-record')?.innerText.includes('窗外') && q('#id_title')", "58-ask")
    call("Input.insertText", text="改变观察时长能改变首次放电的时刻吗？")
    step('.question-compose button', "q('.question-view h1')?.innerText.includes('首次放电的时刻')", "59-save")
    step('.source-record a', "q('#g-400-20[aria-current]') && q('#grid-why').innerText.includes('27.73')", "60-return")
    if len(list((proof / "trial").glob("*/run.json"))) != 1:
        raise RuntimeError("应当只保留一次运行")


def standard(call, read, step, url, proof, until):
    step(None, "q('a[href=\"/lab/\"]')", "01-home")
    step('a[href="/lab/"]', "q('button[value=start]')", "10-lab")
    step('button[value=start]', "q('#preview') && q('#result').innerText.includes('27.73 ms')", "11-app")
    instance = read("location.origin + location.pathname")
    call("Page.navigate", url=url + "/lab/")
    step(None, "q('button[value=stop]')", "11a-running")
    step("button[value=start]", "q('#preview') && q('#result').innerText.includes('33.64 Hz')", "11a-reentry")
    if instance != read("location.origin + location.pathname"):
        raise RuntimeError("重复启动生成了另一个工具实例")
    step("select[name=duration_ms]", "document.activeElement.name==='duration_ms'", "11a-duration")
    for key, code in [("Home", 36), ("ArrowDown", 40), ("Enter", 13)]:
        for kind in ("rawKeyDown", "keyUp"):
            call("Input.dispatchKeyEvent", type=kind, key=key, code=key, windowsVirtualKeyCode=code)
    step("#preview", "q('#result-title')?.innerText.includes('20 ms') && q('#result').innerText.includes('不可用')", "11b-short")
    if list((proof / "trial").glob("*/run.json")):
        raise RuntimeError("预览阶段产生记录")
    step("#run", "q('#result')?.dataset.snapshot && q('#save')", "11c-snapshot")
    first = read("q('#result').dataset.snapshot")
    step("select[name=duration_ms]", "document.activeElement.name==='duration_ms'", "11d-duration")
    for key, code in [("End", 35), ("Enter", 13)]:
        for kind in ("rawKeyDown", "keyUp"):
            call("Input.dispatchKeyEvent", type=kind, key=key, code=key, windowsVirtualKeyCode=code)
    step("#run", "q('#result')?.dataset.snapshot && q('#result-title').innerText.includes('2000 ms')", "11e-long")
    step('#snapshots button[value="' + first + '"]', "q('#result-title')?.innerText.includes('20 ms') && q('#save')", "11f-earlier")
    if list((proof / "trial").glob("*/run.json")):
        raise RuntimeError("临时快照被写入正式目录")
    step("#save", "q('#detail') && document.body.innerText.includes('" + first + "')", "12-run")
    records = list((proof / "trial").glob("*/run.json"))
    if len(records) != 1:
        raise RuntimeError("隔离运行目录数量错误")
    key = records[0].parent.name
    if key != first:
        raise RuntimeError("保存结果与所选快照编号不一致")
    step(None, "document.body.innerText.includes('" + key + "')", "13-id")
    step("#detail", "location.pathname==='/lab/trial/" + key + "/'", "13a-return")
    step('.experiment-nav a[href="/lab/"]', "q('button[value=stop]')", "14-status")
    step("button[value=stop]", "!q('button[value=stop]') && q('button[value=start]')", "15-stop")
    step('a[href="/lab/trial/' + key + '/"]', "q('h1').innerText.includes('隔离试运行') && document.body.innerText.includes('" + key + "')", "16-result")
