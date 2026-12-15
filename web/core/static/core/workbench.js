// 使用片段链接，保留浏览器前进、后退和原有的课程入口。
function openShelf() {
  if (location.hash === '#courses') {
    location.replace(document.querySelector('.main-nav a[href="/courses/"]').href)
    return
  }
  const links = [...document.querySelectorAll('#shelf nav a')]
  const active = links.find(a => a.hash === location.hash) || links[0]
  for (const a of links) {
    document.querySelector(a.hash).hidden = a !== active
    if (a === active) a.setAttribute('aria-current','location')
    else a.removeAttribute('aria-current')
  }
  if (location.hash === active.hash) document.querySelector('#shelf').scrollIntoView({block:'nearest'})
}
if (document.getElementById('shelf')) {
  window.addEventListener('hashchange', openShelf)
  openShelf()
}

// 前端只显示预计算样本和模型记录的事件，不按像素推断放电。
function startScope(data) {
  const get = id => document.getElementById(id)
  const clock = get('clock')
  const trace = get('trace')
  const compare = get('compare')
  const reference = get('reference')
  const buttons = document.querySelectorAll('#currents button')
  const x = t => 42 + 5*t
  const y = v => 26 + 12*(-55-v)
  let samples, selected
  function remember() {
    document.dispatchEvent(new CustomEvent('scope-position',{
      detail:{pa:Number(selected), sample:Number(clock.value), ref:compare.checked ? Number(reference.value) : null}
    }))
  }
  function overlay() {
    get('comparison').hidden = !compare.checked
    const path = get('reference-wave')
    if (!compare.checked) {
      path.removeAttribute('d')
      return
    }
    const [values,events] = data[reference.value]
    path.setAttribute('d',tracePath(values,events))
    const message = events.length ? events.length+' 次放电，首次在 '+events[0].toFixed(2)+' 毫秒' : '100 毫秒内没有放电'
    get('compare-result').textContent = '虚线 · '+message
    trace.setAttribute('aria-label', '实线 '+get('events').textContent+'。虚线 '+(Number(reference.value)/1000).toFixed(3)+' 纳安，'+message)
  }
  function inspect() {
    const i = Number(clock.value)
    const time = (i/10).toFixed(1)
    const probe = get('probe')
    probe.setAttribute('transform', 'translate('+x(i/10)+' 0)')
    probe.setAttribute('visibility','visible')
    probe.querySelector('circle').setAttribute('cy', y(samples[i]))
    let reading = time+' 毫秒　'+samples[i].toFixed(4)+' 毫伏'
    if (compare.checked) reading += '　虚线 '+data[reference.value][0][i].toFixed(4)+' 毫伏'
    get('sample').textContent = reading
    clock.setAttribute('aria-valuetext', reading)
  }
  function select(pa) {
    if (reference.value === pa) reference.value = selected && selected !== pa ? selected : (pa==='380'?'400':'380')
    for (const option of reference.options) option.disabled = option.value === pa
    selected = pa
    const [values, events] = data[pa]
    samples = values
    get('interpret').textContent = {
      370: '电压逐渐接近 −55.2 毫伏，始终低于门槛。',
      375: '临界电流下，曲线看似贴上门槛，100 毫秒时仍差约 0.00068 毫伏。模型没有放电。',
      380: '换成 0.400 纳安，看看第一个橙点往哪个方向移动。',
      400: '比较相邻两个橙点之间的距离。这个模型每次放电后都会回到相同的起点。'
    }[pa]
    for (const b of buttons) b.setAttribute('aria-pressed', b.value === pa)
    get('wave').setAttribute('d',tracePath(values,events))
    get('markers').replaceChildren()
    for (const time of events) {
      const dot = document.createElementNS('http://www.w3.org/2000/svg','circle')
      dot.setAttribute('cx',x(time))
      dot.setAttribute('cy',26)
      dot.setAttribute('r',5)
      get('markers').append(dot)
    }
    get('events').textContent = events.length ? events.length+' 次放电 · '+events.map(t=>t.toFixed(2)).join(' / ')+' 毫秒' : '100 毫秒内没有放电'
    trace.setAttribute('aria-label','膜电位随时间的变化，'+get('events').textContent)
    overlay()
    inspect()
  }
  clock.oninput = () => {inspect();remember()}
  // 映射到原始采样点。放电事件有单独的精确时刻，不把最近的采样点当成事件。
  function seek(e) {
    const point = new DOMPoint(e.clientX,e.clientY).matrixTransform(trace.getScreenCTM().inverse())
    clock.value = Math.round((point.x-x(0))/(x(100)-x(0))*Number(clock.max))
    inspect()
  }
  trace.onpointerdown = e => {
    if (!e.isPrimary || e.button !== 0) return
    trace.setPointerCapture(e.pointerId)
    seek(e)
  }
  trace.onpointermove = e => {
    if (e.isPrimary && trace.hasPointerCapture(e.pointerId)) seek(e)
  }
  trace.onlostpointercapture = remember
  compare.onchange = reference.onchange = () => {select(selected);remember()}
  for (const b of buttons) b.onclick = () => {select(b.value);remember()}
  function restore() {
    const args = new URLSearchParams(location.hash.slice(1))
    const pa = args.get('pa'), sample = args.get('sample')
    const valid = [...buttons].some(b=>b.value===pa) && /^([0-9]{1,3}|1000)$/.test(sample)
    clock.value = valid ? sample : 200
    const ref = args.get('ref')
    compare.checked = valid && ref !== pa && [...buttons].some(b=>b.value===ref)
    reference.value = compare.checked ? ref : '380'
    select(valid ? pa : '400')
  }
  get('reset').onclick = () => {
    history.replaceState(null,'',location.pathname+location.search)
    restore()
    remember()
  }
  restore()
  window.addEventListener('hashchange',()=>{if(location.hash.startsWith('#pa='))restore()})
  clock.disabled = get('currents').disabled = get('reset').disabled = compare.disabled = false
}
function tracePath(values, events) {
    let path = 'M42 '+(26+12*(-55-values[0])), j = 0
    for (let i=1; i<values.length; i++) {
      if (j<events.length && events[j]<=i/10) {
        path += ' L'+(42+5*events[j++])+' 26 V206'
      }
      path += ' L'+(42+i/2)+' '+(26+12*(-55-values[i])).toFixed(4)
    }
    return path
}
if (document.getElementById('instrument')) {
  if (typeof records !== 'undefined') startScope(records)
  else document.getElementById('sample').textContent = '未能加载本地模拟记录，请刷新页面。'
}
