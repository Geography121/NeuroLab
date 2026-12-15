// 只保存两台浏览工具的位置，不记录搜索词、标题或实验数据。
(() => {
  function openHelp() {
    const help = document.getElementById('run-help')
    if (help && location.hash === '#run-help') help.open = true
  }
  openHelp()
  window.addEventListener('hashchange', openHelp)
  const key = name => 'neurolab.position.v1.' + name
  function read(name) {
    try { return JSON.parse(localStorage.getItem(key(name))) }
    catch { return null }
  }
  function keep(name, value) {
    try { localStorage.setItem(key(name), JSON.stringify(value)) }
    catch { /* 隐私窗口中仍可正常浏览。 */ }
  }
  const places = {free:'自由浏览', callosum:'胼胝体', pons:'脑桥', cerebellum:'小脑'}
  const inside = (n, low, high) => Number.isInteger(n) && n >= low && n <= high
  function show() {
    const atlas = document.getElementById('resume-atlas')
    const scope = document.getElementById('resume-scope')
    if (!atlas || !scope) return
    const a = read('atlas'), s = read('scope')
    for (const link of [atlas, scope]) {
      const caption = link.querySelector('small')
      caption.dataset.defaultText ??= caption.textContent
      caption.textContent = caption.dataset.defaultText
      link.hash = ''
      link.removeAttribute('title')
    }
    if (a && Object.hasOwn(places,a.place) && inside(a.x,-98,98) &&
        inside(a.y,-134,98) && inside(a.z,-72,116)) {
      atlas.hash = a.place + '?' + new URLSearchParams({x:a.x,y:a.y,z:a.z})
      atlas.querySelector('small').textContent = '继续 · '+places[a.place]
      atlas.title = '恢复此浏览器上次位置 · MNI ('+[a.x,a.y,a.z].join(', ')+') mm'
    }
    if (s && [370,375,380,400].includes(s.pa) && inside(s.sample,0,1000)) {
      scope.hash = 'pa='+s.pa+'&sample='+s.sample
      const paired = [370,375,380,400].includes(s.ref) && s.pa !== s.ref
      if (paired) scope.hash += '&ref='+s.ref
      scope.querySelector('small').textContent = '继续 · '+(s.pa/1000).toFixed(3)+' nA'+(paired?' 对照':'')
      scope.title = '恢复此浏览器上次读数 · '+(s.sample/10).toFixed(1)+' ms'
    }
  }
  // 直接打开默认页不覆盖上一次主动探索的位置。
  let initialized = false
  document.addEventListener('atlas-position', e => {
    const place = location.hash.slice(1).split('?')[0] || 'free'
    if (initialized || place !== 'free') keep('atlas',{...e.detail,place})
    initialized = true
  })
  document.addEventListener('scope-position', e => keep('scope',e.detail))
  window.addEventListener('pageshow',show)
  window.addEventListener('storage',show)
})()
