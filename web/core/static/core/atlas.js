// 仅支持随站点分发的 NIfTI-1 单通道模板，不接受外部上传。
const fileURL = new URL('mni09a.nii.gz', document.currentScript.src)
const byId = id => document.getElementById(id)
const dims = [197,233,189], origin = [98,134,72], stride = [1,197,197*233]
const initial = [18,-18,12]
const point = initial.slice()
const planes = [
  ['axial',0,1,2,1,'左右前后'],
  ['coronal',0,2,1,1,'左右上下'],
  ['sagittal',1,2,0,-1,'前后上下']
]
async function volume() {
  const response = await fetch(fileURL)
  if (!response.ok) throw Error('模板不可用')
  let buffer = await response.arrayBuffer()
  if (new Uint8Array(buffer)[0]===31) {
    const stream = new Blob([buffer]).stream().pipeThrough(new DecompressionStream('gzip'))
    buffer = await new Response(stream).arrayBuffer()
  }
  const header = new DataView(buffer)
  // 仅在尺寸、强度编码与 RAS 仿射矩阵全部吻合时渲染。
  const affine = [1,0,0,-98,0,1,0,-134,0,0,1,-72]
  if (buffer.byteLength!==352+stride[2]*dims[2] ||
      header.getInt32(0,true)!==348 || header.getInt16(70,true)!==2 ||
      header.getFloat32(108,true)!==352 || header.getInt16(254,true)!==2 ||
      !dims.every((n,i)=>header.getInt16(42+2*i,true)===n) ||
      !affine.every((v,i)=>header.getFloat32(280+4*i,true)===v)) throw Error('模板格式不匹配')
  return new Uint8Array(buffer,352)
}

// 固定一个轴，另外两轴分别为屏幕水平方向和竖直方向。
function slice(data,[,u,v,w,sign],position) {
  const width=dims[u], height=dims[v]
  const layer=document.createElement('canvas')
  layer.width=width
  layer.height=height
  const ctx=layer.getContext('2d'), image=ctx.createImageData(width,height)
  let pixel=0
  const offset=(position+origin[w])*stride[w]
  for(let y=height-1;y>=0;y--) {
    let index=offset+y*stride[v]+(sign<0?(width-1)*stride[u]:0)
    for(let x=0;x<width;x++,index+=sign*stride[u]) {
      const value=data[index]
      image.data[pixel++]=value
      image.data[pixel++]=value
      image.data[pixel++]=value
      image.data[pixel++]=value?255:0
    }
  }
  ctx.putImageData(image,0,0)
  return layer
}

// 正中面教学标记。坐标只适用于本页的对称模板，不用于体素分类。
const places = {
  callosum: {
    name:'胼胝体', position:[0,-8,24], elbow:[105,32], end:[51,32],
    title:['左右脑之间，','谁在传递消息？'],
    intro:'找到大脑中央那道浅色的弧。它是连接左右半球的一大束神经纤维，我们叫它胼胝体。',
    detail:'胼胝体由连接左右大脑半球的白质纤维组成，参与两侧之间的信息传递。',
    tip:'在矢状位沿橙圈看浅色弧带，再在冠状位找横跨中线的亮带。向右换一张切面，弧线还一样吗？',
    limit:'亮度反映模板中的信号强度，无法说明此刻是否有消息通过，也看不见单根纤维的走向。',
    source:'Neuroanatomy, Corpus Callosum', book:'NBK448209'
  },
  pons: {
    name:'脑桥', position:[0,-26,-32], elbow:[121,150], end:[51,150],
    title:['大脑的消息，','怎样到达小脑？'],
    intro:'脑干前方有一处圆隆的突起。这里的脑桥核接收大脑皮层的信号，再把信息传给对侧小脑。',
    detail:'脑桥是脑干的一部分。其中的脑桥核接收大脑皮层的输入，并把信息转送到对侧的小脑皮层。',
    tip:'在矢状位找橙圈前方的圆弧轮廓，再看轴位中橙圈后方的暗隙。向右换一张切面，比较暗隙的宽度。',
    limit:'橙圈只定位到脑桥附近，不能据此划出脑桥核，也不能从静态影像读出信息传递的方向。',
    source:'Circuits within the Cerebellum', book:'NBK10865'
  },
  cerebellum: {
    name:'小脑', position:[0,-64,-31], elbow:[246,94], end:[270,94],
    title:['小脑里，','为什么有棵树？'],
    intro:'小脑参与协调动作和平衡。切开看，它内部的白质层层分枝，形似一棵树，又叫「生命树」。',
    detail:'小脑位于脑干后方。小脑白质向外分枝，在正中切面呈树状，常称为「生命树」。小脑参与动作协调和平衡。',
    tip:'在矢状位找橙圈附近的浅色细枝，再看冠状位的两侧轮廓。向右换一张切面，哪些分枝还看得见？',
    limit:'树状纹理由许多组织结构共同形成。这里看不到单个神经元的树突，也无法据此判断动作协调能力。',
    source:'Neuroanatomy, Cerebellar Dysfunction', book:'NBK545251'
  }
}
const hasPlace = key => Object.hasOwn(places,key)
const placeKey = () => location.hash.slice(1).split('?')[0]
// 恢复时整组校验，避免把残缺的坐标与默认位置拼接。
function savedPoint(){
  const query=new URLSearchParams(location.hash.split('?')[1])
  const values=['x','y','z'].map(axis=>query.get(axis))
  if(!values.every((value,i)=>/^-?\d+$/.test(value) &&
    Number(value)>=-origin[i] && Number(value)<dims[i]-origin[i])) return null
  return values.map(Number)
}
function viewer(data) {
  let selected = null
  const sliders=['x','y','z'].map(byId)
  const ask=byId('ask-atlas')
  const renderers=planes.map(plane=>{
    const [name,u,v,w,sign,labels]=plane
    const canvas=byId(name), ctx=canvas.getContext('2d')
    const size=264, scale=3
    canvas.width=canvas.height=size*scale
    ctx.scale(scale,scale)
    const left=(size-dims[u])/2, top=(size-dims[v])/2
    const flip=i=>sign<0?dims[u]-1-i:i
    function locate(e) {
      const box=canvas.getBoundingClientRect()
      const col=Math.floor((e.clientX-box.left)*size/box.width-left)
      const row=Math.floor((e.clientY-box.top)*size/box.height-top)
      if(col<0 || row<0 || col>=dims[u] || row>=dims[v]) return
      point[u]=flip(col)-origin[u]
      point[v]=dims[v]-1-row-origin[v]
      render()
    }
    canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);locate(e)}
    canvas.onpointermove=e=>{if(canvas.hasPointerCapture(e.pointerId)) locate(e)}
    let last, layer
    return ()=>{
      if (last!==point[w]) {
        last=point[w]
        layer=slice(data,plane,last)
      }
      ctx.clearRect(0,0,size,size)
      ctx.drawImage(layer,left,top)
      if(byId('cross').checked) {
        const x=left+flip(point[u]+origin[u])+.5
        const y=top+dims[v]-.5-point[v]-origin[v]
        ctx.beginPath()
        ctx.moveTo(left,y);ctx.lineTo(x-3,y);ctx.moveTo(x+3,y);ctx.lineTo(size-left,y)
        ctx.moveTo(x,top);ctx.lineTo(x,y-3);ctx.moveTo(x,y+3);ctx.lineTo(x,size-top)
        ctx.strokeStyle='#53e6cb';ctx.lineWidth=.75;ctx.stroke()
      }
      if(selected && selected.position[w]===point[w]){
        const px=left+flip(selected.position[u]+origin[u])+.5
        const py=top+dims[v]-.5-selected.position[v]-origin[v]
        ctx.beginPath()
        ctx.arc(px,py,6,0,2*Math.PI)
        ctx.strokeStyle='#5a2011';ctx.lineWidth=2.6;ctx.stroke()
        ctx.strokeStyle='#ffb16b';ctx.lineWidth=1.6;ctx.stroke()
      }
      ctx.fillStyle='#bccee2';ctx.font='11px sans-serif';ctx.textAlign='center'
      ;[[9,136],[255,136],[132,12],[132,261]].forEach(([x,y],i)=>ctx.fillText(labels[i],x,y))
    }
  })
  function render(){
    sliders.forEach((el,i)=>{
      el.value=point[i]
      document.querySelector('output[for="'+el.id+'"]').textContent=point[i]+' mm'
      el.setAttribute('aria-valuetext',point[i]+' 毫米')
    })
    byId('xyz').textContent='MNI　'+point.map((n,i)=>'XYZ'[i]+' '+n).join('　')+'　mm'
    renderers.forEach(draw=>draw())
    const [x,y,z]=point
    if(ask){
      ask.search=new URLSearchParams({kind:'atlas',place:selected?placeKey():'free',
        x,y,z,cross:Number(byId('cross').checked)})
      ask.hidden=false
    }
    document.dispatchEvent(new CustomEvent('atlas-position',{detail:{x,y,z}}))
  }
  sliders.forEach((el,i)=>{
    el.min=-origin[i];el.max=dims[i]-1-origin[i];el.disabled=false
    el.oninput=()=>{point[i]=Number(el.value);render()}
  })
  byId('controls').disabled=false
  byId('cross').onchange=render
  byId('middle').onclick=()=>{point[0]=0;render()}
  byId('origin').onclick=()=>{point.fill(0);render()}
  function recenter(){
    Object.assign(point,selected ? selected.position : initial)
    byId('cross').checked=true
    render()
  }
  function choose(){
    const key=placeKey()
    const saved=hasPlace(key)||key==='free'?savedPoint():null
    selected=hasPlace(key)?places[key]:null
    document.querySelectorAll('.landmarks a').forEach(a=>{
      const active=a.hash===(selected?'#'+key:'#free')
      if(active) a.setAttribute('aria-current','location')
      else a.removeAttribute('aria-current')
    })
    byId('fieldnote').hidden=!selected
    if(selected){
      byId('landmark').textContent=selected.name+'　·　切面观察'
      byId('meaning').textContent=selected.detail
      byId('observe').textContent=selected.tip
      byId('limitation').textContent=selected.limit
      byId('anatomySource').textContent=selected.source
      byId('anatomySource').href='https://www.ncbi.nlm.nih.gov/books/'+selected.book+'/'
      const term = {callosum:'corpus callosum',pons:'pons',cerebellum:'cerebellum'}[key]
      byId('atlas-map').hash=key
      byId('atlas-map').textContent='在知识地图里看'+selected.name+'的联系 →'
      byId('atlasNotes').search = new URLSearchParams({q:selected.name})
      byId('atlasPapers').search = new URLSearchParams({q:term})
      byId('atlasNotes').textContent = '查笔记 · '+selected.name
      byId('atlasPapers').textContent = '查文献 · '+term
      byId('cross').checked=true
    }
    if(saved || selected) Object.assign(point,saved || selected.position)
    if(saved) byId('cross').checked=new URLSearchParams(location.hash.split('?')[1]).get('cross')!=='0'
    render()
  }
  byId('compareSlice').onclick=()=>{
    if(!selected) return
    Object.assign(point,selected.position)
    point[0]+=10
    byId('cross').checked=true
    render()
  }
  byId('restore').onclick=recenter
  byId('returnPoint').onclick=recenter
  window.addEventListener('hashchange',choose)
  choose()
}

// 解剖手记采用套色网点印刷效果，原始灰度仍在三视图中。注线与图像共用同一像素中心。
function illustration(data,canvas) {
  const ctx=canvas.getContext('2d')
  const scale=canvas.width/233
  ctx.scale(scale,scale)
  const value=(x,y)=>data[origin[0]+(232-x)*stride[1]+(188-y)*stride[2]]
  ctx.fillStyle='#132f50'
  for(let y=0;y<189;y++){
    for(let x=0;x<233;x++){
      const intensity=value(x,y)
      if(!intensity) continue
      const edge=Math.abs(value(x+1,y)-value(x-1,y))+Math.abs(value(x,y+1)-value(x,y-1))
      const r=Math.max(.13,Math.min(.74,.68-(intensity-70)*.003+edge*.0018))
      ctx.beginPath()
      ctx.arc(x+.5,y+.5,r,0,2*Math.PI)
      ctx.fill()
    }
  }
  // 低像素密度时按原始体素明暗着色，防止网点混叠成格纹。
  const plate=document.createElement('canvas')
  plate.width=canvas.width;plate.height=canvas.height
  plate.getContext('2d').drawImage(canvas,0,0)
  const flat=ctx.createImageData(233,189)
  for(let y=0;y<189;y++) for(let x=0;x<233;x++){
    const gray=value(x,y)
    if(gray) flat.data.set([19,47,80,Math.max(25,350-gray*1.42)],4*(y*233+x))
  }
  new ResizeObserver(()=>{
    const small=canvas.clientWidth*devicePixelRatio<440
    canvas.width=small?233:932
    canvas.height=small?189:756
    ctx.imageSmoothingQuality='high'
    if(small) ctx.putImageData(flat,0,0)
    else ctx.drawImage(plate,0,0)
  }).observe(canvas)
  const keys=Object.keys(places)
  const base=byId('enter').href.split('#')[0]
  function highlight(key){
    const place=places[key]
    byId('number').textContent='0'+(keys.indexOf(key)+1)
    byId('wonder').replaceChildren(place.title[0],document.createElement('br'),place.title[1])
    byId('intro').textContent=place.intro
    byId('enter').href=base+'#'+key
    byId('enter').textContent='在切面定位'+place.name+'　→'
    document.querySelectorAll('[data-place]').forEach(el=>{
      el.setAttribute('aria-pressed',el.dataset.place===key)
    })
    document.querySelectorAll('#leaders g').forEach(g=>g.classList.toggle('selected',g.id==='label-'+key))
  }
  const svgNS='http://www.w3.org/2000/svg'
  for(const key of keys){
    const {position,elbow,end}=places[key]
    const px=(320-233)/2+232-origin[1]-position[1]+.5
    const py=188-origin[2]-position[2]+.5
    const g=document.createElementNS(svgNS,'g')
    g.id='label-'+key
    g.innerHTML='<path d="M'+px+' '+py+' L'+elbow+' '+end+'"/><circle cx="'+px+'" cy="'+py+'" r="3.2"/>'
    byId('leaders').append(g)
    const button=document.querySelector('[data-place="'+key+'"]')
    button.style.top=100*end[1]/189+'%'
    button.onclick=()=>highlight(key)
    g.onclick=button.onclick
  }
  function syncIllustration(){
    highlight(hasPlace(placeKey())?placeKey():'callosum')
  }
  syncIllustration()
  window.addEventListener('hashchange',syncIllustration)
  byId('enter').onclick=()=>{
    byId('notebook').open=false
    if(byId('enter').hash===location.hash) byId('returnPoint').click()
    document.querySelector('.landmarks').scrollIntoView({block:'start'})
  }
}
volume().then(data=>{
  const preview=byId('preview')
  viewer(data)
  if(preview) illustration(data,preview)
}).catch(error=>{
  console.error(error)
  if(byId('xyz')) byId('xyz').textContent='模板读取失败，请使用新版 Edge 或 Chrome 刷新页面。'
  else document.querySelector('.plate').textContent='本地模板暂时无法读取。'
})
