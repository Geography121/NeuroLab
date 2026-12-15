// 每步只读取上一步的结果，横坐标始终取自原始采样点。
function validateSteps(steps) {
  if (!Array.isArray(steps) || steps.length > 8) throw new Error('处理链必须是最多 8 步的数组')
  for (const [i, step] of steps.entries()) {
    const label = `第 ${i + 1} 步`
    if (!step || typeof step !== 'object' || Array.isArray(step) || !Object.hasOwn(step, 'op') ||
        !['baseline', 'smooth', 'diff', 'slope'].includes(step.op)) {
      throw new Error(label + '的处理方式无效')
    }
    const needsN = step.op === 'baseline' || step.op === 'smooth'
    if (needsN && (!Object.hasOwn(step, 'n') || !Number.isSafeInteger(step.n) || step.n < 1)) {
      throw new Error(label + '的点数必须为正整数')
    }
    if (Object.keys(step).length !== (needsN ? 2 : 1)) throw new Error(label + '含多余参数')
  }
}

export function describe(steps) {
  validateSteps(steps)
  return steps.map(({op, n}) => {
    switch (op) {
      case 'baseline': return `减去前 ${n} 点均值`
      case 'smooth': return `后向 ${n} 点均值（完整窗口）`
      case 'diff': return '相邻差分（归后点）'
      case 'slope': return '相邻斜率（归后点）'
    }
  }).join(' → ') || '原始数据'
}

// 补偿求和，减少大值离开滑动窗口时丢失小值的误差。
function windowMeans(rows, n, firstOnly) {
  let sum = 0, correction = 0
  function add(value) {
    const next = sum + value
    correction += Math.abs(sum) >= Math.abs(value)
      ? (sum - next) + value : (value - next) + sum
    sum = next
  }
  const result = []
  for (let i = 0; i < rows.length; i++) {
    if (i >= n) add(-rows[i - n][1])
    add(rows[i][1])
    if (i < n - 1) continue
    result.push([rows[i][0], (sum + correction) / n])
    if (firstOnly) break
  }
  return result
}

export function processRows(rows, steps) {
  validateSteps(steps)
  if (!Array.isArray(rows) || !rows.length) throw new Error('至少需要一个数据点')
  let current = Array.from(rows, (row, i) => {
    if (!Array.isArray(row) || row.length !== 2 || !Number.isFinite(row[0]) || !Number.isFinite(row[1])) {
      throw new Error(`第 ${i + 1} 行必须是两个有限数值`)
    }
    if (i && row[0] <= rows[i - 1][0]) throw new Error(`第 ${i + 1} 行横坐标须严格递增`)
    return [row[0], row[1]]
  })
  for (const [i, {op, n}] of steps.entries()) {
    const label = `第 ${i + 1} 步`
    const required = n ?? 2
    if (current.length < required) throw new Error(`${label}至少需要 ${required} 点，当前只有 ${current.length} 点`)
    if (op === 'baseline') {
      const mean = windowMeans(current, n, true)[0][1]
      current = current.map(([x, y]) => [x, y - mean])
    } else if (op === 'smooth') {
      current = windowMeans(current, n, false)
    } else {
      current = current.slice(1).map(([x, y], j) => {
        const [previousX, previousY] = current[j]
        const interval = op === 'slope' ? x - previousX : 1
        if (!Number.isFinite(interval)) throw new Error(label + '的横坐标间隔超出数值范围')
        return [x, (y - previousY) / interval]
      })
    }
    if (current.some(([, y]) => !Number.isFinite(y))) throw new Error(label + '的结果超出数值范围')
  }
  return current
}
