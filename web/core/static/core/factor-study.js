import {lifTrace} from './lif-trace.js'

// 四个角共用同一份网格事件和电位采样。只在明确选择后把一组条件送回网格。
export function factorStudy(cells, traces, choose) {
  const panel = document.createElement('section')
  panel.id = 'factor-study'
  panel.className = 'panel'
  panel.setAttribute('aria-labelledby','factor-title')
  panel.innerHTML = `
    <header><div><small>对照实验　/　2 × 2</small>
      <h2 id="factor-title">是电流变强了，还是多等了一会儿？</h2></div>
      <button id="factor-reset">恢复示例</button></header>
    <div class="factor-layout">
      <div>
        <div id="factor-cells"></div>
        <section class="scan" aria-label="放电时间线">
          <div><b>沿时间找放电</b> <a id="scan-link">重开此刻（可收藏）</a></div>
          <div id="scan-tracks" aria-hidden="true"></div>
          <input type="range" id="scan-step" min="0" aria-label="按时间顺序逐个查看事件和窗界">
          <div id="scan-readout" aria-live="polite"></div>
          <div class="scan-buttons">
            <button id="scan-start">起点</button><button id="scan-short">短窗结束</button>
            <button id="scan-first">首次放电</button><button id="scan-end">长窗结束</button>
          </div>
          <small>金线是短窗终点，白点是放电，竖线是当前时刻。滑块按事件和窗界逐步移动，可用方向键。</small>
          <section id="window-trial" class="trial-window" aria-label="改变短窗复验">
            <button id="scan-trial">固定两档电流，只改短窗</button>
            <div id="scan-diff" hidden>
              <strong>只改短窗，放电次数会变吗？</strong>
              <div class="scan-buttons">
                <button id="scan-shorten"></button><button id="scan-extend"></button>
              </div>
              <div id="scan-change" aria-live="polite"></div>
              <small>原条件只在本页保留。复制摘录可带走前后两组链接，提问只记录当前四格。</small>
              <div class="scan-buttons">
                <button id="scan-undo">回到原来时刻</button>
                <button id="scan-keep">保留新条件</button>
              </div>
            </div>
          </section>
          <details><summary>带走这次观察</summary>
            <label>观察摘录（含本机恢复链接）<textarea id="scan-note" rows="6" readonly></textarea></label>
            <button id="scan-copy">复制观察摘录</button> <span role="status" id="scan-status"></span>
          </details>
        </section>
        <label><input type="checkbox" id="factor-align"> 统一时间轴</label>
        <small id="factor-scale"></small>
        <small>从 −70 mV 起步，虚线为 −55 mV 阈值。靠近阈值时曲线可能看似重合，请以事件计数为准。复位线仅作示意。</small>
      </div>
      <div class="factor-side">
        <b>选两档电流和两个观察窗</b>
        <div id="factor-controls">
          <label>较小电流<select></select></label><label>较大电流<select></select></label>
          <label>短窗<select></select></label><label>长窗<select></select></label>
        </div>
        <div id="factor-result" aria-live="polite"></div>
        <strong>横向比较 · 只延长时间</strong>
        <div class="factor-actions"><button id="factor-row-0"></button><button id="factor-row-1"></button></div>
        <strong>纵向比较 · 只提高电流</strong>
        <div class="factor-actions"><button id="factor-col-0"></button><button id="factor-col-1"></button></div>
        <small>选一组回到网格，逐次回放或带着两格提问。点曲线可单独查看。</small>
      </div>
    </div>
    <details><summary>为什么延长时间会改变计数？</summary>
      <p>固定直流输入和初始状态后，这个模型在共同时间段内的轨迹相同。延长窗口只是把后面的事件也算进来。比较两种电流时，要让观察时间相同。这里的次数差只描述所选条件下的模型输出。</p>
      <a href="/lab/scope/#lif-tau">从时间常数理解充电过程 →</a>　
      <a href="/lab/scope/#lif-paper">真实论文怎样检验放电时间的预测？ →</a>
    </details>`
  document.querySelector('.grid-layout').after(panel)
  const jump = document.createElement('a')
  jump.href = '#factor-study'
  jump.textContent = '补齐另外两格，分别检验两个条件 ↓'
  const entry = jump.cloneNode()
  entry.textContent = '四格对照实验 ↓'
  document.querySelector('#grid-study h1').after(entry)
  const get = id => panel.querySelector('#factor-' + id)
  const controls = [...panel.querySelectorAll('select')]
  const values = key => [...new Set(cells.map(c => c[key]))].sort((a,b) => a-b)
  const pa = values('pa'), ms = values('ms')
  const defaults = [375,400,20,100]
  let settings = defaults
  controls.forEach((select,i) => {
    for (const n of i < 2 ? pa : ms) select.add(new Option(n + (i < 2 ? ' pA' : ' ms'),n))
    select.onchange = () => render(controls.map(c => Number(c.value)))
  })
  const scan = id => panel.querySelector('#scan-' + id)
  let baseline = null
  function compareWindows(rows, short, long) {
    scan('diff').hidden = !baseline
    scan('trial').hidden = !!baseline
    scan('trial').disabled = long === ms[1]
    scan('trial').textContent = long === ms[1] ? '请先把长窗调到 30 ms 或以上' : '固定两档电流，只改短窗'
    controls.forEach((control,i) => { control.disabled = !!baseline && i !== 2 })
    if (!baseline) return
    for (const [id,delta] of [['shorten',-1],['extend',1]]) {
      const button = scan(id)
      const target = ms[ms.indexOf(short)+delta]
      button.disabled = !target || target >= long
      button.textContent = button.disabled ? (delta<0 ? '已到最短' : '下一档是长窗') :
        (delta<0 ? '缩短到 ' : '延长到 ') + target + ' ms'
      button.onclick = () => render([settings[0],settings[1],target,long])
    }
    const before = baseline.settings[2]
    const change = scan('change')
    const title = document.createElement('strong')
    title.textContent = '短窗 '+before+' → '+short+' ms · 长窗固定 '+long+' ms'
    change.replaceChildren(title)
    for (const row of rows) {
      const count = t => row.events.filter(e=>e<=t).length
      const line = document.createElement('div')
      const n = count(before), m = count(short)
      const label = document.createElement('b')
      label.textContent = row.pa+' pA　'+n+' → '+m+' 次'
      line.append(label)
      const rail = document.createElement('div')
      rail.className = 'trial-rail'
      rail.setAttribute('aria-hidden','true')
      for (const t of [before,short]) {
        const marker = document.createElement('i')
        marker.style.left = 100*t/long+'%'
        rail.append(marker)
      }
      for (const t of row.events) {
        const dot = document.createElement('span')
        dot.style.left = 100*t/long+'%'
        dot.classList.toggle('changed',t>Math.min(before,short) && t<=Math.max(before,short))
        rail.append(dot)
      }
      line.append(rail)
      const explanation = document.createElement('small')
      explanation.textContent = m===n ? (before===short ? '原始条件，等待调整短窗。' :
        '两条窗界之间没有放电。') : (m>n?'新纳入':'不再计入')+' '+Math.abs(m-n)+
        ' 次，涉及的第一处放电在 '+row.events[Math.min(m,n)].toFixed(2)+' ms。'
      line.append(explanation)
      change.append(line)
    }
    const key = document.createElement('small')
    key.textContent = '金线为原窗界，青线为新窗界，亮点为计数发生变化的事件。放电本身的时刻没变。'
    change.append(key)
  }
  function beginTrial() {
    baseline = {settings, moment:current(), aligned:get('align').checked, link:scan('link').href}
    render(settings,baseline.moment)
    const extend = scan('extend')
    ;(extend.disabled ? scan('shorten') : extend).focus({preventScroll:true})
    scan('diff').scrollIntoView({block:'center',behavior:'instant'})
  }
  scan('trial').onclick = beginTrial
  function finishTrial(restore) {
    const original = baseline
    baseline = null
    if (restore) get('align').checked = original.aligned
    render(restore ? original.settings : settings,restore ? original.moment : current())
    scan('trial').focus()
  }
  scan('undo').onclick = () => finishTrial(true)
  scan('keep').onclick = () => finishTrial(false)
  const ask = document.querySelector('#grid-ask[data-scan-enabled]')?.cloneNode(false)
  if (ask) {
    ask.id = 'scan-ask'
    ask.textContent = '带着四格和此刻提问 →'
    scan('readout').closest('.scan').append(ask)
  }
  scan('copy').onclick = async () => {
    const note = scan('note')
    try {
      await navigator.clipboard.writeText(note.value)
      scan('status').textContent = '已复制'
    } catch {
      note.focus()
      note.select()
      scan('status').textContent = '已选中，请按 Ctrl+C'
    }
  }
  function timeline(rows, short, long, moment) {
    const events = rows.flatMap(row => row.events)
    const stops = [...new Set([0,short,long,...events])].sort((a,b) => a-b)
    const slider = scan('step')
    slider.max = stops.length-1
    const tracks = scan('tracks')
    tracks.replaceChildren()
    tracks.style.setProperty('--window',100*short/long+'%')
    for (const row of rows) {
      const line = document.createElement('div')
      line.textContent = row.pa+' pA'
      const rail = document.createElement('span')
      for (const t of row.events) {
        const dot = document.createElement('i')
        dot.style.left = 100*t/long+'%'
        rail.append(dot)
      }
      line.append(rail)
      tracks.append(line)
    }
    function seek(t) {
      slider.value = stops.indexOf(t)
      tracks.style.setProperty('--now',100*t/long+'%')
      const counts = rows.map(row => row.pa+' pA 已放电 '+row.events.filter(e=>e<=t).length+' 次')
      const at = t===short ? '短窗结束' : t===long ? '长窗结束' : t>short ? '仅长窗可见' : '两窗共有'
      const firing = rows.filter(row=>row.events.includes(t)).map(row=>row.pa)
      scan('readout').textContent = t.toFixed(2)+' ms · '+at+
        (firing.length ? ' · '+firing.join('、')+' pA 放电' : '')+'｜'+counts.join('，')
      slider.setAttribute('aria-valuetext',scan('readout').textContent)
      const url = new URL(document.querySelector('.grid-map a[aria-current]').href)
      url.searchParams.set('scan',[...settings,t,Number(get('align').checked)].join(','))
      url.hash = 'factor-study'
      scan('link').href = url.href
      scan('status').textContent = ''
      scan('note').value = ['LIF 恒流模型 · 四格观察（未生成实验记录）',
        ...rows.map(row => row.pa+' pA｜'+short+' ms 内 '+row.events.filter(e=>e<=short).length+
          ' 次，'+long+' ms 内 '+row.count+' 次'),
        scan('readout').textContent, url.href,
        ...(baseline ? ['原条件：'+baseline.link, ...Array.from(scan('change').children,
          item=>item.textContent)] : [])].join('\n')
      if (ask) {
        ask.search = new URLSearchParams({kind:'grid',pa:rows[1].pa,ms:long,
          ref:rows[0].pa+'-'+short,scan:url.searchParams.get('scan')})
      }
    }
    slider.oninput = () => seek(stops[slider.value])
    scan('first').disabled = !events.length
    scan('first').textContent = events.length ? '首次放电' : '窗内无放电'
    scan('first').onclick = () => seek(Math.min(...events))
    scan('start').onclick = () => seek(0)
    scan('short').onclick = () => seek(short)
    scan('end').onclick = () => seek(long)
    seek(stops.includes(moment) ? moment : short)
    return () => stops[slider.value]
  }
  let current
  function render(next,moment) {
    settings = next
    const [low,high,short,long] = next
    controls.forEach((select,i) => {
      select.value = next[i]
      for (const o of select.options) o.disabled = i%2 ? Number(o.value)<=next[i-1] : Number(o.value)>=next[i+1]
    })
    const group = [low,high].flatMap(p => [short,long].map(t => cells.find(c => c.pa===p && c.ms===t)))
    const cards = get('cells')
    const aligned = get('align').checked
    get('scale').textContent = aligned ? '四格均为 0 至 ' + long + ' ms，斜纹区未观察。' :
      '每格铺满各自的观察窗。要比较斜率，请统一时间轴。'
    cards.replaceChildren()
    for (const c of group) {
      const card = document.createElement('button')
      card.innerHTML = `<span>${c.pa} pA · ${c.ms} ms</span><b>${c.count} 次</b>
        <svg viewBox="0 0 300 80" preserveAspectRatio="none" aria-hidden="true">
          <path d="M0 0H300" stroke="#ffc983" stroke-dasharray="5 4"/>
          <path d="${lifTrace(traces[c.pa],c.events,c.ms,aligned ? 300*c.ms/long : 300,80)}" fill="none" stroke="#85f2d3" stroke-width="1.8" vector-effect="non-scaling-stroke"/>
        </svg><small></small>`
      if (aligned && c.ms < long) {
        const svg = card.querySelector('svg')
        svg.classList.add('factor-cut')
        svg.style.setProperty('--cut',100*c.ms/long + '%')
      }
      card.querySelector('small').textContent = c.first === null ? '持续输入也不放电' :
        (c.count ? '首次 ' : '窗外首次 ') + c.first.toFixed(2) + ' ms'
      card.onclick = () => choose(null,c)
      cards.append(card)
    }
    const [a,b,c,d] = group
    compareWindows([b,d],short,long)
    current = timeline([b,d],short,long,moment)
    const pair = (id, u, v, label) => {
      const button = get(id)
      button.textContent = label + ' · ' + u.count + ' → ' + v.count + ' 次'
      button.onclick = () => choose(u,v)
    }
    pair('row-0',a,b,low + ' pA')
    pair('row-1',c,d,high + ' pA')
    pair('col-0',a,c,short + ' ms')
    pair('col-1',b,d,long + ' ms')
    const left = b.count-a.count, right = d.count-c.count
    get('result').textContent = '观察窗延长 ' + (long-short) + ' ms，' + low + ' pA 新增 ' + left +
      ' 次放电，' + high + ' pA 新增 ' + right + ' 次。' +
      (left === right ? '两档新增次数相同，放电时刻未必相同。' :
        '两档新增次数相差 ' + Math.abs(right-left) + ' 次。')
  }
  get('align').onchange = () => render(settings,current())
  get('reset').onclick = () => {
    baseline = null
    get('align').checked = false
    render(defaults)
  }
  render(defaults)
  return {
    jump,
    update(a,b) {
      if (baseline) {
        baseline = null
        render(settings,current())
      }
      jump.hidden = !a || a.pa === b.pa || a.ms === b.ms
      if (!jump.hidden) render([Math.min(a.pa,b.pa),Math.max(a.pa,b.pa),Math.min(a.ms,b.ms),Math.max(a.ms,b.ms)])
      else if (!a && settings !== defaults) render(defaults)
    },
    restore() {
      const raw = new URLSearchParams(location.search).get('scan')
      if (raw && raw.split(',').length===6) {
        const [a,b,c,d,t,align] = raw.split(',').map(Number)
        if (pa.includes(a) && pa.includes(b) && a<b && ms.includes(c) && ms.includes(d) && c<d) {
          get('align').checked = align===1
          render([a,b,c,d],t)
        }
      }
      if (location.hash === '#factor-study') panel.scrollIntoView()
      if (location.hash === '#window-trial' && settings[3] > ms[1]) beginTrial()
    }
  }
}
