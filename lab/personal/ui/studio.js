"use strict";
const byId = id => document.getElementById(id);
const editor = byId("code");
const picker = byId("draft");
const drafts = [];
let template, versions = [], snapshot;

async function api(route, code) {
    const headers = {"X-NeuroLab": "studio"};
    const options = {headers};
    if (code !== undefined) {
        headers["Content-Type"] = "application/json";
        options.method = "POST";
        options.body = JSON.stringify({code, restore:drafts[picker.selectedIndex].restore});
    }
    const response = await fetch("api/" + route, options);
    const data = await response.json();
    if (!response.ok || data.error) throw new Error(data.error || "无法完成操作");
    return data;
}
const readVersion = id => api("version?id=" + encodeURIComponent(id));

function updateLine() {
    const n = editor.value.slice(0, editor.selectionStart).split("\n").length;
    byId("line").textContent = "Python　行 " + n;
}
function openDraft() {
    editor.value = drafts[picker.selectedIndex].code;
    editor.setSelectionRange(0, 0);
    editor.scrollTop = editor.scrollLeft = 0;
    updateLine();
}
function addDraft(code, restore) {
    drafts.push({code, restore});
    picker.add(new Option("草稿 " + drafts.length + (restore ? " · 源自 " + restore.slice(0,8) : "")));
    picker.selectedIndex = drafts.length - 1;
    openDraft();
}
picker.onchange = openDraft;
editor.oninput = () => {
    drafts[picker.selectedIndex].code = editor.value;
    updateLine();
};
editor.onkeyup = editor.onclick = editor.onselect = updateLine;
editor.onkeydown = event => {
    if (event.ctrlKey && event.key === "Enter") {
        event.preventDefault();
        byId("run").click();
    }
};
byId("new").onclick = () => addDraft(template);
byId("restore").onclick = () => addDraft(snapshot.code, snapshot.id);
byId("locate").onclick = () => {
    const match = /^[ \t]*applied_na[ \t]*=(?!=).*$/m.exec(editor.value);
    if (!match) {
        byId("line").textContent = "未找到 applied_na 赋值行";
        return;
    }
    const end = match.index + match[0].length;
    editor.focus();
    editor.setSelectionRange(end, end);
    editor.scrollTop = editor.value.slice(0, end).split("\n").length *
        parseFloat(getComputedStyle(editor).lineHeight) - editor.clientHeight / 2;
    updateLine();
};

function historyList() {
    const list = byId("history");
    list.textContent = versions.length ? "" : "暂无版本";
    for (const item of versions) {
        const button = document.createElement("button");
        const date = new Date(item.created_at).toLocaleString("zh-CN", {hour12:false});
        button.textContent = (item.ok ? date : "校验失败") + "　·　" + item.id.slice(0,8);
        button.setAttribute("aria-current", String(item.id === snapshot?.id));
        button.onclick = () => perform("正在读取快照…", async () => {
            await display(await readVersion(item.id), "历史快照");
        });
        list.append(button);
    }
}

function plot(times, duration) {
    const figure = document.querySelector("figure");
    figure.hidden = true;
    if (!Number.isFinite(duration) || duration <= 0 || !Array.isArray(times) ||
        !times.every(t => Number.isFinite(t) && t >= 0 && t <= duration)) return;
    const canvas = figure.querySelector("canvas");
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0,0,canvas.width,canvas.height);
    ctx.fillStyle = "#087765";
    for (const t of times) ctx.fillRect(Math.round(t / duration * (canvas.width - 4)), 10, 4, 130);
    byId("end").textContent = duration;
    figure.hidden = false;
}

// 只绘制归档的模拟值。两版使用同一坐标系，缺少序列时不补造轨迹。
function tracePlot(outputs, prior) {
    const panel = byId("voltage"), slider = byId("cursor"), button = byId("span");
    const valid = o => Array.isArray(o?.t_ms) && Array.isArray(o.v_mv) &&
        o.t_ms.length === o.v_mv.length && o.t_ms.length > 1 && o.t_ms[0] === 0 &&
        o.t_ms.every((t,i) => Number.isFinite(t) && (!i || t > o.t_ms[i-1])) &&
        o.v_mv.every(Number.isFinite);
    panel.hidden = !valid(outputs);
    if (panel.hidden) return;
    const prev = valid(prior) ? prior : null;
    const times = outputs.t_ms, last = times.at(-1);
    const canvas = byId("trace"), ctx = canvas.getContext("2d");
    let full = last <= 100;
    button.hidden = full;
    byId("legend").textContent = "实线 · 本版" + (prev ? "　虚线 · 上一成功版本" : "");
    function draw() {
        const end = full ? last : 100;
        let low = Infinity, high = -Infinity;
        const data = prev ? [prev, outputs] : [outputs];
        for (const o of data) {
            for (let i=0; i<o.t_ms.length && o.t_ms[i]<=end; i++) {
                low = Math.min(low, o.v_mv[i]);
                high = Math.max(high, o.v_mv[i]);
            }
        }
        low = Math.floor(low); high = Math.max(low + 1, Math.ceil(high));
        const x = t => 117 + t / end * 825;
        const y = v => 274 - (v-low)/(high-low)*240;
        ctx.clearRect(0,0,1000,358);
        ctx.font = "32px Consolas, monospace";
        ctx.fillStyle = "#3a5754";
        ctx.lineWidth = 2;
        ctx.setLineDash([]);
        for (const v of [low,(low+high)/2,high]) {
            ctx.strokeStyle = "#b9d3cb";
            ctx.beginPath(); ctx.moveTo(117,y(v)); ctx.lineTo(942,y(v)); ctx.stroke();
            ctx.textAlign = "right"; ctx.fillText(String(v),104,y(v)+10,100);
        }
        ctx.textAlign = "center";
        for (const t of [0,end/2,end]) ctx.fillText(String(+t.toFixed(2)),x(t),329,110);
        for (const o of data) {
            ctx.beginPath();
            ctx.strokeStyle = o===prev ? "#b56025" : "#006b5f";
            ctx.setLineDash(o===prev ? [14,9] : []);
            ctx.lineWidth = o===prev ? 4 : 5;
            for (let i=0; i<o.t_ms.length && o.t_ms[i]<=end; i++)
                ctx.lineTo(x(o.t_ms[i]),y(o.v_mv[i]));
            ctx.stroke();
        }
        const i = Number(slider.value);
        ctx.setLineDash([]); ctx.fillStyle = "#142f40";
        ctx.beginPath(); ctx.arc(x(times[i]),y(outputs.v_mv[i]),10,0,2*Math.PI); ctx.fill();
        byId("sample").textContent = times[i].toFixed(2) + " ms　" + outputs.v_mv[i].toFixed(3) + " mV";
    }
    function reset() {
        slider.max = full ? times.length-1 : times.findIndex(t=>t>100)-1;
        slider.value = Math.round(Number(slider.max)/2);
        button.textContent = full ? "前 100 ms" : "完整时段";
        draw();
    }
    slider.oninput = draw;
    button.onclick = () => { full = !full; reset(); };
    reset();
}

async function compare(current) {
    const box = byId("compare");
    box.textContent = "";
    const index = versions.findIndex(v => v.id === current.id);
    const previous = versions.slice(index + 1).find(v => v.ok);
    if (!previous) return;
    try {
        const before = (await readVersion(previous.id)).result;
        const after = current.result;
        tracePlot(after.outputs, before.outputs);
        const delta = after.outputs.spike_count - before.outputs.spike_count;
        if (![before.outputs.spike_count, after.outputs.spike_count, before.inputs.applied_na,
            after.inputs.applied_na, before.inputs.duration_ms, after.inputs.duration_ms].every(Number.isFinite)) return;
        box.textContent = "与上一成功版本 " + previous.id.slice(0,8) + " 对照 · 实际电流 " +
            before.inputs.applied_na + " → " + after.inputs.applied_na + " nA，时长 " +
            before.inputs.duration_ms + " → " + after.inputs.duration_ms + " ms，放电 " +
            before.outputs.spike_count + " → " + after.outputs.spike_count + " 次（" +
            (delta > 0 ? "+" : "") + delta + "）。";
    } catch {
        box.textContent = "未能读取上一版本进行对照。";
    }
}

async function display(data, label) {
    snapshot = data;
    const {inputs, outputs} = data.result;
    byId("count").textContent = Number.isFinite(outputs.spike_count) ? outputs.spike_count : "未报告";
    byId("inputs").textContent = [
        ["请求电流", inputs.requested_na, "nA"], ["实际电流", inputs.applied_na, "nA"],
        ["时长", inputs.duration_ms, "ms"], ["步长", inputs.dt_ms, "ms"]
    ].filter(([,value]) => Number.isFinite(value)).map(row => row.join(" ")).join(" · ");
    plot(outputs.spike_times_ms, inputs.duration_ms);
    tracePlot(outputs);
    for (const [id, value] of Object.entries({params: inputs, outputs, manifest:data.manifest,
        source:data.code, model:data.model})) {
        const pre = byId(id);
        pre.parentElement.open = false;
        pre.textContent = typeof value === "string" ? value : JSON.stringify(value, null, 2);
    }
    byId("status").textContent = label + " · " + data.id.slice(0,8) + "（独立于当前草稿）";
    byId("result").hidden = false;
    await compare(data);
}

async function perform(message, action) {
    snapshot = null;
    byId("result").hidden = true;
    byId("error").textContent = "";
    byId("status").textContent = message;
    editor.readOnly = true;
    document.querySelectorAll("button, select").forEach(control => control.disabled = true);
    try {
        await action();
    } catch (error) {
        byId("status").textContent = "未取得本次结果";
        byId("error").textContent = error instanceof TypeError || error instanceof SyntaxError ?
            "连接异常，请从实验记录页重新进入并核对历史版本。" : error.message;
    } finally {
        if (template !== undefined) {
            historyList();
            editor.readOnly = false;
            document.querySelectorAll("button, select").forEach(control => control.disabled = false);
        }
    }
}

byId("run").onclick = () => perform("正在运行个人代码…", async () => {
    const data = await api("run", editor.value);
    versions.unshift({id:data.id, created_at:data.manifest.created_at, ok:true});
    await display(data, "已保存版本");
});
perform("正在加载…", async () => {
    const start = await api("start");
    byId("back").href = start.back;
    template = start.code;
    versions = start.versions;
    addDraft(template);
    byId("status").textContent = "运行草稿或打开历史版本，查看实际输入和放电时刻。";
});
