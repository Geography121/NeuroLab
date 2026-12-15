import {direction} from './explore-direction.js'
import {phase} from './explore-phase.js'
import {hearing} from './explore-hearing.js'
import {decision} from './explore-decision.js'
import {reward} from './explore-reward.js'

// 一维中心与两侧对照。采样域外沿用最近端点。
function edge(root) {
  root.innerHTML = `<div class="ex-plot"><svg viewBox="0 0 600 320" role="img" aria-label="上方为灰度条，下方为中心与两侧的亮度差曲线"></svg></div>
    <div class="ex-copy"><h3>亮度最高的地方，响应也最强吗？</h3>
    <label>采样间距 <output></output><input type="range" min="1" max="16" value="6"></label>
    <label>过渡带宽度 <output></output><input type="range" min="0" max="40" value="8"></label>
    <p aria-live="polite"></p>
    <details><summary>看懂中心与周围的差值</summary>
    <p>亮度从 0.2 上升到 0.8。取中间样点的值，减去左右相距 d 的两点均值。平坦的亮区和暗区都会相消。把过渡带拉宽，看看峰值怎样变化。</p>
    <p>这里用一维三点滤波器类比中心与周围的拮抗。负值代表相对抑制，数值无量纲，不能当作真实放电率。</p></details></div>`
  const [gap,width]=root.querySelectorAll('input')
  const [a,b]=root.querySelectorAll('output')
  function draw(){
    const d=+gap.value,w=+width.value
    a.value=d+' 个采样点'
    b.value=w ? w+' 个采样点' : '瞬时阶跃'
    const light=x=>w ? Math.max(.2,Math.min(.8,.5+.6*x/w)) : x<0?.2:.8
    const points=Array.from({length:101},(_,i)=>i-50)
    const values=points.map(x=>light(x)-(light(x-d)+light(x+d))/2)
    root.datasetSnapshot=()=>({name:`视觉对比 · 间距 ${d} 宽度 ${w}`,x:'位置 (采样点)',y:'亮度差',rows:points.map((x,i)=>[x,values[i]])})
    const peak=Math.max(...values),k=values.indexOf(peak)
    const X=x=>310+x*5
    const line=values.map((v,i)=>X(i-50)+','+(204-v*240)).join(' ')
    root.querySelector('svg').innerHTML=`<g font-size="16" fill="#d0e6f2">
      <text x="58" y="24">相对亮度　0.2</text><text x="560" y="24" text-anchor="end">0.8</text>
      ${points.map(x=>`<rect x="${X(x)-2.5}" y="36" width="5.1" height="51" fill="hsl(0 0% ${light(x)*100}%)"/>`).join('')}
      <path d="M60 204H560 M60 132H560 M60 276H560" stroke="#7398ab" stroke-dasharray="3 5"/>
      <text x="10" y="137">+0.3</text><text x="30" y="209">0</text><text x="10" y="281">−0.3</text>
      <text x="60" y="116" fill="#63e1cf">亮度差</text>
      <polyline points="${line}" stroke="#63e1cf" stroke-width="3" fill="none"/>
      <path d="M${X(k-50)-5*d} 67v-9h${10*d}v9" stroke="#ffd080" stroke-width="3" fill="none"/>
      <path d="M${X(k-50)} 60V${204-peak*240}" stroke="#ffd080" stroke-dasharray="4 3"/>
      <circle cx="${X(k-50)}" cy="${204-peak*240}" r="6" fill="#ffd080"/>
      <text x="60" y="307">−50</text><text x="310" y="307" text-anchor="middle">采样位置 0</text><text x="560" y="307" text-anchor="end">+50</text></g>`
    root.querySelector('p').textContent='金点处差值为 +'+peak.toFixed(3)+'，最右侧亮区为 0。金色括号标出了两侧的采样位置。'
  }
  root.oninput=draw
  draw()
}

const host=document.querySelector('#science-start')
if(host){
  const block=document.createElement('section')
  block.id='phenomena'
  block.setAttribute('aria-label','科学现象探索')
  host.replaceWith(block)
  const topics={hearing:['听觉定位',hearing],decision:['知觉决策',decision],reward:['奖励学习',reward],
    edge:['视觉对比',edge],direction:['方向编码',direction],phase:['节律同步',phase]}
  block.innerHTML=`<div class="ex-head"><h2>科学探索</h2><nav aria-label="切换现象"></nav></div>`
  const nav=block.querySelector('nav')
  for(const [key,[name,build]] of Object.entries(topics)){
    const link=document.createElement('a')
    link.href='#explore-'+key
    link.textContent=name
    nav.append(link)
    const pane=document.createElement('div')
    pane.className='ex-pane'
    pane.id='explore-'+key
    block.append(pane)
    build(pane)
    const send=document.createElement('button')
    send.textContent='送到工作台 ↑'
    send.type='button'
    const message=document.createElement('span')
    message.setAttribute('role','status')
    send.onclick=()=>{
      try {
        message.textContent=''
        document.dispatchEvent(new CustomEvent('bench-data',{detail:pane.datasetSnapshot()}))
      } catch(error){message.textContent=error.message}
    }
    const copy=pane.querySelector('.ex-copy')
    copy.append(send,message)
    const topic=key==='edge'?'vision':key
    const back=document.createElement('a')
    back.href='#'+topic
    back.textContent='读懂'+name+'与相关概念'
    back.style.display='block'
    copy.append(back)
    if(host.dataset.ask){
      const ask=document.createElement('a')
      ask.href=host.dataset.ask+'#idea-'+topic
      ask.textContent='整理我的观察 ↗'
      ask.target='_blank'
      ask.rel='noopener'
      copy.append(ask)
    }
  }
  function sync(){
    const key=location.hash.slice(9)
    const target=location.hash.startsWith('#explore-') && Object.hasOwn(topics,key)
    if(!target && nav.querySelector('[aria-current=true]'))return
    for(const link of nav.children){
      const active=link.hash===(target?location.hash:'#explore-hearing')
      link.setAttribute('aria-current',String(active))
      document.querySelector(link.hash).hidden=!active
    }
    if(target) {
      document.querySelector('#examples').open=true
      block.scrollIntoView({block:'start',behavior:'instant'})
    }
  }
  window.addEventListener('hashchange',sync)
  sync()
}
