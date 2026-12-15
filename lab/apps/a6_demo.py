"""NeuroLab A6-0：marimo 最小演示。

用途：验证独立科学计算环境（.venv-lab + marimo + NumPy + Matplotlib）可用。
本文件只演示「滑块 → 参数 → 曲线」的交互闭环，**不含** LIF 或任何神经模型；
LIF 参考实现按方案放在 lab/sim/，属于后续工作包。

启动（只监听本机，前台运行，Ctrl + C 停止）：
    .venv-lab\\Scripts\\python.exe -m marimo run lab\\apps\\a6_demo.py --host 127.0.0.1 --port 2718

编辑模式（左侧改代码，右侧实时看结果）：
    .venv-lab\\Scripts\\python.exe -m marimo edit lab\\apps\\a6_demo.py --host 127.0.0.1 --port 2718
"""

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium")


@app.cell
def _(mo):
    mo.md(
        """
        # NeuroLab 实验环境演示（A6-0）

        这是 **marimo** 的交互式 notebook。下面三个滑块一旦改动，曲线会立即重新计算，
        不需要点「运行」。后面做 LIF 实验时会沿用同样的交互方式。

        演示公式：`y(t) = A · exp(-d · t) · sin(2π f t)`

        它只是一条普通的阻尼正弦波，**不是神经模型**，不参与任何科研结论。
        """
    )
    return


@app.cell
def _(mo):
    amplitude = mo.ui.slider(
        start=0.0, stop=2.0, step=0.1, value=1.0, label="振幅 A"
    )
    frequency = mo.ui.slider(
        start=0.2, stop=3.0, step=0.1, value=1.0, label="频率 f（Hz）"
    )
    damping = mo.ui.slider(
        start=0.0, stop=1.0, step=0.05, value=0.2, label="阻尼 d"
    )
    mo.hstack([amplitude, frequency, damping], justify="start", wrap=True)
    return amplitude, damping, frequency


@app.cell
def _(amplitude, damping, frequency, mo, np, plt):
    t = np.linspace(0.0, 10.0, 600)
    y = (
        amplitude.value
        * np.exp(-damping.value * t)
        * np.sin(2.0 * np.pi * frequency.value * t)
    )

    fig, ax = plt.subplots(figsize=(7.2, 3.2), dpi=110)
    ax.plot(t, y, color="#2563eb", linewidth=2)
    ax.axhline(0.0, color="#9ca3af", linewidth=0.8)
    ax.set_xlabel("时间 t（秒）")
    ax.set_ylabel("y(t)（任意单位）")
    ax.set_title("阻尼正弦波：参数由滑块实时控制")
    ax.grid(alpha=0.25)
    fig.tight_layout()

    mo.as_html(fig)
    return fig, t, y


@app.cell
def _(amplitude, damping, frequency, mo):
    mo.md(
        f"""
        **当前参数**：A = {amplitude.value:.2f}，f = {frequency.value:.2f} Hz，
        d = {damping.value:.2f}

        - 增大 **A**：整条曲线上下拉伸。
        - 增大 **f**：单位时间内振荡次数变多，波峰变密。
        - 增大 **d**：曲线衰减更快；`d = 0` 时为等幅振荡。
        """
    )
    return


@app.cell
def _():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    return np, plt


@app.cell
def _():
    import marimo as mo

    return (mo,)


if __name__ == "__main__":
    app.run()
