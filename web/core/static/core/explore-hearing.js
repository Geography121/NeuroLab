// 每格 50 微秒。短波包在整个延迟范围内都落在采样窗里。
export function hearing(root) {
  root.innerHTML = `<div class="ex-plot"><svg viewBox="0 0 600 390" role="img"
    aria-label="双耳收到的波包、补偿后叠图和各补偿量的相关曲线"></svg></div>
    <div class="ex-copy"><h3>只差几百微秒，哪只耳朵先听到？</h3>
    <label>右耳相对左耳的延迟 <output></output>
      <input type="range" min="-600" max="600" step="50" value="350"></label>
    <label>将右耳信号提前 <output></output>
      <input type="range" min="-600" max="600" step="50" value="0"></label>
    <output aria-live="polite"></output>
    <p>移动第二个滑块，让两条波形重合。再改变第一项，观察相关峰如何移动。</p>
    <button type="button">自动对齐</button>
    <details><summary>怎样从波形估计时差？</summary>
    <p>左耳信号 L 是合成短波包，右耳 R 是它的延迟副本。每格 50 微秒，负提前量表示推迟。对每个候选提前量 k，计算 Σ L[i] R[i+k]，再除以两段信号各自平方和的平方根之积。窗外补零。</p>
    <p>这里只比较到达时间，忽略反射、响度差与头部形状。先到的一侧提供方位线索，单凭时差无法唯一确定声源位置。此图无音频播放。</p></details></div>`
  const [delay, shift] = root.querySelectorAll('input')
  const [d, s, result] = root.querySelectorAll('output')
  const svg = root.querySelector('svg')
  const samples = Array.from({length:101}, (_, i) => i - 50)
  const offsets = Array.from({length:25}, (_, i) => i - 12)
  const pulse = i => Math.abs(i)>20 ? 0 : Math.cos(i*.44)*Math.exp(-i*i/86)
  const energy = samples.reduce((sum,i) => sum + pulse(i)**2, 0)
  const gold = '#ffcf76', mint = '#66e1d3'
  const signed = n => (n>0?'+':'') + n + ' μs'
  let peak
  function draw() {
    const lag = delay.valueAsNumber/50, k = shift.valueAsNumber/50
    const scores = offsets.map(j => samples.reduce((sum,i) =>
      sum + pulse(i)*pulse(i+j-lag), 0)/energy)
    peak = scores.indexOf(Math.max(...scores))
    root.datasetSnapshot = () => ({
      name: `双耳相关 · 延迟 ${signed(lag*50)} · 当前提前 ${signed(k*50)}`,
      x: '右耳提前量（μs）', y: '归一化相关（无量纲）',
      rows: scores.map((score, i) => [offsets[i]*50, score]),
    })
    d.textContent = signed(lag*50)
    s.textContent = signed(k*50)
    const lead = lag===0 ? '同时到达' : lag>0 ? '左耳先到' : '右耳先到'
    result.textContent = lead + ' · 当前相关 ' + scores[k+12].toFixed(3)
    function wave(y, delta, color) {
      const points = samples.map(i => [302+5*i, y-32*pulse(i-delta)]).join(' ')
      return `<polyline points="${points}" fill="none" stroke="${color}" stroke-width="${color===mint ? 5 : 2.5}"/>`
    }
    svg.innerHTML = `<g font-size="19" fill="#e1f4ff">
      <text x="24" y="31" fill="${mint}">左耳</text><text x="98" y="31" fill="${gold}">右耳</text>
      <text x="570" y="31" text-anchor="end">时间 → 5 ms</text>
      ${wave(82,0,mint)}${wave(82,lag,gold)}
      <text x="24" y="146">补偿后</text>
      ${wave(185,0,mint)}${wave(185,lag-k,gold)}
      <path d="M24 232H576 M50 302H554 M302 252V354" stroke="#456477"/>
      <text x="24" y="252">相关</text>
      <polyline points="${scores.map((v,i)=>[50+21*i,302-50*v]).join(' ')}"
        fill="none" stroke="${mint}" stroke-width="3"/>
      <circle cx="${302+21*k}" cy="${302-50*scores[k+12]}" r="7" fill="${gold}"/>
      <text x="50" y="378">−600</text><text x="302" y="378" text-anchor="middle">提前量 0</text>
      <text x="554" y="378" text-anchor="end">+600 μs</text></g>`
  }
  root.addEventListener('input',draw)
  root.querySelector('button').onclick = () => {
    shift.value = offsets[peak]*50
    draw()
  }
  draw()
}
