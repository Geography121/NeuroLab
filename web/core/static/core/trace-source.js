// 与 lab_runs.RUN_ID_PATTERN 同步，只允许访问两类运行的固定产物。
const traceKey = /^(archive|trial):([0-9]{8}T[0-9]{12}Z-[0-9a-f]{8})$/;

export async function loadTrace(key) {
  const match = typeof key === "string" && traceKey.exec(key);
  if (!match) throw new Error("运行记录链接无效，请从记录详情重新打开。");
  const [, source, id] = match;
  const trial = source === "trial";
  const path = `/lab/${trial ? "trial" : "runs"}/${id}/files/trace.json`;
  let trace;
  try {
    const response = await fetch(path, { mode: "same-origin", redirect: "error" });
    if (!response.ok) throw new Error();
    trace = await response.json();
  } catch {
    throw new Error("无法读取膜电位曲线，请检查运行记录中的 trace.json 文件。");
  }

  const { t_ms: time, v_mv: voltage, units, n_samples: count, run_id: runId } = trace ?? {};
  if (runId !== id || units?.time !== "ms" || units?.voltage !== "mV" ||
      !Array.isArray(time) || !Array.isArray(voltage) ||
      count !== time.length || count !== voltage.length || count < 2) {
    throw new Error("曲线的运行编号、单位或采样点数与记录不符。");
  }
  const rows = time.map((t, i) => {
    if (!Number.isFinite(t) || !Number.isFinite(voltage[i]) || (i > 0 && t <= time[i - 1])) {
      throw new Error("膜电位曲线包含无效数值或未按时间递增排列。");
    }
    return [t, voltage[i]];
  });
  return {
    name: `${trial ? "隔离试运行" : "归档运行"} · ${id}`,
    x: "时间 (ms)",
    y: "膜电位 (mV)",
    rows,
  };
}
