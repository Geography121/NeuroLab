// 计数取自示波器同一份预计算事件。旧版已打开的首页也可单独加载曲线数据。
(async () => {
  const root = document.getElementById('observe')
  if (!root) return
  const {lifTrace, samples} = await import('./lif-trace.js')
  const find = selector => root.querySelector(selector)
  const design = document.createElement('a')
  design.textContent = '四格对照实验 →'
  find('#observe-grid')?.after(design)
  const trial = document.createElement('a')
  trial.href = '/lab/grid/?pa=400&ms=20#window-trial'
  trial.textContent = '多看 10 ms，会多一次放电吗？ →'
  design.after(trial)
  const events = Array.from(find('#obs-data').content.querySelectorAll('#window-1000 line'),
    line => Number(line.getAttribute('x1')))
  const buttons = root.querySelectorAll('[data-window]')
  function show(duration) {
    const spikes = events.filter(t => t <= duration)
    const x = t => (1000 * t / duration).toFixed(3)
    const trace = lifTrace(samples, spikes, duration, 1000, 160)
    find('#obs-voltage').setAttribute('d', trace)
    find('#obs-events').setAttribute('d', spikes.map(t => 'M' + x(t) + ' -20V0').join(''))
    find('#obs-mid').textContent = duration / 2
    find('#obs-end').textContent = duration + ' ms'
    find('#observe-count').textContent = spikes.length + ' 次放电'
    find('#obs-explain').textContent = {
      20: '试着把观察窗延长到 100 ms，看看膜电位能否达到阈值。',
      100: '电流没变。第 27.73 ms 才发生首次放电，所以只看前 20 ms 就会错过它。',
      1000: '一秒内数到 33 次，即 33 Hz。用相邻放电的时间间隔估计，稳态频率约为 33.64 Hz。'
    }[duration]
    find('#obs-first').textContent = spikes.length ? spikes[0].toFixed(2) + ' ms' : '未观察到'
    const ask = find('#observe-ask')
    const grid = find('#observe-grid')
    if (grid) grid.href = '/lab/grid/?pa=400&ms=' + duration
    design.href = '/lab/grid/?pa=400&ms=' + duration + '&ref=375-' + (duration === 20 ? 100 : 20) + '#factor-study'
    if (ask) ask.href = '/research/new/?kind=window&duration=' + duration
    for (const button of buttons) button.setAttribute('aria-pressed', Number(button.dataset.window) === duration)
  }
  for (const button of buttons) button.addEventListener('click', () => show(Number(button.dataset.window)))
  find('.obs-controls').hidden = false
  function restore() {
    const match = /^#observe-(20|100|1000)$/.exec(location.hash)
    if (match) {
      show(Number(match[1]))
      root.focus()
      root.scrollIntoView({block: 'nearest'})
    }
  }
  show(20)
  restore()
  window.addEventListener('hashchange', restore)
})()
