"""NeuroLab A6-3：正式的 LIF 单神经元实验页面（marimo）。

本页面只做三件事：

1. 调用 `lab/sim/lif.py` 的 `simulate` 做实时预览（NeuroLab 唯一的 LIF 实现）；
2. 用 Matplotlib 画膜电位曲线，并在阈值处标出每一次 spike；
3. 用户明确点击「保存本次运行」时，调用 `lab/experiments/lif_run.py` 的
   `create_lif_run`，在 `data/runs/<run-id>/` 下生成
   `run.json` / `trace.json` / `membrane_potential.png`。

页面里**没有第二套 LIF 方程**，也不自己定义 JSON 或图片的保存格式：
拖动滑块只是预览，不会写入磁盘；只有点击按钮才产生正式运行记录。
每次执行只读取一次滑块、构造一次参数、模拟一次，并把关键结果一起放进
`snapshot`；曲线、结果表与保存都只读这个快照，避免不同单元格读到不同批次的输入。

启动（只监听本机，前台运行，Ctrl + C 停止）：

    cd d:\\NeuroLab
    .\\.venv-lab\\Scripts\\python.exe -m marimo run lab\\apps\\lif_app.py --host 127.0.0.1 --port 2718

编辑模式（左侧改代码，右侧实时看结果）：

    .\\.venv-lab\\Scripts\\python.exe -m marimo edit lab\\apps\\lif_app.py --host 127.0.0.1 --port 2718

浏览已保存的运行记录：启动 NeuroLab 网站后打开 <http://127.0.0.1:8000/lab/>。
"""

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys
    from pathlib import Path

    import marimo as mo

    # marimo 可能从其他工作目录启动；显式把仓库根加入 sys.path，
    # 保证 `import lab.*` 指向本仓库的这一份代码。
    repo_root = Path(__file__).resolve().parents[2]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    # 唯一 LIF 科学实现与唯一运行记录层（A6-1 / A6-2）。
    from lab.experiments.lif_run import create_lif_run
    from lab.sim.lif import (
        DEFAULT_DT_MS,
        LIFParams,
        analytic_rate_hz,
        rheobase_current_na,
        simulate,
        steady_state_voltage_mv,
    )

    return (
        DEFAULT_DT_MS,
        LIFParams,
        analytic_rate_hz,
        create_lif_run,
        mo,
        np,
        plt,
        rheobase_current_na,
        simulate,
        steady_state_voltage_mv,
    )


@app.cell
def _(mo):
    mo.md(
        """
        # LIF 单神经元实验

        这是一个**漏电积分-放电（Leaky Integrate-and-Fire, LIF）**神经元：
        输入电流给膜电容充电，膜电位上升；到达阈值时产生一次 **spike**（放电），
        随后重置并进入短暂的不应期。

        **怎么用**

        1. 拖动下面的 **输入电流 I**，看膜电位曲线和 spike 数量怎样变化；
        2. 试试把电流调到 0.375 nA 以下（基强度），神经元就不再放电；
        3. 需要时再展开「高级参数」，改变时间常数、阈值或不应期；
        4. 结果满意后点击 **保存本次运行**，才会在 `data/runs/<run-id>/` 留下正式记录。

        拖动滑块只做实时预览，不会产生新的运行目录。
        """
    )
    return


@app.cell
def _(mo):
    current = mo.ui.slider(
        start=0.0,
        stop=2.0,
        step=0.01,
        value=0.5,
        label="输入电流 I（nA）",
    )
    duration = mo.ui.dropdown(
        options={
            "200 ms": 200.0,
            "500 ms": 500.0,
            "1000 ms": 1000.0,
            "2000 ms": 2000.0,
        },
        value="1000 ms",
        label="模拟时长",
    )
    tau = mo.ui.slider(
        start=5.0,
        stop=30.0,
        step=1.0,
        value=10.0,
        label="膜时间常数 tau_m（ms）",
    )
    threshold = mo.ui.slider(
        start=-65.0,
        stop=-45.0,
        step=0.5,
        value=-55.0,
        label="放电阈值 V_th（mV）",
    )
    refractory = mo.ui.slider(
        start=0.0,
        stop=5.0,
        step=0.5,
        value=2.0,
        label="绝对不应期 t_ref（ms）",
    )
    advanced = mo.accordion(
        {
            "高级参数（可选，默认值来自 NEST iaf_psc_alpha）": mo.vstack(
                [tau, threshold, refractory]
            )
        }
    )
    mo.vstack([current, duration, advanced])
    return advanced, current, duration, refractory, tau, threshold


@app.cell
def _(
    DEFAULT_DT_MS,
    LIFParams,
    analytic_rate_hz,
    current,
    duration,
    refractory,
    rheobase_current_na,
    simulate,
    steady_state_voltage_mv,
    tau,
    threshold,
):
    # 一次执行内只读取一次输入、只构造一次参数、只模拟一次，并把页面要显示的
    # 派生量一起算好后放进同一个快照。曲线、关键结果与保存都只读这个快照，
    # 因此不会出现「spike 时刻来自 0.47 nA、放电率来自 0.41 nA」这类混用
    # （A6-3 验收回归）。
    current_na = float(current.value)
    duration_ms = float(duration.value)
    params = LIFParams(
        tau_m_ms=float(tau.value),
        v_threshold_mv=float(threshold.value),
        t_refractory_ms=float(refractory.value),
    )
    try:
        result = simulate(
            params,
            current_na,
            duration_ms=duration_ms,
            dt_ms=DEFAULT_DT_MS,
        )
    except (ValueError, RuntimeError) as exc:
        snapshot = None
        simulate_error = str(exc)
    else:
        simulate_error = ""
        snapshot = {
            "params": params,
            "current_na": current_na,
            "duration_ms": duration_ms,
            "result": result,
            "rate_hz": result.mean_rate_hz,
            "analytic_rate_hz": analytic_rate_hz(params, current_na),
            "rheobase_current_na": rheobase_current_na(params),
            "v_inf_mv": steady_state_voltage_mv(params, current_na),
        }
    return params, simulate_error, snapshot


@app.cell
def _(mo, np, plt, simulate_error, snapshot):
    if snapshot is None:
        fig = None
        plot_output = mo.md(f"**当前参数无法计算**：{simulate_error}")
    else:
        plot_result = snapshot["result"]
        spike_marks = plot_result.spike_times_ms
        fig, ax = plt.subplots(figsize=(7.6, 3.6), dpi=110)
        ax.plot(
            plot_result.t_ms,
            plot_result.v_mv,
            color="#2563eb",
            linewidth=1.1,
            label="膜电位 V(t)",
        )
        ax.axhline(
            plot_result.params.v_threshold_mv,
            color="#dc2626",
            linewidth=0.9,
            linestyle="--",
            label=f"阈值 {plot_result.params.v_threshold_mv:g} mV",
        )
        ax.axhline(
            plot_result.params.v_rest_mv,
            color="#9ca3af",
            linewidth=0.9,
            linestyle=":",
            label=f"静息电位 {plot_result.params.v_rest_mv:g} mV",
        )
        if spike_marks.size:
            ax.plot(
                spike_marks,
                np.full(spike_marks.size, plot_result.params.v_threshold_mv),
                linestyle="none",
                marker="v",
                markersize=5,
                color="#dc2626",
                label=f"spike（{spike_marks.size} 次）",
            )
        ax.set_xlabel("时间（ms）")
        ax.set_ylabel("膜电位（mV）")
        ax.set_title(
            f"LIF 单神经元：I = {snapshot['current_na']:.2f} nA，"
            f"时长 {snapshot['duration_ms']:.0f} ms"
        )
        ax.grid(alpha=0.25)
        ax.legend(loc="lower right", fontsize=8, framealpha=0.9)
        fig.tight_layout()
        plot_output = mo.as_html(fig)
    plot_output
    return (fig,)


@app.cell
def _(mo, snapshot):
    if snapshot is None:
        results_view = mo.md("没有可展示的数值结果。")
    else:
        metrics = snapshot["result"]
        spike_values = metrics.spike_times_ms
        rate_text = (
            f"{snapshot['rate_hz']:.2f} Hz"
            if metrics.spike_count >= 2
            else "0.00 Hz（spike 不足 2 次）"
        )
        preview = "、".join(f"{value:.2f}" for value in spike_values[:5]) or "无"
        results_view = mo.md(
            f"""
            ### 关键结果

            | 指标 | 数值 |
            |---|---|
            | spike 数 | **{metrics.spike_count}** |
            | 放电率（首末 spike 之间） | **{rate_text}** |
            | 解析稳态放电率（对照） | {snapshot['analytic_rate_hz']:.2f} Hz |
            | 基强度 I_rh | {snapshot['rheobase_current_na']:.3f} nA |
            | 稳态电位 V_inf | {snapshot['v_inf_mv']:.2f} mV |
            | 前 5 个 spike 时刻 | {preview} ms |

            > 放电率由首末 spike 的间隔算出；解析值与基强度直接取自
            > `lab/sim/lif.py`，只用于对照，页面不另写公式。
            > 表中所有数值与曲线、保存记录都来自同一次模拟快照。
            """
        )
    results_view
    return (results_view,)


@app.cell
def _(mo, params):
    params_view = mo.md(
        f"""
        ### 当前模型参数

        | 参数 | 值 | 含义 |
        |---|---|---|
        | `tau_m_ms` | {params.tau_m_ms:g} ms | 膜时间常数 |
        | `r_m_mohm` | {params.r_m_mohm:g} MΩ | 膜电阻（默认由 tau_m / C_m 推得） |
        | `v_rest_mv` | {params.v_rest_mv:g} mV | 静息 / 漏电反转电位 |
        | `v_threshold_mv` | {params.v_threshold_mv:g} mV | 放电阈值 |
        | `v_reset_mv` | {params.v_reset_mv:g} mV | 重置电位 |
        | `t_refractory_ms` | {params.t_refractory_ms:g} ms | 绝对不应期 |

        默认值来自 NEST `iaf_psc_alpha`；方程、单位与验证见 `docs/LIF_MODEL.md`。
        本页只开放输入电流、模拟时长与三个高级参数，其余参数保持默认。
        """
    )
    params_view
    return (params_view,)


@app.cell
def _(mo):
    save_button = mo.ui.run_button(label="保存本次运行")
    save_button
    return (save_button,)


@app.cell
def _(DEFAULT_DT_MS, create_lif_run, mo, save_button, snapshot):
    if snapshot is None:
        save_status = mo.md("当前参数无法计算，未写入 `data/runs/`。")
    elif not save_button.value:
        save_status = mo.md(
            "拖动滑块只会实时预览，不会写入 `data/runs/`。"
            "点击上方 **保存本次运行** 才会按 `lab/experiments/lif_run.py` "
            "生成正式运行记录。"
        )
    else:
        try:
            record = create_lif_run(
                params=snapshot["params"],
                current_na=snapshot["current_na"],
                duration_ms=snapshot["duration_ms"],
                dt_ms=DEFAULT_DT_MS,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            save_status = mo.md(f"**保存失败**：{exc}")
        else:
            save_status = mo.md(
                f"""
                ### 已保存运行

                - **run-id**：`{record.run_id}`
                - 目录：`{record.run_dir}`
                - 结果：{record.spike_count} 次 spike，平均放电率
                  {record.mean_rate_hz:.6f} Hz
                - 产物：`run.json`、`trace.json`、`membrane_potential.png`
                - 浏览与查看图片：<http://127.0.0.1:8000/lab/>
                - 命令行复核：

                  ```
                  .venv-lab\\Scripts\\python.exe -m lab.experiments.lif_run verify "{record.run_dir}"
                  ```
                """
            )
    save_status
    return (save_status,)


if __name__ == "__main__":
    app.run()
