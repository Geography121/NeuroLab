import {groups,topics,links,connect} from './concepts.js'
const keywords={
  neuron:'neuron',voltage:'membrane',signal:'spiking',synapse:'synapse',
  circuit:'circuit',callosum:'corpus callosum',pons:'pons',cerebellum:'cerebellum',
  plasticity:'plasticity',memory:'memory',reward:'reward',direction:'population',
  phase:'synchrony',hearing:'auditory',vision:'visual',decision:'decision'
}
const root=document.querySelector('#map')
const get=id=>document.getElementById('cm-'+id)
const title=id=>topics[id][0]
const node=(tag,text,parent)=>{
  const el=document.createElement(tag)
  el.textContent=text
  parent.append(el)
  return el
}
const known=id=>Object.hasOwn(topics,id)
const pinKey=()=>route.length?[route[0],route.at(-1),current].join('~'):current
const validKey=key=>{
  if(typeof key!=='string')return false
  const parts=key.split('~')
  return [1,3].includes(parts.length)&&parts.every(known)
}
const name='neurolab.conceptPins.v1'
let pins=[], current='neuron', route=[], pairing=false
const buttons=new Map()
const readPins=()=>{
  try {
    const list=JSON.parse(localStorage.getItem(name)||'[]')
    if(Array.isArray(list))pins=list.filter(validKey)
  } catch { /* 禁用存储时仍可浏览 */ }
}
function bookmarks(){
  readPins()
  get('saved').replaceChildren()
  for(const id of pins){
    const [a,b,c]=id.split('~')
    node('a',b?title(a)+' ↔ '+title(b)+' · 读到'+title(c):title(a),get('saved')).href='#'+id
  }
  if(!pins.length)get('saved').textContent='把想继续看的概念留在这里'
  get('pin').textContent=pins.includes(pinKey())?'移出书签':route.length?'收藏连读位置':'加入书签'
}
get('pin').onclick=()=>{
  readPins()
  const key=pinKey()
  const next=pins.includes(key)?pins.filter(x=>x!==key):[key,...pins]
  try { localStorage.setItem(name,JSON.stringify(next)); bookmarks() }
  catch { get('saved').textContent='无法保存，请检查浏览器的存储权限。' }
}
window.addEventListener('storage',e=>{if(e.key===name)bookmarks()})
for(const [label,...ids] of groups){
  const row=node('div','',get('groups'))
  node('strong',label,row)
  for(const id of ids){
    const link=node('a',title(id),row)
    link.href='#'+id
    buttons.set(id,link)
    link.onclick=e=>{
      if(pairing){
        e.preventDefault()
        if(id!==current)location.hash=current+'~'+id
      }
    }
  }
}
// 固定概念的相对位置，切换焦点时不打乱空间记忆。窄屏使用分类表。
const points={
  memory:[12,8], reward:[42,8], decision:[70,9], vision:[90,24],
  plasticity:[24,26], direction:[68,29], signal:[49,42], voltage:[85,52],
  synapse:[28,46], neuron:[60,59], callosum:[48,78], circuit:[28,67],
  cerebellum:[9,42], pons:[9,84], hearing:[69,91], phase:[90,78]
}
const svg=get('groups').querySelector('svg')
const lines=links.map(([a,b])=>{
  const line=document.createElementNS(svg.namespaceURI,'line')
  for(const [id,n] of [[a,1],[b,2]]){
    const [x,y]=points[id]
    line.setAttribute('x'+n,x)
    line.setAttribute('y'+n,y)
    buttons.get(id).style.setProperty('--x',x+'%')
    buttons.get(id).style.setProperty('--y',y+'%')
  }
  svg.append(line)
  return line
})
let graph=matchMedia('(min-width:1060px)').matches
get('view').onclick=()=>{graph=!graph;draw()}
const relation=(x,y)=>links.find(([a,b])=>(a===x&&b===y)||(a===y&&b===x))[2]
function draw(){
  const [label,body,observe,url,action]=topics[current]
  const page=get('page'), trail=get('route')
  page.replaceChildren()
  trail.replaceChildren()
  get('pair').setAttribute('aria-pressed',String(pairing||route.length>1))
  get('pair').textContent=pairing?'取消选择':route.length?'退出连读':'找联系'
  root.querySelector('.cm-tools strong').textContent=pairing?'从「'+label+'」到哪个概念？':route.length?'沿途概念已标出':'任选起点'
  const neighbors=links.filter(([a,b])=>a===current||b===current).map(([a,b])=>a===current?b:a)
  for(const [id,el] of buttons){
    el.href=route.includes(id)?'#'+route[0]+'~'+route.at(-1)+'~'+id:'#'+id
    el.setAttribute('aria-current',id===current?'true':'false')
    el.classList.toggle('related',(route.length?route:neighbors).includes(id))
  }
  get('view').textContent=graph?'按类别':'关系图'
  get('view').setAttribute('aria-pressed',String(graph))
  get('groups').classList.toggle('graph',graph)
  links.forEach(([a,b],i)=>{
    const active=route.length?route.some((key,j)=>j>0&&
      ((key===a&&route[j-1]===b)||(key===b&&route[j-1]===a))):[a,b].includes(current)
    lines[i].classList.toggle('lit',active)
  })
  if(route.length){
    node('strong','一种阅读顺序 · 连线表示概念关联，不代表神经通路',trail)
    route.forEach((id,i)=>{
      if(i)node('p',relation(route[i-1],id),trail)
      const link=node('a',title(id),trail)
      link.href='#'+route[0]+'~'+route.at(-1)+'~'+id
      link.setAttribute('aria-current',String(id===current))
    })
  }
  node('h2',label,page)
  node('p',body,page)
  node('p',observe,page).className='cm-observe'
  if(!route.length){
    const aside=node('div','',page)
    for(const id of neighbors){
      const a=node('a',title(id)+'　',aside)
      a.href='#'+id
      node('span',relation(current,id),a)
    }
  }
  get('notes').href='/notes/?q='+encodeURIComponent(label)
  get('notes').textContent='搜笔记 · '+label+' ↗'
  get('papers').href='/papers/?q='+encodeURIComponent(keywords[current])
  get('papers').textContent='搜文献 · '+keywords[current]+' ↗'
  get('tool').href=url
  get('tool').textContent=action+' →'
  if(get('ask'))get('ask').href=get('ask').pathname+'#idea-'+(route.length?[route[0],route.at(-1)]:[current]).join('~')
  bookmarks()
}
get('pair').onclick=()=>{
  if(route.length){location.hash=current;return}
  pairing=!pairing
  draw()
  if(pairing)buttons.get(current).focus({preventScroll:true})
}
function restore(){
  const [a,b,c]=location.hash.slice(1).split('~')
  if(!known(a)){
    if(!location.hash){current='neuron';route=[];pairing=false;draw()}
    return
  }
  pairing=false
  route=known(b)&&a!==b?connect(a,b):[]
  current=route.includes(c)?c:a
  draw()
  const start=matchMedia('(max-width:760px)').matches?get('read'):root
  start.scrollIntoView({block:'start'})
}
draw()
restore()
addEventListener('hashchange',restore)
addEventListener('pageshow',bookmarks)
