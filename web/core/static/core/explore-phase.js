// 把八个初相位从同一点等距展开到完整圆周。
export function phase(root) {
    const count = 8;
    const tau = 2 * Math.PI;
    const rows = Array.from({ length: count }, (_, i) => 48 + i * 20);
    const ticks = [0, 50, 100, 150, 200];
    root.innerHTML = `
        <div class="ex-plot">
            <svg viewBox="0 0 600 320" width="100%" role="img"
                 aria-label="八条十赫兹正弦波与它们的逐时刻平均波" font-size="16" fill="#d8eaf2">
                <rect width="600" height="320" fill="#102f46"/>
                <text x="20" y="26" fill="#63e1cf">单条节律 × 8</text>
                <text x="580" y="26" text-anchor="end">10 Hz · 振幅 1</text>
                ${ticks.map(t => `
                    <line x1="${70 + 2.4*t}" x2="${70 + 2.4*t}" y1="36" y2="282" stroke="#305068"/>
                    <text x="${70 + 2.4*t}" y="306" text-anchor="middle">${t}</text>
                `).join("")}
                <text x="582" y="306" text-anchor="middle">ms</text>
                ${rows.map((y, i) => `
                    <text x="46" y="${y + 5}" text-anchor="end">${i + 1}</text>
                    <line x1="70" x2="550" y1="${y}" y2="${y}" stroke="#305068"/>
                    <path fill="none" stroke="#63e1cf" stroke-width="2"/>
                `).join("")}
                <text x="16" y="222" fill="#ffd080">平均</text>
                ${[1, 0, -1].map(v => `
                    <line x1="70" x2="550" y1="${248 - 30*v}" y2="${248 - 30*v}" stroke="#456479" stroke-dasharray="5 5"/>
                    <text x="60" y="${253 - 30*v}" text-anchor="end">${v}</text>
                `).join("")}
                <path fill="none" stroke="#ffd080" stroke-width="3"/>
            </svg>
        </div>
        <div class="ex-copy">
            <h3>每条节律都一样强，为什么平均波会消失？</h3>
            <label>相位分散程度 <span></span>
                <input type="range" aria-label="相位分散程度" min="0" max="100" step="1" value="55">
            </label>
            <output aria-live="polite"></output>
            <p>把滑块从 0% 拉到 100%。青色波的波峰逐渐错开，波峰与波谷相互抵消，金色平均波会变成直线。</p>
            <details>
                <summary>相位一致性怎么算？</summary>
                <p>每条波为 sin(2π × 10t + φₖ)，t 用秒，横轴用毫秒。振幅为 1（任意单位），平均波按下方刻度放大显示。</p>
                <p>滑块百分比换成小数 s，初相位 φₖ = 2πks/8 弧度，k 从 0 到 7。分散程度为 100% 时，相邻相位相差 45°。</p>
                <p>相位一致性 R = √[(Σ cos φₖ)² + (Σ sin φₖ)²] / 8，无量纲。R 为 1 表示同相，为 0 表示相位向量相互抵消。这里各波同频且等幅，平均波的振幅恰好等于 R。</p>
                <p>这是固定相位差的合成信号。R 描述同一时刻的相位集中程度，无法据此推断神经元之间是否存在耦合。</p>
            </details>
        </div>`;

    const slider = root.querySelector("input");
    const paths = root.querySelectorAll("path");
    function drawWave(path, center, scale, sine, cosine, samples) {
        const points = [];
        for (let ms = 0; ms <= 200; ms++) {
            const angle = tau * ms / 100;
            const value = sine * Math.sin(angle) + cosine * Math.cos(angle);
            samples?.push(value);
            points.push(`${(70 + 2.4 * ms).toFixed(1)},${(center - scale * value).toFixed(2)}`);
        }
        path.setAttribute("d", "M" + points.join(" L"));
    }
    function update() {
        const spread = slider.valueAsNumber / 100;
        let x = 0, y = 0;
        rows.forEach((center, i) => {
            const angle = tau * i * spread / count;
            const c = Math.cos(angle), s = Math.sin(angle);
            x += c / count;
            y += s / count;
            drawWave(paths[i], center, 8, c, s);
        });
        const mean = [];
        drawWave(paths[count], 248, 30, x, y, mean);
        root.datasetSnapshot = () => ({
            name: `节律平均波 · 10 Hz · 相位分散 ${slider.value}%`,
            x: "时间（ms）", y: "平均波幅值（无量纲）",
            rows: mean.map((value, ms) => [ms, value]),
        });
        slider.setAttribute("aria-valuetext", slider.value + "%");
        root.querySelector("label span").textContent = slider.value + "%";
        root.querySelector("output").textContent = "相位一致性 R = " + Math.hypot(x, y).toFixed(3);
    }
    slider.addEventListener("input", update);
    update();
}
