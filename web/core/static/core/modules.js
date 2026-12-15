// 工作台入口的线刻图案仅作导航，不表示脑区边界或实验数据。
function drawEmblem(svg) {
  function path(d, width=1, opacity=1) {
    const node=document.createElementNS('http://www.w3.org/2000/svg','path')
    node.setAttribute('d',d)
    node.setAttribute('stroke-width',width)
    node.setAttribute('opacity',opacity)
    node.style.setProperty('--delay', (svg.childElementCount * 7)+'ms')
    svg.append(node)
  }
  switch(svg.dataset.fig) {
    case 'atlas':
      for(let i=0;i<14;i++){
        const a=1-i*.059
        for(const side of [1,-1]){
          const x=t=>120+side*(3+a*t), y=t=>67+a*t
          path(`M${x(0)} ${y(-40)} C${x(2)} ${y(-72)} ${x(44)} ${y(-50)} ${x(49)} ${y(-19)} S${x(53)} ${y(31)} ${x(22)} ${y(51)} Q${x(-4)} ${y(65)} ${x(0)} ${y(22)} Q${x(15)} ${y(5)} ${x(0)} ${y(-40)}Z`,1.35)
        }
      }
      path('M120 1V133M38 65H202',.8,.5)
      break
    case 'wave':
      for(let i=0;i<28;i++){
        const t=i/27
        let line=''
        for(let x=14;x<=226;x+=2){
          const u=x-98-43*t
          const y=54+28*t+Math.sin(u*.087+t*3)*Math.exp(-u*u/2750)*50
          line+=(x===14?'M':'L')+x+' '+y.toFixed(2)
        }
        path(line,1.15,.83)
      }
      break
    case 'notes':
      for(let i=0;i<=18;i++){
        const dy=i*2.1
        for(const s of [-1,1]){
          path(`M120 ${68+dy} Q${120+28*s} ${10+dy*2.5} ${120+s*(62+i)} ${14+dy*2.1} L${120+s*(77+i)} ${47+dy*1.5} Q${120+34*s} ${39+dy*1.63} 120 110Z`,1,.85)
        }
      }
      break
    case 'papers':
      for(let i=0;i<16;i++){
        const y=11+3*i
        path(`M42 ${y+34}l91 -32 65 29 -91 32Z`,1.1)
      }
      for(let i=0;i<5;i++)path(`M${81+6*i} ${43+i*2.7}l53 -19`,1.6)
  }
}
document.querySelectorAll('[data-fig]').forEach(drawEmblem)
