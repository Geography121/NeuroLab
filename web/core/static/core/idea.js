import {topics} from './concepts.js'
// 只解析本地概念标识。自由书写的内容不进 URL，也不自动提交。
const panel=document.getElementById('idea')
const input=document.querySelector('.question-compose textarea[name=title]')
if(input && location.hash.startsWith('#idea-')){
  const ids=location.hash.slice(6).split('~')
  if(ids.length<=2 && ids.every(id=>Object.hasOwn(topics,id))){
    const [label,,clue]=topics[ids[0]]
    panel.hidden=false
    const back=document.createElement('a')
    back.href='/#'+ids.join('~')
    back.textContent='回到地图 · '+ids.map(id=>topics[id][0]).join(' 与 ')
    const hint=document.createElement('p')
    hint.textContent=ids.length===2?'先写下两个概念之间可能的联系，再写什么观察可以支持或反驳它。':clue
    const use=document.createElement('button')
    use.type='button'
    use.textContent='用这组概念起草'
    use.onclick=()=>{
      if(!input.value)input.value=ids.length===2
        ?label+'和'+topics[ids[1]][0]+'之间，我想验证的联系是……'
        :'关于'+label+'，我观察到……。如果只改变……，我预计……。'
      input.focus()
      const start=input.value.indexOf('……')
      if(start>=0)input.setSelectionRange(start,start+2)
    }
    const sync=()=>{use.hidden=Boolean(input.value)}
    input.addEventListener('input',sync)
    use.addEventListener('click',sync)
    sync()
    const note=document.createElement('small')
    note.textContent='　仅保存你提交的文字。实验参数请从实验页提问或自行写入。'
    panel.append(back,hint,use,note)
  }
}
