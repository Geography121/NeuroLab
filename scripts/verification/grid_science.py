"""核对网页教学网格、首页样本与唯一参考模型。用 .venv-lab 运行。"""
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "web")]
from core.lif_grid import MS, PA, TRACES, cell
from lab.sim.lif import LIFParams, analytic_rate_hz, simulate, steady_state_voltage_mv


def verify():
    params = LIFParams()
    js = (ROOT / "web/core/static/core/lif-trace.js").read_text(encoding="utf8")
    home = json.loads(js.split("export const samples = ")[1])
    np.testing.assert_array_equal(home, TRACES[400])
    largest = 0
    for pa in PA:
        current = pa / 1000
        result = simulate(params, current, duration_ms=100, dt_ms=0.25)
        before = result.t_ms < result.spike_times_ms[0] if result.spike_count else slice(None)
        np.testing.assert_allclose(TRACES[pa], result.v_mv[before], rtol=0, atol=1e-9)
        for ms in MS:
            sample = cell(pa, ms)
            spikes = simulate(params, current, duration_ms=ms, dt_ms=0.1).spike_times_ms
            np.testing.assert_equal(sample["count"], len(spikes))
            np.testing.assert_allclose(sample["events"], spikes, rtol=0, atol=1e-8)
            np.testing.assert_allclose(sample["steady"], analytic_rate_hz(params, current), rtol=1e-12)
            np.testing.assert_allclose(sample["limit"], steady_state_voltage_mv(params, current), rtol=1e-12)
            if len(spikes):
                largest = max(largest, max(abs(spikes - sample["events"])))
    for ms in MS:
        minimum = 375 / -np.expm1(-ms / 10)
        # 有限窗的下界略大于 375，长窗下浮点表示可能舍入到 375。
        expected = [pa for pa in PA if pa > 375 and pa >= minimum]
        observed = [pa for pa in PA if cell(pa, ms)["count"]]
        assert expected == observed and 0 < len(expected) < len(PA), ms
        for factor, fires in ((0.99999, False), (1.00001, True)):
            run = simulate(params, minimum * factor / 1000, duration_ms=ms, dt_ms=0.1)
            assert (run.spike_count > 0) == fires, (ms, minimum, factor)
    print(f"PASS {len(PA)*len(MS)} 格，{len(MS)} 组首发边界，{len(PA)} 段采样，事件最大偏差 {largest:.4g} ms")


if __name__ == "__main__":
    verify()
