"""个人 LIF 研究副本。工作台每次成功运行都会生成独立版本。"""
import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    from dataclasses import asdict
    from lif import DEFAULT_DT_MS, LIFParams, simulate
    return DEFAULT_DT_MS, LIFParams, asdict, mo, simulate


@app.cell
def _(mo):
    mo.md("""
    # 个人 LIF 副本
    此处运行的是可改写的个人模型。先预测，再改输入变换，比较放电次数。
    工作台和命令行 run 会保存实际执行的源码、参数和结果。marimo 原生编辑器仅作预览。
    """)
    return


@app.cell
def _(DEFAULT_DT_MS, LIFParams):
    requested_na = 0.5
    duration_ms = 1000.0
    step_ms = DEFAULT_DT_MS
    params = LIFParams()
    return duration_ms, params, requested_na, step_ms


@app.cell
def _(requested_na):
    # 可尝试将下行改成 applied_na = requested_na * 0.8，再解释差异。
    applied_na = requested_na
    return (applied_na,)


@app.cell
def _(applied_na, asdict, duration_ms, params, requested_na, simulate, step_ms):
    trace = simulate(params, applied_na, duration_ms=duration_ms, dt_ms=step_ms)
    personal_result = {
        "inputs": {
            "requested_na": requested_na,
            "applied_na": applied_na,
            "duration_ms": duration_ms,
            "dt_ms": step_ms,
            "parameters": asdict(params),
        },
        "outputs": {
            "spike_count": trace.spike_count,
            "spike_times_ms": trace.spike_times_ms.tolist(),
            "t_ms": trace.t_ms.tolist(),
            "v_mv": trace.v_mv.tolist(),
        },
    }
    return personal_result, trace


@app.cell
def _(applied_na, duration_ms, mo, trace):
    mo.md(f"**个人模拟**　{applied_na:.3f} nA · {duration_ms:g} ms 内共 {trace.spike_count} 次放电")
    return


if __name__ == "__main__":
    app.run()
