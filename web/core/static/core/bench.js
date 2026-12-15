import {samples} from './lif-trace.js'
import {loadTrace} from './trace-source.js'
import {processRows,describe} from './pipeline.js'
import {saveProject,readProject,listProjects} from './project-store.js'

const space=document.querySelector('#analysis-space')
space.innerHTML=`
<aside><strong>研究项目</strong><input id="project" aria-label="项目名称" placeholder="输入项目名称" maxlength="100">
<button id="commit">保存新版本</button>
<details id="history"><summary>本机版本</summary><div id="versions"></div></details>
<a href="/#bench" target="_blank" rel="noopener">新建工作区 ↗</a>
<hr><strong>数据集</strong><div id="datasets"></div>
<button id="paste-open">＋ 导入两列数据</button>
<label class="file">打开工作文件<input type="file" accept=".json" hidden></label>
<div id="archives"><strong>最近运行</strong></div>
</aside>
<div class="surface">
<div class="controls"><label>对照 <select id="against"></select></label>
<label>快速处理 <select id="transform"><option>原始值</option><option>减去首值</option><option>相邻差分</option><option disabled>自定义流程</option></select></label>
<button id="save">导出工作文件</button></div>
<section id="recipe">
<div id="chain"></div>
<button id="reuse-flow" hidden></button>
<div class="controls"><select id="operation" aria-label="新增步骤">
<option value="smooth">后向滑动平均</option><option value="baseline">减去基线均值</option>
<option value="diff">相邻差分</option><option value="slope">相邻斜率</option></select>
<label id="window-size"><input id="count" type="number" min="1" max="50000" value="5"> 点</label>
<button id="append">追加步骤</button><button id="batch">批量测量</button></div>
<small>平滑仅保留完整窗口，基线取前 N 点。斜率为 ΔY / ΔX。快速处理会替换整条流程。</small>
</section>
<div id="importer" hidden>
<label>名称<input id="series-name" value="自定义数据"></label>
<label>横轴与单位<input id="axis-x" value="时间 (ms)"></label>
<label>纵轴与单位<input id="axis-y" value="膜电位 (mV)"></label>
<textarea id="pairs" aria-label="两列数值" placeholder="从表格粘贴两列纯数值，逗号或空白分隔，横轴递增。最多 50000 行。"></textarea>
<button id="add-series">加入工作台</button></div>
<div role="status" id="feedback"></div>
<div id="legend"></div>
<svg id="graph" viewBox="0 0 760 260" role="img" aria-label="数值曲线及选中区间"></svg>
<div class="controls limits"><label>起点 <input type="number" step="any" id="lo"></label>
<label>终点 <input type="number" step="any" id="hi"></label>
<button id="zoom">放大选区</button><button id="full">全范围</button><button id="csv">导出选区 CSV</button></div>
<div id="measure"></div>
<small>拖动图中区间或输入边界。先处理整条曲线，再按闭区间统计样本，等权平均。差分归到后一点。</small>
<textarea id="memo" aria-label="研究记录" placeholder="写下你的问题、观察或下一步…"></textarea>
<small>切换数据集时，本页会暂存各自的流程和选区。保存新版本会保存全部原始数据、记录和当前视图的流程与选区。清理站点数据前请导出 JSON 备份。</small>
<section id="results" hidden></section>
</div>`
const q=id=>space.querySelector('#'+id)
const note=text=>{
  q('feedback').textContent=text
  q('feedback').classList.toggle('success',text.startsWith('已'))
}
const fmt=n=>Number(n.toPrecision(6)).toString()
const sets=[]
let active=-1, bounds, selected, zoom
const views=new Map()
let previousFlow=[]
let steps=[], parent=null
const presets=[[],[{op:'baseline',n:1}],[{op:'diff'}]]
function recipe(next){
  const preview=next.map(step=>describe([step]))
  steps=next
  const match=presets.findIndex(p=>JSON.stringify(p)===JSON.stringify(steps))
  q('transform').selectedIndex=match<0?3:match
  q('chain').textContent=steps.length?'已应用处理':'原始值 · 未应用处理'
  q('reuse-flow').hidden=!!steps.length||!previousFlow.length
  q('reuse-flow').textContent='套用上次流程 · '+describe(previousFlow)
  preview.forEach((name,i)=>{
    const group=document.createElement('span')
    q('chain').append(group)
    if(i)action(group,'←',()=>{
      const reordered=steps.slice()
      ;[reordered[i-1],reordered[i]]=[reordered[i],reordered[i-1]]
      applyFlow(reordered)
    }).title='前移一步'
    const label=document.createElement('b')
    label.textContent=name
    group.append(label)
    if(steps[i].n)action(group,'修改',()=>{
      const field=document.createElement('input')
      field.type='number'
      field.min=1
      field.value=steps[i].n
      field.setAttribute('aria-label','处理窗口点数')
      group.replaceChildren(field)
      const confirm=()=>applyFlow(steps.map((s,j)=>j===i?{...s,n:field.valueAsNumber}:s))
      action(group,'应用',confirm)
      action(group,'取消',()=>recipe(steps))
      field.onkeydown=e=>{if(e.key==='Enter')confirm()}
      field.select()
    })
    action(group,'×',()=>{recipe(steps.filter((_,j)=>i!==j));render(true)}).title='移除此步骤'
  })
}
q('reuse-flow').onclick=()=>applyFlow(previousFlow)
q('operation').onchange=()=>{q('window-size').hidden=['diff','slope'].includes(q('operation').value)}
q('append').onclick=()=>{
  const op=q('operation').value
  const next=steps.concat(q('window-size').hidden?{op}:{op,n:q('count').valueAsNumber})
  applyFlow(next)
}
function applyFlow(next){
  try{
    processRows(sets[active].rows,next)
    if(+q('against').value>=0)processRows(sets[+q('against').value].rows,next)
    recipe(next)
    render(true)
  }catch(e){note(e.message)}
}
const short=s=>s.replace(/(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)\d{8}Z-([a-f0-9]{8})$/, '$2/$3 $4:$5 UTC · $6')
function validate(d){
  if(!d || ![d.name,d.x,d.y].every(s=>typeof s==='string'&&s.trim()&&s.length<=500)
    || !Array.isArray(d.rows)||d.rows.length<2||d.rows.length>50000||
    d.rows.some((r,i)=>!Array.isArray(r)||r.length!==2||!r.every(v=>Number.isFinite(v)&&Math.abs(v)<=1e100)
      ||(i && r[0]<=d.rows[i-1][0]))) throw Error('请检查名称、轴单位和两列有限数值。横轴须严格递增，支持 2 至 50000 行。')
}
function action(container,label,fn){
  const b=document.createElement('button')
  b.textContent=label
  b.onclick=fn
  container.append(b)
  return b
}
function choose(index,other=-1,flow=[]){
  if(index===active)return
  if(active>=0){
    if(steps.length)previousFlow=steps
    views.set(active,{steps,other:+q('against').value,zoom,lo:q('lo').value,hi:q('hi').value})
  }
  const view=views.get(index)
  recipe(view?.steps??flow)
  active=index
  const d=sets[index]
  q('datasets').replaceChildren()
  const menu=q('against')
  menu.replaceChildren(new Option('无','-1'))
  sets.forEach((item,i)=>{
    const button=action(q('datasets'),short(item.name),()=>choose(i))
    button.title=item.name
    button.setAttribute('aria-pressed',i===index)
    if(i!==index && item.x===d.x && item.y===d.y) menu.add(new Option(short(item.name),i))
  })
  menu.value=String(view?.other??other)
  if(menu.selectedIndex<0) menu.selectedIndex=0
  render(true)
  if(view){
    zoom=view.zoom
    q('lo').value=view.lo
    q('hi').value=view.hi
    render()
  }
  if(!q('feedback').textContent&&menu.length===1&&sets.length>1)note('仅同名、同单位的坐标轴可叠加。')
}
function add(data){
  validate(data)
  const old=active===0?-1:active
  sets.push(data)
  choose(sets.length-1,old)
}
function render(reset=false){
  q('results').hidden=true
  if(reset)note('')
  const lines=[sets[active],sets[+q('against').value]].filter(Boolean)
  let series
  try{series=lines.map(({rows})=>processRows(rows,steps))}
  catch(e){
    note(e.message+' 请移除步骤或切回原始值。')
    for(const id of ['graph','measure','legend'])q(id).replaceChildren()
    for(const id of ['csv','save','commit','batch','zoom'])q(id).disabled=true
    return
  }
  if(reset)zoom=null
  const [min,max]=zoom||[Math.min(...series.map(s=>s[0][0])),Math.max(...series.map(s=>s.at(-1)[0]))]
  bounds=[min,max]
  if(reset){q('lo').value=min;q('hi').value=max}
  const lo=q('lo').valueAsNumber,hi=q('hi').valueAsNumber
  const valid=lo>=min&&hi<=max&&lo<=hi
  const X=x=>70+660*(max===min ? .5 : (x-min)/(max-min))
  let bottom=Infinity,top=-Infinity
  const visible=zoom?series.map(rows=>rows.filter(([x])=>x>=min&&x<=max)):series
  for(const rows of visible) for(const [,v] of rows){bottom=Math.min(bottom,v);top=Math.max(top,v)}
  const Y=v=>top===bottom?122:218-192*(v-bottom)/(top-bottom)
  const colors=['#5be2cb','#ffc477']
  let svg=valid?`<rect x="${X(lo)}" y="16" width="${X(hi)-X(lo)}" height="210" fill="#21475a"/>`:''
  for(let i=0;i<=4;i++){
    const v=top===bottom?top:bottom+(top-bottom)*i/4
    if(top!==bottom||!i)svg+=`<path d="M70 ${Y(v)}H730" stroke="#416173"/><text x="64" y="${Y(v)+5}" text-anchor="end">${Number(v.toPrecision(4))}</text>`
    if(max!==min||!i)svg+=`<text x="${max===min?400:70+i*165}" y="248" text-anchor="middle">${fmt(min+(max-min)*i/4)}</text>`
  }
  q('legend').textContent=lines.map((d,i)=>(i?'B  ':'A  ')+short(d.name)).join('    /    ')+'　·　'+axis(lines[0])+' × '+lines[0].x
  selected=[]
  q('measure').textContent=valid?'':'请在图示范围内输入有效起点和终点。'
  visible.forEach((rows,i)=>{
    svg+=`<polyline fill="none" stroke="${colors[i]}" stroke-width="2" points="${rows.map(([x,v])=>X(x)+','+Y(v)).join(' ')}"/>`
    if(rows.length<50)for(const [x,v] of rows)svg+=`<circle cx="${X(x)}" cy="${Y(v)}" r="3" fill="${colors[i]}"/>`
    if(!valid)return
    const part=rows.filter(([x])=>x>=lo&&x<=hi)
    const label=i?'B':'A'
    let sum=0,low=Infinity,high=-Infinity
    for(const [x,v] of part){sum+=v;low=Math.min(low,v);high=Math.max(high,v);selected.push([label,x,v])}
    const row=document.createElement('div')
    row.textContent=label+'　'+part.length+' 点'+(part.length?'　均值 '+fmt(sum/part.length)+'　最小 '+fmt(low)+'　最大 '+fmt(high)+'　峰峰值 '+fmt(high-low):'')
    q('measure').append(row)
  })
  q('graph').innerHTML=svg
  q('csv').disabled=!selected.length
  q('zoom').disabled=!selected.length||lo>=hi
  q('save').disabled=!valid
  q('commit').disabled=q('batch').disabled=!valid
}

q('paste-open').onclick=()=>{q('importer').hidden=!q('importer').hidden}
q('add-series').onclick=()=>{
  try{
    const rows=q('pairs').value.trim().split(/\r?\n/).map(line=>line.trim().split(/\s*,\s*|\s+/).map(s=>s?Number(s):NaN))
    add({name:q('series-name').value.trim(),x:q('axis-x').value.trim(),y:q('axis-y').value.trim(),rows})
    q('importer').hidden=true
  }catch(e){note(e.message)}
}
for(const id of ['lo','hi'])q(id).oninput=()=>render()
q('against').onchange=()=>render(true)
q('transform').onchange=()=>{recipe(presets[q('transform').selectedIndex]);render(true)}
q('full').onclick=()=>render(true)
q('zoom').onclick=()=>{zoom=[q('lo').valueAsNumber,q('hi').valueAsNumber];render()}
const graph=q('graph')
function coordinate(e){
  const rect=graph.getBoundingClientRect()
  const ratio=Math.min(1,Math.max(0,((e.clientX-rect.left)*760/rect.width-70)/660))
  return ratio===1?bounds[1]:bounds[0]+ratio*(bounds[1]-bounds[0])
}
let start
graph.onpointerdown=e=>{start=coordinate(e);graph.setPointerCapture(e.pointerId)}
graph.onpointermove=e=>{
  if(!graph.hasPointerCapture(e.pointerId))return
  const end=coordinate(e)
  q('lo').value=Math.min(start,end)
  q('hi').value=Math.max(start,end)
  render()
}
function download(data,ext){
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([data],{type:ext==='csv'?'text/csv':'application/json'}))
  a.download='NeuroLab-'+Date.now()+'.'+ext
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
q('csv').onclick=()=>download('series,x,y\n'+selected.map(r=>r.join(',')).join('\n'),'csv')
function axis(d){
  return steps.reduce((label,{op})=>op==='slope'?'Δ('+label+') / Δ('+d.x+')':op==='diff'?'Δ('+label+')':label,d.y)
}
// 对相同轴的数据使用相同的物理区间，不插值，不把空窗计为零。
function measureAll(items,a,flow,lo,hi,other){
  return items.map((d,i)=>{
    if(d.example&&i!==a&&i!==other)return {i,error:'内置示例未选用'}
    if(d.x!==items[a].x||d.y!==items[a].y)return {i,error:'轴或单位不一致'}
    try{
      let n=0,mean=0,min=Infinity,max=-Infinity
      for(const [x,y] of processRows(d.rows,flow)){
        if(x<lo||x>hi)continue
        mean+=(y-mean)/++n
        min=Math.min(min,y);max=Math.max(max,y)
      }
      return n?{i,n,mean,min,max}:{i,error:'区间无数据'}
    }catch(e){return {i,error:e.message}}
  })
}
function snapshot(){
  const lo=q('lo').valueAsNumber,hi=q('hi').valueAsNumber
  return {version:2,engine:'series-1',name:q('project').value.trim(),parent,time:Date.now(),
    sets,active,other:+q('against').value,steps,lo,hi,zoom,memo:q('memo').value,
    results:measureAll(sets,active,steps,lo,hi,+q('against').value)}
}
function table(data){
  const el=q('results')
  el.hidden=false
  el.textContent=describe(data.steps)+' · ['+data.lo+', '+data.hi+'] '+sets[active].x+' · '+axis(sets[active])
  const grid=document.createElement('table')
  const csv=[['dataset','n','mean','min','max','status']]
  function row(values){
    const tr=grid.insertRow()
    for(const value of values)tr.insertCell().textContent=value
  }
  row(['数据集','点数','均值','最小','最大'])
  for(const r of data.results){
    const name=short(data.sets[r.i].name)
    row([name,...(r.error?[r.error]:[r.n,fmt(r.mean),fmt(r.min),fmt(r.max)])])
    csv.push([r.i+1,r.n,r.mean,r.min,r.max,r.error||'ok'])
  }
  el.append(grid)
  action(el,'导出汇总 CSV（按数据集序号）',()=>download(csv.map(r=>r.join(',')).join('\n'),'csv'))
}
q('batch').onclick=()=>{table(snapshot());q('results').scrollIntoView({block:'nearest'})}
q('save').onclick=()=>download(JSON.stringify(snapshot()),'json')
async function historyList(){
  const records=await listProjects()
  const list=q('versions')
  list.textContent=records.length?'':'还没有保存的版本'
  for(const r of records){
    const link=document.createElement('a')
    link.textContent=r.name+' · #'+r.id+'\n'+new Date(r.time).toLocaleString('zh-CN')
    link.href='/?project='+r.id+'#bench'
    link.target='_blank'
    link.rel='noopener'
    list.append(link)
    action(list,'仅套用处理流程',async()=>{
      try{
        const saved=await readProject(r.id)
        applyFlow(saved.steps)
        if(!q('feedback').textContent)note('已套用版本 #'+r.id+' 的处理步骤，当前数据和笔记保留。')
      }catch(e){note(e.message)}
    })
  }
}
q('history').ontoggle=()=>{if(q('history').open)historyList().catch(e=>note(e.message))}
q('commit').onclick=async()=>{
  const state=snapshot()
  if(!state.name){note('请先输入项目名称。');q('project').focus();return}
  try{
    parent=await saveProject(state.name,state)
    note('已保存 '+state.name+' · #'+parent+'。打开本机版本可在新标签复算。')
    await historyList()
    q('history').open=true
  }catch(e){note(e.message)}
}
function restore(data,merge){
  const {version,sets:items,active:a,other,mode,lo,hi,memo}=data
  if(![1,2].includes(version)||!Array.isArray(items)||![a,other].every(Number.isInteger)||!items[a]||
    (other!==-1&&(!items[other]||a===other||items[other].x!==items[a].x||items[other].y!==items[a].y))||
    typeof memo!=='string'||!Number.isFinite(lo)||!Number.isFinite(hi)||hi<lo)throw Error()
  items.forEach(validate)
  const flow=version===1?presets[mode]:data.steps
  if(!Array.isArray(flow))throw Error()
  const inputs=[items[a],items[other]].filter(Boolean).map(d=>processRows(d.rows,flow))
  const low=Math.min(...inputs.map(s=>s[0][0])),high=Math.max(...inputs.map(s=>s.at(-1)[0]))
  const z=version===2?data.zoom:null
  if(lo<low||hi>high||z!=null&&(!Array.isArray(z)||z.length!==2||!z.every(Number.isFinite)||z[0]<low||z[1]>high||z[0]>lo||z[1]<hi||
    !inputs.some(s=>s.some(([x])=>x>=z[0]&&x<=z[1]))))throw Error()
  const results=measureAll(items,a,flow,lo,hi,other)
  if(version===2&&(typeof data.name!=='string'||data.engine!=='series-1'||
    JSON.stringify(results)!==JSON.stringify(data.results)))throw Error('复算结果与保存值不一致，未加载。')
  const offset=sets.length
  for(const item of items)sets.push(item)
  choose(offset+a,other<0?-1:offset+other,flow)
  zoom=z
  q('lo').value=lo;q('hi').value=hi
  if(memo)q('memo').value+=(q('memo').value?'\n':'')+memo
  if(!merge||!q('project').value)q('project').value=data.name||''
  render()
  table(snapshot())
  note((merge?'已合并工作文件。':'已打开本机版本 #'+parent+'。')+(version===2?'原数据复算一致。':'已转换旧版流程。'))
}
space.querySelector('[type=file]').onchange=async e=>{
  const file=e.target.files[0]
  if(!file)return
  e.target.value=''
  try{restore(JSON.parse(await file.text()),true)}
  catch(e){note(e.message.startsWith('复算')?e.message:'无法打开，请选择完整的工作文件。')}
}
document.addEventListener('bench-data',event=>{
  location.hash='bench'
  try{add(event.detail)}catch(e){note(e.message)}
})
async function openRun(key){
  try{add(await loadTrace(key))}catch(e){note(e.message)}
}
const runs=document.querySelectorAll('#bench [data-source]')
runs.forEach(el=>action(q('archives'),short(el.textContent),()=>openRun(el.dataset.source)).title=el.textContent)
q('archives').hidden=!runs.length
async function openWorkspace(){
  const params=new URLSearchParams(location.search)
  const id=Number(params.get('project'))
  let warning=''
  if(id){
    try{
      parent=id
      restore(await readProject(id),false)
      return
    }catch(e){parent=null;warning=e.message||'版本无法读取，请打开工作文件。'}
  }
  add({example:true,name:'示例 · LIF 充电段 400 pA',x:'时间 (ms)',y:'膜电位 (mV)',rows:samples.map((v,i)=>[i/4,v])})
  if(warning)note(warning)
  if(params.has('trace'))openRun(params.get('trace'))
}
openWorkspace()

