// 每组先生成完整随机游走，调阈值时只改变读取的终点。
const steps = 80;
const trials = 200;
const shown = 12;

function sample(group) {
    let seed = Math.imul(group, 2654435761) >>> 0;
    return Array.from({ length: trials }, () => {
        const path = [0];
        for (let i = 0; i < steps; i++) {
            seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
            path.push(path[i] + (seed / 4294967296 < 0.56 ? 1 : -1));
        }
        return path;
    });
}

export function decision(root) {
    let group = 1;
    let paths = sample(group);
    const x = t => 58 + 6 * t;
    const y = v => 157 - 7 * v;
    root.innerHTML = `
        <div class="ex-plot">
            <svg viewBox="0 0 600 320" width="100%" role="img" font-size="16" fill="#d8eaf2"
                 aria-label="前十二次试验的累积证据，轨迹在首次触及上界或下界时停止">
                <rect width="600" height="320" fill="#102f46"/>
                <text x="18" y="26">累积证据 · 前 ${shown} 次</text>
                <text x="324" y="26" fill="#63e1cf">● 对</text>
                <text x="410" y="26" fill="#ffd080">● 错</text>
                <text x="492" y="26">○ 未决</text>
                ${[0, 20, 40, 60, 80].map(t => `
                    <line x1="${x(t)}" x2="${x(t)}" y1="39" y2="276" stroke="#305068"/>
                    <text x="${x(t)}" y="304" text-anchor="middle">${t}</text>
                `).join("")}
                <text x="566" y="304">步</text>
                <line x1="58" x2="538" y1="157" y2="157" stroke="#59798d"/>
                <g></g>
            </svg>
        </div>
        <div class="ex-copy">
            <h3>多看几眼，判断会更准吗？</h3>
            <label>决策阈值 <span></span>
                <input type="range" aria-label="决策阈值" min="2" max="16" step="1" value="6">
            </label>
            <output aria-live="polite"></output>
            <p>光点整体向右移动。证据碰到上界就选右，碰到下界就选左。调高阈值，看看哪些误判被纠正，哪些试验到第 80 步还没做出选择。</p>
            <button type="button">换一组样本</button>
            <details>
                <summary>证据怎样累积？</summary>
                <p>用随机游走模拟二选一。起点 S₀ = 0，每步 Sₜ = Sₜ₋₁ + eₜ。假设每步独立，有 56% 的概率得到 +1（支持右），其余为 −1（支持左）。</p>
                <p>阈值为 a，首次满足 |Sₜ| ≥ a 的步数就是决策时间。步数只表示采样次数，忽略感觉和动作延迟。正确率和平均步数只统计已决试验，未决单列。</p>
                <p>每组 ${trials} 次模拟，组号固定随机种子。调阈值会重放同一批证据。高阈值通常让判断更慢、更准，但样本波动和截止时间会影响结果。</p>
            </details>
        </div>`;

    const slider = root.querySelector("input");
    function update() {
        const a = slider.valueAsNumber;
        const stops = paths.map(path => path.findIndex(v => Math.abs(v) >= a));
        let correct = 0, decided = 0, total = 0;
        stops.forEach((t, i) => {
            if (t < 0) return;
            decided++;
            total += t;
            if (paths[i][t] > 0) correct++;
        });

        const bounds = [a, -a].map(v => `
            <g transform="translate(0 ${y(v)})" color="${v > 0 ? "#63e1cf" : "#ffd080"}" fill="currentColor">
                <text x="46" y="5" text-anchor="end">${v > 0 ? "+" : ""}${v}</text>
                <line x1="58" x2="538" stroke="currentColor" stroke-dasharray="6 5"/>
                <text x="560" y="5">${v > 0 ? "右" : "左"}</text>
            </g>`).join("");
        const lines = [], dots = [];
        paths.slice(0, shown).forEach((path, i) => {
            const pending = stops[i] < 0;
            const end = pending ? steps : stops[i];
            if (i === 0) {
                root.datasetSnapshot = () => ({
                    name: `累积证据 · 第 ${group} 组第 1 次 · 阈值 ±${a} · ${pending ? "未决" : "已决"}`,
                    x: "时间（步）", y: "累积证据（无量纲）",
                    rows: path.slice(0, end + 1).map((v, t) => [t, v]),
                });
            }
            const color = pending ? "#d8eaf2" : path[end] > 0 ? "#63e1cf" : "#ffd080";
            const points = path.slice(0, end + 1).map((v, t) => `${x(t)},${y(v)}`).join(" ");
            lines.push(`<polyline points="${points}" stroke="${color}" fill="none" stroke-width="2" opacity=".58"/>`);
            dots.push(`<circle cx="${x(end)}" cy="${y(path[end])}" r="4" stroke="${color}" fill="${pending ? "#102f46" : color}"/>`);
        });
        root.querySelector("svg > g").innerHTML = bounds + lines.join("") + dots.join("");
        root.querySelector("label span").textContent = `±${a}`;
        const rate = decided ? (100 * correct / decided).toFixed(1) + "%" : "—";
        const mean = decided ? (total / decided).toFixed(1) + " 步" : "—";
        root.querySelector("output").innerHTML =
            `第 ${group} 组 · 已决 ${decided} / ${trials} · 未决 ${trials - decided}<br>已决正确率 ${rate} · 平均 ${mean}`;
    }
    slider.addEventListener("input", update);
    root.querySelector("button").addEventListener("click", () => {
        paths = sample(++group);
        update();
    });
    update();
}
