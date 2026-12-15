import assert from 'node:assert/strict'
import {hearing} from '../../web/core/static/core/explore-hearing.js'
// 仅模拟工作台使用的 DOM 接口，不写入本机版本库。
const nodes={}
class El{
  children=[]
  classList={toggle(){}}
  value=''
  get valueAsNumber(){return +this.value}
  set textContent(t){this.t=t;this.children=[]}
  get textContent(){return (this.t||'')+this.children.map(x=>x.textContent).join('')}
  append(x){this.children.push(x)}
  setAttribute(){}
  replaceChildren(...args){this.children=args}
  querySelector(key){return nodes[key]??=new El()}
  querySelectorAll(key){return []}
  addEventListener(k,fn){this[k]=fn}
  get length(){return this.children.length}
}
globalThis.document=new El()
document.createElement=()=>new El()
globalThis.Option=class{}
globalThis.location={search:''}
await import('../../web/core/static/core/bench.js')
const q=id=>document.querySelector('#'+id)
q('operation').value='smooth'
q('count').value=5
q('append').onclick()
assert.equal(q('transform').selectedIndex,3)
q('lo').value=2
q('memo').value='keep'
const pane=new El()
pane.querySelectorAll=k=>k==='input'?[{valueAsNumber:350},{valueAsNumber:0}]:[{},{},{}]
hearing(pane)
document['bench-data']({detail:pane.datasetSnapshot()})
assert.equal(q('transform').selectedIndex,0)
assert.equal(q('reuse-flow').hidden,false)
console.log(q('measure').textContent)
assert.match(q('measure').textContent,/最大 1\s/)
assert.equal(location.hash,'bench')
q('datasets').children[0].onclick()
assert.equal(q('lo').value,2)
assert.equal(q('transform').selectedIndex,3)
q('datasets').children[1].onclick()
assert.equal(q('transform').selectedIndex,0)
q('reuse-flow').onclick()
assert.equal(q('transform').selectedIndex,3)
assert.equal(q('memo').value,'keep')
console.log(q('measure').textContent)
assert.match(q('measure').textContent,/最大 0\.808837\s/)
