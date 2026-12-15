(() => {
  const tools = document.querySelector("#history-tools");
  if (!tools) return;
  const rows = [...tools.parentElement.querySelectorAll("li[data-kind]")];
  if (!rows.length) return;
  const date = tools.querySelector("#history-date");
  const kind = tools.querySelector("#history-kind");
  // 使用页面显示的日期，避免浏览器再次换算时区。
  const days = new Map();
  for (const row of rows) {
    const day = row.querySelector("time").dateTime.slice(0, 10);
    row.dataset.day = day;
    days.set(day, (days.get(day) || 0) + 1);
  }
  for (const [day, count] of days) date.add(new Option(day + " · " + count + " 条", day));
  function refresh() {
    let count = 0;
    for (const row of rows) {
      const match = kind.value === "next" ? row.hasAttribute("data-next") :
        kind.value === "all" || kind.value === row.dataset.kind;
      row.hidden = !match || (date.value !== "all" && row.dataset.day !== date.value);
      if (!row.hidden) count++;
    }
    tools.querySelector("output").textContent = count ?
      "显示 " + count + " / " + rows.length + " 条" : "没有符合条件的记录，可重置筛选。";
  }
  tools.addEventListener("change", refresh);
  tools.querySelector("button").onclick = () => {
    date.value = kind.value = "all";
    refresh();
  };
  tools.hidden = false;
  refresh();
})();

// 示例和个人原话使用同一套回顾控件，示例只在列表页显示。
;(() => {
  const one = s => document.querySelector(s)
  const make = (tag, text) => {
    const el = document.createElement(tag)
    el.textContent = text
    return el
  }
  for (const item of document.querySelectorAll('.question-overview li')) {
    const link = make('a', '打开研究回顾 →')
    link.href = item.querySelector('h2 a').href + '#review'
    link.className = 'review-entry'
    item.append(link)
  }
  const journal = one('#journal')
  const sample = !journal && one('.question-start, .question-overview')
  if (!sample && (!journal || !one('.question-view h1'))) return
  const notes = sample ? [
    ['第 3 天 16:20','只改观察时长，400 pA 的首次放电仍在 27.73 ms。','换成 375 pA，再延长时间。'],
    ['第 3 天 09:00','30 ms 的窗口里看到了第一次放电。会是把窗口拉长才引起的吗？','检查两个窗口的前 20 ms 是否重合。'],
    ['第 2 天 14:15','如果膜电位还在上升，20 ms 可能只是太短了。','保持电流不变，观察 30 ms。'],
    ['第 1 天 10:30','400 pA 输入了 20 ms，一次也没放电。我猜电流不够。','看看结束时的膜电位。']
  ].map(([time,thought,next]) => ({time,thought,next,day:time.split(' ')[1]})) :
    [...journal.querySelectorAll('.thought-record')].map(n => ({
      id:n.dataset.entry,
      time:n.querySelector('time').textContent,
      day:n.querySelector('time').dateTime.slice(0,10),
      thought:n.querySelector('p').textContent,
      next:n.querySelector('details p')?.textContent
    }))
  const runs = [...document.querySelectorAll('section[aria-label="关联实验"] > p:not(.hint)')]
  const days = new Map()
  notes.forEach(({day}, i) => {
    if (!days.has(day)) days.set(day, [])
    days.get(day).push(i)
  })
  const open = make('button', sample ? '体验三天研究回顾　·　从猜想到验证　↗' :
    '研究回顾　·　' + days.size + ' 天思考　' + runs.length + ' 项实验　↗')
  open.id = 'review-open'
  if (sample) sample.before(open)
  else one('.question-view h1').after(open)
  const sheet = document.createElement('dialog')
  sheet.id = 'research-review'
  sheet.setAttribute('aria-labelledby','review-title')
  sheet.innerHTML = `
    <div class="review-bar"><strong>研究回顾</strong>
      <button id="review-write">接着写</button><button id="review-close" autofocus>关闭</button>
    </div>
    <div class="review-body">
      <h2 id="review-title"></h2>
      <div class="review-columns">
        <section id="review-notes"><h3>我的思考</h3>
          <div class="review-controls">
            <button id="review-older">← 早一条</button><select aria-label="选择思考记录"></select>
            <button id="review-newer">晚一条 →</button>
          </div>
          <div id="review-days" aria-label="按天查看最后一条思考"></div>
          <div id="review-pair" aria-live="polite">
            <div id="review-current"></div>
            <div id="review-baseline"></div>
          </div>
          <div id="review-choices">
            <button id="review-previous-day">上一个记录日</button>
            <button id="review-earliest">最早的想法</button>
            <select aria-label="选择更早的对照记录"></select>
          </div>
          <p id="review-prompt"></p>
        </section>
        <section id="review-runs"><h3>关联实验</h3></section>
      </div>
      <section id="review-origin"><h3>提问时的条件</h3></section>
    </div>`
  document.body.append(sheet)
  one('#review-title').textContent = sample ? '400 pA 足够让神经元放电吗？' : one('.question-view h1').textContent
  const picker = one('.review-controls select')
  const baseline = one('#review-choices select')
  const dayList = one('#review-days')
  const dayChoice = document.createElement('select')
  dayChoice.setAttribute('aria-label','按天查看最后一条思考')
  dayList.append(dayChoice)
  dayChoice.onchange = () => show(days.get(dayChoice.value)[0])
  const label = i => notes[i].time + ' · 第 ' + (notes.length-i) + ' 条'
  notes.forEach((n,i) => picker.add(new Option(label(i), i)))
  for (const [day, indices] of days) {
    const tab = make('button', (sample ? '第 ' + day + ' 天' : day) + ' · ' + indices.length + ' 条')
    tab.onclick = () => show(indices[0])
    tab.dataset.day = day
    dayChoice.add(new Option(tab.textContent,day))
    dayList.append(tab)
  }
  function excerpt(n, title) {
    const block = document.createElement('div')
    block.append(make('b',title), make('small',n.time + (sample ? ' · 示例' : ' · 北京时间')),
      make('p',n.thought))
    if (n.next) block.append(make('strong','下次继续'), make('p',n.next))
    const calendar = one('#open-calendar')
    if (!sample && calendar) {
      const link = make('a','查看当天的全部研究 →')
      link.href = calendar.href + '?day=' + n.day
      block.append(link)
    }
    return block
  }
  function show(i, reference = notes.length - 1) {
    picker.selectedIndex = i
    dayChoice.value = notes[i].day
    for (const tab of dayList.querySelectorAll('button')) tab.setAttribute('aria-pressed',String(tab.dataset.day === notes[i].day))
    one('#review-current').replaceChildren(excerpt(notes[i], i ? '选中的想法' : '最近的想法'))
    const oldest = i === notes.length - 1
    one('#review-older').disabled = oldest
    one('#review-newer').disabled = i === 0
    one('#review-baseline').hidden = one('#review-choices').hidden = oldest
    const prior = notes.findIndex((n,j) => j > i && n.day !== notes[i].day)
    one('#review-previous-day').disabled = prior < 0
    one('#review-previous-day').onclick = () => show(i,prior)
    one('#review-earliest').onclick = () => show(i)
    baseline.replaceChildren()
    for (let j=i+1;j<notes.length;j++) baseline.add(new Option(label(j), j))
    if (!oldest) {
      baseline.value = String(reference)
      one('#review-baseline').replaceChildren(excerpt(notes[reference], '早先的想法'))
    }
    one('#review-prompt').textContent = oldest ? '下一次观察能检验哪个猜想？' :
      '对照早先写下的下一步，哪条观察让你改变了想法？'
  }
  baseline.onchange = () => show(picker.selectedIndex,Number(baseline.value))
  if (notes.length) {
    picker.onchange = () => show(picker.selectedIndex)
    one('#review-older').onclick = () => show(picker.selectedIndex + 1)
    one('#review-newer').onclick = () => show(picker.selectedIndex - 1)
    show(0)
  } else {
    one('#review-current').textContent = '还没留下想法。哪些观察支持你的猜测？还有什么解释？'
    one('#review-baseline').hidden = one('#review-choices').hidden = true
  }
  dayList.hidden = days.size < 2
  one('.review-controls').hidden = notes.length < 2
  sheet.classList.toggle('review-multiple', notes.length > 1)
  if (sample) {
    one('.review-bar strong').textContent = '示例回顾 · 不保存'
    one('#review-notes h3').textContent = '三天里的四次思考'
    const go = make('a','用 20 和 30 ms 验证这个猜想 →')
    go.href = '/lab/grid/?pa=400&ms=30&ref=400-20'
    one('#review-runs').replaceChildren(go)
  }
  const records = one('#review-runs')
  if (!sample && !runs.length) records.append(make('p','尚未关联实验。'))
  for (const run of runs) {
    const card = document.createElement('div')
    card.append(run.cloneNode(true))
    const evidence = run.nextElementSibling
    if (evidence?.matches('.grid-evidence')) {
      for (const node of evidence.querySelectorAll('h4,span,p')) card.append(make('small',node.textContent))
    }
    records.append(card)
  }
  const compare = one('#grid-matched') || one('#linked-compare')
  const origin = one('#review-origin')
  const source = one('.source-record')
  if (source) {
    const copy = source.cloneNode(true)
    for (const node of copy.querySelectorAll('[id]')) node.removeAttribute('id')
    copy.querySelector('.eyebrow')?.remove()
    origin.append(copy)
  } else origin.hidden = true
  if (compare && !one('#grid-matched')) {
    const link = make('a',compare.textContent)
    link.href = compare.href
    records.append(link)
  }
  open.onclick = () => sheet.showModal()
  const target = notes.findIndex(n => n.id && location.hash === '#review-' + n.id)
  sheet.onclose = () => {
    if (location.hash === '#review' || target >= 0) history.replaceState(null, '', location.pathname + location.search)
  }
  one('#review-close').onclick = () => sheet.close()
  const input = one('#journal-form textarea')
  one('#review-write').hidden = !input
  one('#review-write').onclick = () => {
    sheet.close()
    input.closest('details').open = true
    input.focus()
    input.scrollIntoView({block:'center'})
  }
  if (target >= 0) show(target)
  if (location.hash === '#review' || target >= 0) open.click()
})()

// 用同一观察窗下的两条解析轨迹练习提出可检验的问题。
;(() => {
  const start = document.querySelector('.question-start, .question-overview')
  if (!start) return
  const lab = document.createElement('details')
  lab.id = 'review-demo'
  lab.open = start.matches('.question-start')
  lab.innerHTML = `
    <summary>推理练习　·　两条沉默的神经元</summary>
    <small>恒流 LIF 教学示例　·　不写入研究记录</small>
    <h2>前 20 ms 都没放电。再等 10 ms 呢？</h2>
    <svg viewBox="0 0 500 165" role="img" aria-label="从负七十毫伏出发的两条膜电位曲线，虚线为放电阈值">
      <path d="M48 28H470 M48 134H470 M329.33 28V134" stroke="#80a9a7" stroke-dasharray="4 4" fill="none"/>
      <g fill="#daece9" font-size="13"><text x="2" y="32">−55</text><text x="2" y="138">−70</text><text x="3" y="15">mV</text><text x="45" y="154">0</text><text x="305" y="154">20 ms</text><text x="443" y="154">30 ms</text><text x="62" y="19">放电阈值</text></g>
      <path id="demo-low" fill="none" stroke="#ffc379" stroke-width="3" stroke-dasharray="6 3"/>
      <path id="demo-high" fill="none" stroke="#65edce" stroke-width="3"/>
      <g id="demo-hit" visibility="hidden"><circle r="5" fill="#65edce"/><text x="-62" y="-10" fill="#65edce" font-size="13">27.73 ms</text></g>
    </svg>
    <div class="demo-key">┄ 375 pA　<span>━ 400 pA</span>　·　仅画到首次放电</div>
    <div class="demo-options"><button>都不放电</button><button>仅 400 pA 放电</button><button>都放电</button></div>
    <div aria-live="polite" id="demo-result"></div>
    <div id="demo-follow" hidden>
      <p>375 pA 的膜电位只会逼近阈值。400 pA 在 27.73 ms 到达阈值，前 20 ms 的沉默来自观察窗太短。</p>
      <p>换个条件试试。保持 400 pA，只改观察时长，你能把第一次放电夹在哪两个时长之间？</p>
      <a href="/lab/grid/?pa=400&amp;ms=30&amp;ref=400-20">带着 20 和 30 ms 去网格验证 →</a>
      <button id="demo-reset">重新预测</button>
    </div>`
  document.getElementById('review-open').before(lab)
  const get = s => lab.querySelector(s)
  const first = 10 * Math.log(16)
  const x = t => 48 + 422*t/30
  const point = (t,pa) => x(t) + ',' + (134 - 106 * pa/375 * -Math.expm1(-t/10))
  function draw(reveal) {
    for (const pa of [375,400]) {
      const end = reveal ? (pa === 400 ? first : 30) : 20
      const points = Array.from({length:121}, (_,i) => point(i*end/120,pa))
      get(pa === 400 ? '#demo-high' : '#demo-low').setAttribute('d','M'+points.join(' L'))
    }
    get('#demo-hit').setAttribute('transform','translate('+x(first)+' 28)')
    get('#demo-hit').setAttribute('visibility',reveal ? 'visible' : 'hidden')
    get('#demo-follow').hidden = !reveal
  }
  const choices = [...lab.querySelectorAll('.demo-options button')]
  function predict(index) {
    choices.forEach((b,i) => b.setAttribute('aria-pressed',String(i===index)))
    get('#demo-result').textContent = index < 0 ? '' : [
      '再看绿色曲线。它在延长的 10 ms 里碰到了阈值。',
      '预测吻合。只有绿色曲线在 20 到 30 ms 之间到达阈值。',
      '再看橙色虚线。它与阈值之间仍有距离。'
    ][index]
    draw(index >= 0)
  }
  choices.forEach((b,i) => b.onclick = () => predict(i))
  get('#demo-reset').onclick = () => { predict(-1); choices[0].focus() }
  predict(-1)
})()
