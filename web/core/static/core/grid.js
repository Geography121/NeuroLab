import {lifTrace} from './lif-trace.js'
import {factorStudy} from './factor-study.js'
// 事件来自服务端解析解，曲线只在相邻事件之间绘制。
(() => {
  const q = id => document.getElementById(id)
  const cells = JSON.parse(q('grid-data').textContent)
  const traces = JSON.parse(q('grid-traces').textContent)
  const links = [...document.querySelectorAll('.grid-map a')]
  const selected = () => links.findIndex(a => a.getAttribute('aria-current') === 'true')
  // 每个时长仅取首次出现放电的相邻两档，原始计数来自教学网格。
  const windows = [...new Set(cells.map(c => c.ms))]
  const edges = windows.map(ms => {
    const column = cells.filter(c => c.ms === ms).sort((l,r) => l.pa - r.pa)
    const index = column.findIndex(c => c.count > 0)
    if (index <= 0) return null
    const low = column[index-1], high = column[index]
    // 从静息起点到达阈值的解析条件。长窗下只显示趋近，避免舍入为 375。
    const minimum = 375 / -Math.expm1(-ms / 10)
    return {ms, low, high, minimum}
  }).filter(Boolean)
  const guide = document.querySelector('.grid-guide')
  guide.insertAdjacentHTML('beforebegin', `
    <section id="grid-boundary" class="panel" aria-labelledby="edge-title">
      <div class="edge-chart">
        <h2 id="edge-title">给它多久，才看得到第一次放电？</h2>
        <p>点一个时长，找出刚好把「零次」和「至少一次」分开的两档电流。</p>
        <div id="edge-bars" aria-label="观察时长与网格中最低放电电流"></div>
        <small>横向按时长分档（ms） · 柱高表示网格中能放电的最低电流（pA），从 0 起算。</small>
      </div>
      <div class="edge-detail">
        <div aria-live="polite">
          <strong id="edge-window"></strong>
          <div id="edge-pair"></div>
          <p id="edge-minimum"></p>
        </div>
        <button id="grid-bracket">把这两档放到网格里对照 ↑</button>
        <details><summary>为什么不是固定的 375 pA？</summary>
          <p>在这里的恒流 LIF 模型中，从 −70 mV 开始，要求在 T 毫秒内达到 −55 mV，最小电流为 375 / (1 − exp(−T/10)) pA。观察越久，这个值越接近 375 pA。恰好输入 375 pA 时，有限时间内仍达不到阈值。</p>
        </details>
      </div>
    </section>`)
  document.querySelector('.grid-unit').insertAdjacentHTML('afterend',
    '<a class="edge-jump" href="#grid-boundary">每一列最少需要多大电流？ ↓</a>')
  function inspectEdge(edge) {
    const {low, high, ms, minimum} = edge
    for (const bar of q('edge-bars').children) {
      bar.setAttribute('aria-pressed', String(bar.value === String(ms)))
    }
    q('edge-window').textContent = '只看前 ' + ms + ' ms'
    q('edge-pair').replaceChildren()
    for (const c of [low, high]) {
      const card = document.createElement('div')
      const title = document.createElement('b')
      title.textContent = c.pa + ' pA · ' + c.count + ' 次'
      card.append(title, c.first === null ? '持续输入也不会放电' :
        (c.count ? '首次在 ' + c.first.toFixed(2) + ' ms' : '首次晚了 ' + (c.first-ms).toFixed(2) + ' ms'))
      q('edge-pair').append(card)
    }
    const threshold = minimum < 375.005 ? '略高于 375 pA' : '约为 ' + minimum.toFixed(2) + ' pA'
    q('edge-minimum').textContent = '理论最小电流' + threshold + '。网格只取了部分电流值，第一档能放电的是 ' + high.pa + ' pA。'
    q('grid-bracket').onclick = () => {
      pinned = cells.indexOf(low)
      select(cells.indexOf(high))
      links[selected()].scrollIntoView({block:'center'})
    }
  }
  for (const edge of edges) {
    const button = document.createElement('button')
    button.value = edge.ms
    button.setAttribute('aria-label', edge.ms + ' ms，最低放电档 ' + edge.high.pa + ' pA')
    const bar = document.createElement('span')
    bar.style.height = (edge.high.pa / 6) + 'px'
    bar.textContent = edge.high.pa
    button.append(bar, String(edge.ms))
    button.onclick = () => inspectEdge(edge)
    q('edge-bars').append(button)
  }
  q('grid-boundary').hidden = !edges.length
  const key = c => c.pa + '-' + c.ms
  const ref = new URLSearchParams(location.search).get('ref')
  let pinned = cells.findIndex(c => key(c) === ref)
  // 回看控件随交互模块一起加载，静态模板只保留基础读数。
  q('grid-common').insertAdjacentHTML('beforebegin', `
    <div id="grid-replay" hidden>
      <label for="grid-moment">按事件逐步回看 <strong id="grid-clock"></strong></label>
      <input type="range" min="0" step="1" id="grid-moment">
      <div class="grid-steps">
        <button id="grid-prev">上一步</button>
        <button id="grid-cut">共同窗末</button>
        <button id="grid-next">下一步</button>
      </div>
      <div id="grid-readout"></div>
      <small>滑块每步跳到下一次放电或窗边界，步长不等。回看不改变提问参数。</small>
    </div>
  `)
  function lane(id, label, c, span) {
    const row = q(id)
    row.textContent = label + ' · ' + c.pa + ' pA · ' + c.ms + ' ms · ' + c.count + ' 次'
    const bar = document.createElement('div')
    bar.className = 'grid-lane'
    const observed = document.createElement('div')
    observed.style.width = (100 * c.ms / span) + '%'
    for (const time of c.events) {
      const tick = document.createElement('i')
      tick.style.left = (100 * time / c.ms) + '%'
      observed.append(tick)
    }
    bar.append(observed)
    row.append(bar)
  }
  // 游标只读取已有事件，逐步对齐两条时间轴，不用显示值反推放电。
  function replay(a, b, common, span) {
    const panel = q('grid-replay')
    panel.hidden = a === b
    if (panel.hidden) return
    const times = [...new Set([0, common, span, ...a.events, ...b.events])].sort((x,y) => x-y)
    const slider = q('grid-moment')
    const end = times.length - 1
    const cut = times.indexOf(common)
    slider.max = end
    function move(index) {
      slider.value = index
      const t = times[index]
      const stamp = t.toFixed(2) + ' ms'
      q('grid-clock').textContent = stamp
      slider.setAttribute('aria-valuetext', stamp)
      q('grid-prev').disabled = index === 0
      q('grid-next').disabled = index === end
      q('grid-cut').disabled = index === cut
      q('grid-reference').style.setProperty('--moment', (100 * t / span) + '%')
      function describe(c) {
        const n = c.events.filter(time => time <= t).length
        if (t > c.ms) return '已结束，共 ' + n + ' 次'
        if (t === c.ms) return '到达窗末，共 ' + n + ' 次'
        if (c.events.includes(t)) return '第 ' + n + ' 次放电'
        return '累计 ' + n + ' 次'
      }
      q('grid-readout').textContent = '参考 · ' + describe(a) + '\n当前 · ' + describe(b)
      if (t > common && (a.events.includes(t) || b.events.includes(t))) {
        q('grid-readout').textContent += '\n距短窗结束 ' + (t-common).toFixed(2) + ' ms'
      }
    }
    slider.oninput = () => move(slider.valueAsNumber)
    q('grid-prev').onclick = () => move(slider.valueAsNumber - 1)
    q('grid-next').onclick = () => move(slider.valueAsNumber + 1)
    q('grid-cut').onclick = () => move(cut)
    move(common === span ? 0 : cut)
  }
  function compare(i) {
    const a = cells[pinned], b = cells[i]
    q('grid-clear').hidden = q('grid-reference').hidden = !a
    q('grid-pin').textContent = a ? '改用当前格作参考' : '固定当前格做对照'
    q('grid-pin').disabled = pinned === i
    links.forEach((link, j) => {
      link.classList.toggle('pinned', j === pinned)
      link.search = '?pa=' + cells[j].pa + '&ms=' + cells[j].ms + (a ? '&ref=' + key(a) : '')
    })
    if (!a) return
    const span = Math.max(a.ms, b.ms), common = Math.min(a.ms, b.ms)
    const count = c => c.events.filter(t => t <= common).length
    lane('grid-a', '参考', a, span)
    lane('grid-b', '当前', b, span)
    replay(a, b, common, span)
    q('grid-axis').textContent = '0 至 ' + span + ' ms · 竖线表示放电' + (a.ms !== b.ms ? '，斜纹表示未观察' : '')
    q('grid-verdict').textContent = i === pinned ? '已固定，选另一格或按方向键' :
      a.pa === b.pa ? '电流相同，只改变观察时长' :
      a.ms === b.ms ? '时长相同，只改变电流' : '两个条件都变了，无法单独归因'
    q('grid-common').textContent = '共同前 ' + common + ' ms，参考 ' + count(a) + ' 次，当前 ' + count(b) + ' 次。' +
      (a.pa === b.pa && a.count !== b.count ? '多出的 ' + Math.abs(a.count-b.count) + ' 次都在短窗结束后。' :
      !a.count && !b.count && (a.first === null) !== (b.first === null) ?
        '两格都是零，但只有 ' + (a.first === null ? b.pa : a.pa) + ' pA 持续通电后会放电。' : '')
  }
  q('grid-tools').hidden = false
  q('grid-pin').onclick = () => { pinned = selected(); select(pinned) }
  q('grid-clear').onclick = () => {
    pinned = -1
    select(selected())
    links[selected()].scrollIntoView({block:'center',behavior:'instant'})
  }
  function show(i) {
    const {pa, ms, first, steady, events, count, limit} = cells[i]
    const path = lifTrace(traces[pa], events, ms, 640, 150)
    q('grid-trace').setAttribute('d', path)
    q('grid-graph').hidden = false
    q('grid-end').textContent = ms + ' ms'
    q('grid-input').textContent = pa + ' pA · ' + (pa / 1000).toFixed(3) + ' nA · ' + ms + ' ms'
    q('grid-answer').textContent = '窗内放电 ' + count + ' 次'
    q('grid-rate').textContent = (1000 * count / ms).toFixed(2) + ' Hz'
    q('grid-steady').textContent = steady.toFixed(2) + ' Hz'
    q('grid-why').textContent = first === null ?
      (pa === 375 ? '电位无限接近 −55 mV，但有限时间内不会达到阈值。' :
      '电位趋近 ' + limit.toFixed(1) + ' mV，低于阈值。延长观察窗也不会放电。') :
      (count ? '首次放电在第 ' + first.toFixed(2) + ' ms。此后每隔约 ' + (first + 2).toFixed(2) + ' ms 放电一次。' :
      '观察结束得太早。保持恒流，首次放电将在第 ' + first.toFixed(2) + ' ms 出现。')
    if (q('grid-ask')) {
      const pair = pinned >= 0 && pinned !== i
      q('grid-ask').search = '?kind=grid&pa=' + pa + '&ms=' + ms + (pair ? '&ref=' + key(cells[pinned]) : '')
      q('grid-ask').textContent = pair ? '带着这组对照提问 →' : '从这一格提问 →'
    }
    if (q('grid-experiment')) q('grid-experiment').elements.preset.value = pa + '-' + ms
    links[selected()].removeAttribute('aria-current')
    links[i].setAttribute('aria-current', 'true')
    links.forEach((a, j) => { a.tabIndex = i === j ? 0 : -1 })
    compare(i)
    syncDesign()
    const edge = edges.find(e => e.ms === ms)
    if (edge) inspectEdge(edge)
  }
  function select(i) {
    show(i)
    history.replaceState(null, '', links[i].href)
    links[i].focus({preventScroll:true})
  }
  links.forEach((a, i) => {
    a.addEventListener('click', e => {
      if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return
      e.preventDefault()
      select(i)
    })
    a.addEventListener('keydown', e => {
      const d = {ArrowUp:-8, ArrowDown:8, ArrowLeft:-1, ArrowRight:1}[e.key]
      if (!d || e.altKey || e.ctrlKey || e.metaKey) return
      e.preventDefault()
      if (links[i+d] && (Math.abs(d) === 8 || cells[i].pa === cells[i+d].pa)) select(i+d)
    })
  })
  const design = factorStudy(cells, traces, (a,b) => {
    pinned = a ? cells.indexOf(a) : -1
    select(cells.indexOf(b))
    links[selected()].scrollIntoView({block:'center'})
  })
  q('grid-verdict').after(design.jump)
  function syncDesign() {
    design.update(cells[pinned], cells[selected()])
  }
  show(selected())
  design.restore()
  if (location.hash === '#grid-boundary') q('grid-boundary').scrollIntoView()
})()
