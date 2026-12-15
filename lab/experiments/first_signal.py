"""从仓库根目录用实验环境运行，生成第一课只读教学数据，拒绝覆盖。"""
import json
import math
from pathlib import Path

from lab.sim.lif import LIFParams, simulate

params = LIFParams()
records = {}
for pa in (370, 375, 380, 400):
    run = simulate(params, pa / 1000, duration_ms=100, dt_ms=0.1)
    # 默认模型复位到静息电位，下一次充电前有 2 毫秒不应期。
    expected = []
    if pa > 375:
        delay = -10 * math.log1p(-375 / pa)
        t = delay
        while t <= 100:
            expected.append(t)
            t += 2 + delay
    actual = run.spike_times_ms.tolist()
    if len(actual) != len(expected) or any(abs(a-b)>1e-8 for a,b in zip(actual,expected)):
        raise ValueError(f"{pa} pA 的解析校验失败")
    records[pa] = [run.v_mv.round(6).tolist(), actual]
    print(pa, actual, run.v_mv[-1])

target = Path("web/core/static/core/first-signal/records.js")
with target.open("x", encoding="utf-8") as out:
    out.write("const records=" + json.dumps(records, separators=(",", ":")) + ";\n")
