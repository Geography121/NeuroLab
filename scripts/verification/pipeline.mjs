import assert from 'node:assert/strict'
import {describe, processRows} from '../../web/core/static/core/pipeline.js'

// 不等间隔采样的 y = x² + 1，割线斜率应为两端横坐标之和。
const rows = Object.freeze([[0, 1], [1, 2], [3, 10], [6, 37]].map(Object.freeze))
const baseline = Object.freeze({op: 'baseline', n: 2})
const smooth = Object.freeze({op: 'smooth', n: 2})
const diff = Object.freeze({op: 'diff'})
const slope = Object.freeze({op: 'slope'})
const copy = processRows(rows, [])
assert.deepEqual(copy, rows)
assert.notEqual(copy, rows)
copy.forEach((row, i) => assert.notEqual(row, rows[i]))
assert.deepEqual(processRows(rows, [baseline]), [[0, -0.5], [1, 0.5], [3, 8.5], [6, 35.5]])
assert.deepEqual(processRows(rows, [smooth]), [[1, 1.5], [3, 6], [6, 23.5]])
assert.deepEqual(processRows(rows, [diff]), [[1, 1], [3, 8], [6, 27]])
assert.deepEqual(processRows(rows, [slope]), [[1, 1], [3, 4], [6, 9]])
assert.deepEqual(processRows(rows, Object.freeze([baseline, slope, smooth, diff])), [[6, 4]])
assert.deepEqual(processRows(rows, [{op: 'smooth', n: 4}]), [[6, 12.5]])
assert.deepEqual(processRows([[0, 1e16], [1, 1], [2, 3]], [smooth])[1], [2, 2])
assert.deepEqual(processRows(rows, Array(8).fill({op: 'smooth', n: 1})), rows)
assert.equal(describe([]), '原始数据')
assert.match(describe([smooth, slope]), /后向 2 点.*→.*斜率/)

for (const bad of [null, [], Array(2), [[1]], [[1, 2, 3]], [['1', 2]], [[1, NaN]],
  [[Infinity, 2]], [[1, 2], [1, 3]], [[1, 2], [0, 3]]]) {
  assert.throws(() => processRows(bad, []), /数据点|有限数值|严格递增/)
}
for (const bad of [null, Array(1), Array(9).fill(diff), [null], [{op: 'x'}], [{op: 'diff', n: 2}],
  ...[undefined, 0, -1, 1.2, '2', Infinity, 2 ** 53].map(n => [{op: 'baseline', n}])]) {
  assert.throws(() => processRows(rows, bad), /步/)
  assert.throws(() => describe(bad), /步/)
}
assert.throws(() => processRows(rows, [diff, slope, smooth, baseline]), /第 4 步至少需要 2 点/)
assert.throws(() => processRows(rows, [diff, diff, diff, slope]), /第 4 步至少需要 2 点/)
assert.throws(() => processRows([[-1e308, 0], [1e308, 1]], [slope]), /间隔超出/)
assert.throws(() => processRows([[0, -1e308], [1, 1e308]], [diff]), /结果超出/)
console.log('处理链数值、对齐、不可变性和边界检查通过')
