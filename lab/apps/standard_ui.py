"""标准 LIF 工具的独立 HTML 视图。只读入本次计算结果，不运行或保存模型。"""
from html import escape
from math import ceil
from urllib.parse import urlsplit

PRESET_MS = (10, 20, 30, 50, 100, 250, 500, 1000)
DURATIONS = sorted((*PRESET_MS, 200, 2000))


def _trace(result, params, duration):
    """仅连接同一次充电段的采样点，绝不跨放电事件插值。"""
    end = min(duration, 100.0)
    stop = int(result.t_ms.searchsorted(end, side="right"))
    events = result.spike_times_ms
    events = events[:events.searchsorted(end, side="right")]
    floor = min(params.v_rest_mv, params.v_reset_mv, float(result.v_mv[:stop].min()))
    span = params.v_threshold_mv - floor
    stride = max(1, ceil(stop / 600))
    paths = []
    marks = []
    start = 0
    # 放电标记按事件时间绘制，曲线只取真实采样值，不补虚构的尖峰或复位线。
    for event in [*events, None]:
        limit = stop if event is None else int(result.t_ms.searchsorted(event, side="left"))
        if event is not None:
            marks.append(f'<circle cx="{600 * event / end:.3f}" cy="12" r="3.8"/>')
        indices = list(range(start, limit, stride))
        if indices and indices[-1] != limit - 1:
            indices.append(limit - 1)
        for index in indices:
            x = 600 * result.t_ms[index] / end
            y = 12 + 162 * (params.v_threshold_mv - result.v_mv[index]) / span
            paths.append(f'{"M" if index == start else "L"}{x:.3f},{y:.3f}')
        start = limit
    return f"""
    <figure>
      <div class="row"><b>膜电位 · mV</b><span>前 {end:g} ms 内 {len(events)} 次放电</span></div>
      <div class="plot">
        <span class="scale">{params.v_threshold_mv:g}<br><span>{floor:g}</span></span>
        <svg role="img" aria-label="前 {end:g} 毫秒内放电 {len(events)} 次，阈值 {params.v_threshold_mv:g} 毫伏" viewBox="0 0 600 186">
          <path d="M0 12H600" stroke="#ffbf80" stroke-dasharray="5 6"/>
          <path d="M0 66H600M0 120H600M0 174H600" stroke="#396064"/>
          <path d="{' '.join(paths)}" fill="none" stroke="#82efd3" stroke-width="2"/>
          <g fill="#ffbf80">{''.join(marks)}</g>
        </svg>
      </div>
      <div class="row axis"><span>0</span><span>{end / 2:g}</span><span>{end:g} ms</span></div>
      <figcaption>实线为抽样膜电位，虚线为阈值，圆点为放电时刻。跨复位处断开，不描绘真实尖峰。采样步长 {result.dt_ms:g} ms。</figcaption>
    </figure>"""


_STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#f7f8f5;color:#142e36;font:1rem/1.65 "Segoe UI","Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
main{width:min(1120px,92%);margin:2rem auto 4rem}
.row{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:.3rem 1rem}
header{border-bottom:1px solid #c8d5d3;padding-bottom:.75rem}
header b{font-size:1.35rem}header span,small{color:#25655e}
h1{font-size:clamp(1.55rem,4vw,2.2rem);margin:1.4rem 0 .25rem}
h2{font-size:1.16rem;margin:0 0 .6rem}
p{margin:.5rem 0 1.25rem;color:#425d62}
.bench{display:grid;grid-template-columns:minmax(15rem,29%) minmax(0,1fr);gap:2rem}
form{padding:1.25rem;background:#fff;border:1px solid #d1dcd9;border-radius:1rem;align-self:start;min-width:0}
form label{display:block;font-size:.94rem;margin-bottom:.8rem}
input,select,button{font:inherit;color:inherit;display:block;width:100%;min-width:0;border:1px solid #90aaa9;border-radius:.5rem;padding:.5rem .75rem;background:white;margin-top:.25rem}
button,a{cursor:pointer;font-weight:600;color:#115852}
#preview{background:#115852;color:white;border-color:#115852;margin-top:1.2rem}
#save,#run{margin:.65rem 0}button:hover{box-shadow:0 0 0 2px #559b8a}
#snapshots{margin-top:1rem;max-height:21rem;overflow:auto}
#snapshots button{text-align:left;overflow-wrap:anywhere;font-weight:500}
#snapshots button[aria-current=true]{background:#e0f1eb;border-color:#115852}
.retention{border:none;background:#e0f1eb;margin:1rem 0;padding:1rem}
.retention code{font-size:.9rem}
:focus-visible{outline:3px solid #a44410;outline-offset:3px}
figure{background:linear-gradient(135deg,#0a2330,#124549);color:#edfffc;margin:0;padding:1.25rem 5%;border-radius:1rem;font-variant-numeric:tabular-nums}
.plot{display:grid;grid-template-columns:max-content minmax(0,1fr);align-items:stretch;gap:.7rem;margin-top:1rem}
.scale{position:relative;line-height:1;font-size:.85rem}.scale span{position:absolute;bottom:0;left:0}
svg{display:block;width:100%;overflow:visible}
.axis{margin-left:2.2rem;font-size:.9rem}
figcaption{font-size:.9rem;margin-top:1rem;color:#c1dddd}
dl{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:1rem;margin:1.3rem 0}
dt{font-size:.9rem;color:#456267}dd{margin:0;font-size:clamp(1.1rem,2vw,1.45rem);font-variant-numeric:tabular-nums;font-weight:600}
.notice{padding:1rem;background:#e0f1eb;margin-bottom:1.2rem;border-left:4px solid #25655e}
.notice a{display:block}details{border-top:1px solid #c8d5d3;padding-top:.8rem}summary{cursor:pointer;font-weight:600}
@media(max-width:56rem){.bench{grid-template-columns:minmax(0,1fr);gap:1.3rem}dl{grid-template-columns:repeat(2,minmax(0,1fr))}}
"""


def render(snapshot, token, message='', detail_url='', *, key='', context='', history=(), back='') -> str:
    params = snapshot["params"]
    result = snapshot["result"]
    duration = snapshot["duration_ms"]
    current = snapshot["current_na"]
    count = result.spike_count
    first = f"{result.spike_times_ms[0]:.2f} ms" if count else "未观察到"
    estimate = f"{result.mean_rate_hz:.2f} Hz" if count >= 2 else "不可用"
    options = "".join(
        f'<option value="{ms}"{" selected" if ms == duration else ""}>{ms} ms</option>'
        for ms in DURATIONS
    )
    link = ""
    navigation = ""
    target = urlsplit(back)
    if target.scheme == "http" and target.hostname in ("127.0.0.1", "localhost"):
        label = ("返回研究问题" if target.path.startswith("/research/") else
                 "返回所选网格" if target.path == "/lab/grid/" else "返回实验记录")
        navigation = f'<a id="lab-back" href="{escape(back)}">← {label}</a>'
    if detail_url:
        target = urlsplit(detail_url)
        if target.scheme == "http" and target.hostname in ("127.0.0.1", "localhost"):
            link = f'<a id="detail" href="{escape(detail_url)}">回到 NeuroLab 查看这次运行 →</a>'
    notice = f'<div class="notice" role="status">{escape(message)}{link}</div>' if message or link else ""
    auth = (f'<input type="hidden" name="token" value="{escape(token)}">'
            f'<input type="hidden" name="context" value="{escape(context)}">')
    rows = "".join(
        f'<button name="snapshot" value="{escape(item)}" aria-current="{str(item == key).lower()}">'
        f'{amplitude:.3f} nA · {length:g} ms<br><small>{escape(item)}</small></button>'
        for item, amplitude, length in history
    )
    history_form = f"""<form method="post" action="./" id="snapshots">
        {auth}<input type="hidden" name="action" value="review">
        <h2>本入口的运行快照</h2>
        {rows or '<small>明确运行后可在这里回看。</small>'}
      </form>"""
    status = "已正式保存（隔离库）" if link else "临时快照" if key else "参数预览"
    retention = ""
    if key:
        retention = f"""<form method="post" action="./" class="retention">
        {auth}<input type="hidden" name="snapshot" value="{escape(key)}">
        <b>{status}</b>　<code>{escape(key)}</code><br>
        模型 {escape(snapshot['revision'])} · 源码摘要 <code>{escape(snapshot['source'][:12])}</code>
        <button id="save" name="action" value="save">{'核对已保存的记录' if link else '保存本次运行'}</button>
        <small>只保留此编号对应的原始快照，调参区未执行的修改不会写入。</small>
      </form>"""
    return f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="same-origin">
<title>标准 LIF 实验 · NeuroLab</title><style>{_STYLE}</style></head>
<body><main>
  <header class="row"><b>NeuroLab</b>{navigation}<span>本机实验室　/　隔离试运行</span></header>
  <h1>恒流下的神经元放电</h1>
  <p>这里运行标准 LIF 模型。站内示波器使用预计算演示，实验工具的预览不写记录。明确运行后才生成临时快照。</p>
  {notice}
  <div class="bench">
    <div>
    <form method="post" action="./">
      <h2>标准模型参数</h2>
      {auth}
      <label>输入电流 · nA<input name="current_na" type="number" min="0" max="2" step="0.001" required value="{current:.3f}"></label>
      <label>观察时长<select name="duration_ms">{options}</select></label>
      <label>膜时间常数 · ms<input name="tau_m_ms" type="number" min="5" max="30" step="1" required value="{params.tau_m_ms:g}"></label>
      <label>放电阈值 · mV<input name="v_threshold_mv" type="number" min="-65" max="-45" step="0.5" required value="{params.v_threshold_mv:g}"></label>
      <label>绝对不应期 · ms<input name="t_refractory_ms" type="number" min="0" max="5" step="0.5" required value="{params.t_refractory_ms:g}"></label>
      <button id="preview" name="action" value="preview">预览结果</button>
      <button id="run" name="action" value="run">运行并生成快照</button>
      <small>临时快照只写入隔离目录，目前不会自动清理。</small>
    </form>
    {history_form}
    </div>
    <section id="result" data-snapshot="{escape(key)}" aria-labelledby="result-title">
      <h2 id="result-title">{status}　{current:.3f} nA · {duration:g} ms</h2>
      {_trace(result, params, duration)}
      <dl>
        <div><dt>全窗放电</dt><dd>{count} 次</dd></div>
        <div><dt>计数频率</dt><dd>{1000 * count / duration:.6g} Hz</dd></div>
        <div><dt>间隔估计</dt><dd>{estimate}</dd></div>
        <div><dt>理论稳态</dt><dd>{snapshot['analytic_rate_hz']:.2f} Hz</dd></div>
      </dl>
      <p>首次放电　<strong>{first}</strong>。计数频率按整个观察窗的秒数计算。间隔估计取平均放电间隔的倒数，少于两次放电时不可用。</p>
      {retention}
      <details><summary>核对模型与假设</summary>
        <p>膜电阻 {params.r_m_mohm:g} MΩ，静息电位 {params.v_rest_mv:g} mV，膜时间常数 {params.tau_m_ms:g} ms。达到 {params.v_threshold_mv:g} mV 后复位至 {params.v_reset_mv:g} mV 并保持 {params.t_refractory_ms:g} ms。理论稳态按相同恒流持续施加推算，有限窗口的计数频率可以与之不同。</p>
      </details>
    </section>
  </div>
</main></body></html>"""
