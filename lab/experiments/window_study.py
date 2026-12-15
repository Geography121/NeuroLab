"""生成只读专题片段。仓库根目录用实验环境运行 python -m lab.experiments.window_study。"""
import math
from pathlib import Path

from lab.sim.lif import LIFParams, analytic_rate_hz, simulate

TARGET = Path(__file__).resolve().parents[2] / "web/templates/core/window_values.html"


def render_windows():
    params = LIFParams()
    current = 0.4
    first = 10 * math.log(16)
    period = first + 2
    theory = analytic_rate_hz(params, current)
    if not math.isclose(theory, 1000 / period):
        raise ValueError("解析稳态频率与手算不符")
    parts = ["{# 由 lab.experiments.window_study 生成。请勿手工改动。 #}"]
    for duration, expected in ((20, 0), (1000, 33)):
        run = simulate(params, current, duration_ms=duration)
        times = run.spike_times_ms
        if run.spike_count != expected or any(
            abs(t - (first + i * period)) > 1e-8 for i, t in enumerate(times)
        ):
            raise ValueError(f"{duration} ms 放电时刻与解析解不符")
        # 原有协议用 0 表示不足两次，教学界面不将其解释成 0 Hz 的间隔估计。
        estimate = f"{run.mean_rate_hz:.2f} Hz" if len(times) >= 2 else "不可用"
        first_seen = f"{times[0]:.2f} ms" if len(times) else "未观察到"
        marks = "".join(
            f'<line x1="{t:.4f}" x2="{t:.4f}" y1="0" y2="1"/>' for t in times
        )
        parts.append(f"""<article id="window-{duration}">
  <h3>{duration} ms <span>{run.spike_count} 次放电</span></h3>
  <svg viewBox="0 0 {duration} 1" preserveAspectRatio="none" role="img" aria-label="{duration} 毫秒内共 {run.spike_count} 次放电">{marks}</svg>
  <div class="window-axis"><span>0</span><span>{duration} ms</span></div>
  <dl>
    <dt>首次放电</dt><dd>{first_seen}</dd>
    <dt>窗口计数频率</dt><dd>{1000 * len(times) / duration:g} Hz</dd>
    <dt>间隔估计</dt><dd>{estimate}</dd>
  </dl>
</article>""")
    parts.append(f"""<p class="window-theory">理论稳态频率 <strong>{theory:.2f} Hz</strong>。从静息到首次放电需约 {first:.2f} ms，此后每个周期还包括 2 ms 不应期，间隔约 {period:.2f} ms。</p>""")
    return "\n".join(parts) + "\n"


if __name__ == "__main__":
    fragment = render_windows()
    with TARGET.open("x", encoding="utf-8", newline="\n") as target:
        target.write(fragment)
