// 八个等间隔的偏好方向，共用相同的峰值和半高半宽。
export function direction(root) {
    root.innerHTML = `
        <div class="ex-plot">
            <svg viewBox="0 0 600 320" role="img" aria-label="金色指针表示刺激方向，青色半径和横条表示各神经元的平均放电率"></svg>
        </div>
        <div class="ex-copy">
            <h3>刺激落在两个偏好方向之间时，哪些神经元会响应？</h3>
            <label>刺激方向 θ <output></output>
                <input type="range" min="0" max="360" step="0.5" value="30" aria-label="刺激方向（度）">
            </label>
            <label>调谐半高半宽 w <output></output>
                <input type="range" min="15" max="120" step="1" value="60" aria-label="调谐半高半宽（度）">
            </label>
            <p class="ex-readout" aria-live="polite"></p>
            <p>把金色指针移到 22.5°，比较偏好 0° 和 45° 的两个神经元。再增大半宽，观察更远的神经元如何响应。</p>
            <details>
                <summary>如何读图和计算放电率？</summary>
                <p>每个神经元有一个偏好方向 φ，从正右方起逆时针计角，360° 与 0° 等价。青色线段的长度表示放电率，三圈依次为 20、40、60 Hz。横条显示同一组数据。</p>
                <p>圆周调谐模型采用 r = 60 × 2<sup>−(1 − cos(θ − φ)) / (1 − cos w)</sup> Hz，角度换成弧度后计算。刺激正对偏好方向时为 60 Hz，偏离 w 时降至 30 Hz。</p>
                <p>这里用八个理想神经元的平均放电率（每秒放电次数）演示群体编码。模型忽略自发放电、试次波动和神经元间的相互作用，不能据此判断真实群体的解码精度。</p>
            </details>
        </div>`;

    const svg = root.querySelector("svg");
    const [angle, width] = root.querySelectorAll("input");
    const [thetaOut, widthOut] = root.querySelectorAll("output");
    const summary = root.querySelector(".ex-readout");
    const rad = Math.PI / 180;
    const aqua = "#63e1cf";
    const gold = "#ffd080";
    const point = (phi, radius) => [
        146 + radius * Math.cos(phi * rad),
        174 - radius * Math.sin(phi * rad),
    ];
    const label = (x, y, value, anchor = "middle") =>
        `<text x="${x}" y="${y}" text-anchor="${anchor}">${value}</text>`;

    function draw() {
        const theta = Number(angle.value);
        const w = Number(width.value);
        thetaOut.value = `${theta}°`;
        widthOut.value = `${w}°`;
        const cells = Array.from({length: 8}, (_, i) => {
            const phi = i * 45;
            const distance = 1 - Math.cos((theta - phi) * rad);
            const rate = 60 * 2 ** (-distance / (1 - Math.cos(w * rad)));
            return {phi, rate};
        });
        const peak = Math.max(...cells.map(cell => cell.rate));
        root.datasetSnapshot = () => ({
            name: `方向调谐 · 刺激 ${theta}° · 半高半宽 ${w}°`,
            x: "偏好方向（°）", y: "平均放电率（Hz）",
            rows: cells.map(({phi, rate}) => [phi, rate]),
        });
        const best = cells.filter(cell => peak - cell.rate < 1e-9);
        const names = best.map(cell => `${cell.phi}°`).join("、");
        summary.textContent = `偏好 ${names} 的神经元响应最强，${best.length > 1 ? "均" : ""}为 ${peak.toFixed(1)} Hz。`;

        const [tx, ty] = point(theta, 102);
        svg.innerHTML = `
            <rect width="600" height="320" fill="#102f46"/>
            <g fill="#ebf6ff" font-size="16">
                ${label(146, 26, "偏好方向与群体响应")}
                ${label(446, 26, "平均放电率（Hz）")}
                ${[32, 64, 96].map(r =>
                    `<circle cx="146" cy="174" r="${r}" fill="none" stroke="#52758b"/>`
                ).join("")}
                ${cells.map(({phi, rate}, i) => {
                    const [x, y] = point(phi, rate * 1.6);
                    const [lx, ly] = point(phi, 119);
                    const row = 60 + i * 33;
                    return `
                        <line x1="146" y1="174" x2="${lx}" y2="${ly}" stroke="#52758b" stroke-dasharray="2 5"/>
                        <line x1="146" y1="174" x2="${x}" y2="${y}" stroke="${aqua}" stroke-width="7" stroke-linecap="round"/>
                        ${label(lx, ly + 6, phi + "°")}
                        ${label(343, row + 5, phi + "°", "end")}
                        <rect x="354" y="${row - 7}" width="174" height="14" rx="3" fill="#284c64"/>
                        <rect x="354" y="${row - 7}" width="${rate * 2.9}" height="14" rx="3" fill="${aqua}"/>
                        ${label(589, row + 5, rate < 0.05 ? "&lt;0.1" : rate.toFixed(1), "end")}`;
                }).join("")}
                <line x1="146" y1="174" x2="${tx}" y2="${ty}" stroke="${gold}" stroke-width="3"/>
                <circle cx="${tx}" cy="${ty}" r="5" fill="${gold}"/>
            </g>`;
    }
    angle.addEventListener("input", draw);
    width.addEventListener("input", draw);
    draw();
}
