// 同一线索重复出现，每轮只学习一次即时奖励。
export function reward(root) {
    const windowSize = 12;
    const x = i => 58 + i * 43;
    const y = value => 142 - 92 * value;
    root.innerHTML = `
        <div class="ex-plot">
            <svg viewBox="0 0 600 320" width="100%" role="img"
                 aria-label="每轮更新后的奖励预测和本轮的预测误差" font-size="17" fill="#d8eaf2">
                <rect width="600" height="320" fill="#102f46"/>
                <text x="20" y="28" fill="#63e1cf">更新后的预测 V</text>
                <text x="580" y="28" text-anchor="end">初始预测为 0</text>
                <text x="20" y="177" fill="#ffd080">预测误差 δ</text>
                <text x="580" y="177" text-anchor="end">正值向上 · 负值向下</text>
                ${[[50, "1"], [96, "0.5"], [142, "0"], [194, "+1"], [237, "0"], [280, "−1"]]
                    .map(([row, tick]) => `
                        <text x="44" y="${row + 5}" text-anchor="end">${tick}</text>
                        <line x1="58" x2="574" y1="${row}" y2="${row}" stroke="${tick === "0" ? "#8eaebe" : "#305068"}"/>
                    `).join("")}
                <text x="44" y="308" text-anchor="end">轮次</text>
                <g data-history></g>
            </svg>
        </div>
        <div class="ex-copy">
            <h3>奖励越来越可预测时，突然落空会怎样？</h3>
            <p>先连续给 4 次奖励，看看金色柱子怎样变化。接着省略一次奖励，观察误差的方向。</p>
            <label>学习率 α <span></span>
                <input type="range" aria-label="学习率" min="0" max="1" step="0.05" value="0.5">
            </label>
            <div>
                <button type="button" data-give>给予奖励</button>
                <button type="button" data-omit>省略奖励</button>
                <button type="button" data-reset>重置</button>
            </div>
            <output aria-live="polite"></output>
            <details>
                <summary>预测误差怎样改变下一轮预测？</summary>
                <p>每轮出现同一个线索。给予奖励时 r = 1，省略时 r = 0。用结果减去本轮开始时的预测，得到 δ = r − V。正值表示结果比预期好，负值表示比预期差。</p>
                <p>下一轮预测 V′ = V + α × δ。学习率只影响之后的更新。α = 0 时预测不变，α = 1 时预测完全跟随最近一次结果。</p>
                <p>图中显示最近 12 轮，最左点是这段记录开始前的预测。这是强化学习的单步模型，只考虑即时奖励，误差值不代表实测的多巴胺浓度。</p>
            </details>
        </div>`;

    const slider = root.querySelector("input");
    const output = root.querySelector("output");
    const history = [];
    let trial = 0;
    let prediction = 0;

    function draw() {
        const first = trial - history.length;
        const values = [history[0]?.before ?? 0, ...history.map(item => item.after)];
        root.datasetSnapshot = () => {
            if (values.length < 2) throw new Error("请先给予或省略一次奖励，再导出预测历史。");
            return {
                name: `奖励预测 · 第 ${first}–${trial} 轮 · 当前学习率 ${slider.value}`,
                x: "试验轮次（轮）", y: "奖励预测（无量纲）",
                rows: values.map((value, i) => [first + i, value]),
            };
        };
        const points = values.map((v, i) => `${x(i)},${y(v)}`);
        root.querySelector("[data-history]").innerHTML = `
            <polyline points="${points.join(" ")}" stroke="#63e1cf" stroke-width="3" fill="none"/>
            ${values.map((v, i) => `<circle cx="${x(i)}" cy="${y(v)}" r="5" fill="#63e1cf"/>`).join("")}
            ${history.map(({ error }, i) => `
                <rect x="${x(i + 1) - 10}" y="${237 - Math.max(error, 0) * 43}" width="20"
                      height="${Math.abs(error) * 43}" fill="${error < 0 ? "#ff9989" : "#ffd080"}"/>
            `).join("")}
            ${Array.from({ length: windowSize / 2 + 1 }, (_, i) =>
                `<text x="${x(2 * i)}" y="308" text-anchor="middle">${first + 2 * i}</text>`).join("")}
            ${trial ? "" : '<text x="316" y="102" text-anchor="middle">点击「给予奖励」开始第一轮</text>'}`;
    }

    function step(result) {
        const before = prediction;
        const error = result - before;
        prediction += slider.valueAsNumber * error;
        history.push({ before, error, after: prediction });
        if (history.length > windowSize) history.shift();
        trial++;
        let signed = error.toFixed(3);
        if (error > 0) signed = "+" + signed;
        if (error !== 0 && Math.abs(error) < 0.001) {
            signed = error > 0 ? "介于 0 和 +0.001 之间" : "介于 −0.001 和 0 之间";
        }
        output.textContent = `第 ${trial} 轮 · 奖励 ${result} · 误差 ${signed} · 预测 ${before.toFixed(3)} → ${prediction.toFixed(3)}`;
        draw();
    }

    function updateRate() {
        root.querySelector("label span").textContent = slider.valueAsNumber.toFixed(2);
    }
    function reset() {
        history.length = 0;
        trial = prediction = 0;
        slider.value = slider.defaultValue;
        updateRate();
        output.textContent = "第 0 轮 · 初始预测 0.000";
        draw();
    }
    slider.addEventListener("input", updateRate);
    root.querySelector("[data-give]").addEventListener("click", () => step(1));
    root.querySelector("[data-omit]").addEventListener("click", () => step(0));
    root.querySelector("[data-reset]").addEventListener("click", reset);
    reset();
}
