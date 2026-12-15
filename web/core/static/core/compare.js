(() => {
  const rows = JSON.parse(document.querySelector("#spikes").textContent);
  const panel = document.querySelector("#raster");
  const slider = panel.querySelector("input");
  const canvas = panel.querySelector("canvas");
  const ctx = canvas.getContext("2d");
  const durations = rows.map(row => row.duration);
  panel.hidden = false;

  function draw() {
    const width = canvas.clientWidth;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = width * ratio;
    canvas.height = 120 * ratio;
    ctx.scale(ratio, ratio);
    const end = Number(slider.value);
    const x = t => 5 + (width - 10) * t / slider.max;
    ctx.font = "13px system-ui";
    const counts = rows.map(({times, duration}, i) => {
      const y = 8 + i * 45;
      const stop = x(Math.min(duration, slider.max));
      ctx.fillStyle = "#294259";
      ctx.fillRect(5, y, stop - 5, 36);
      ctx.strokeStyle = "#496079";
      ctx.beginPath();
      for (let p = stop; p < width - 5; p += 7) {
        ctx.moveTo(p, y + 36);
        ctx.lineTo(p + 7, y);
      }
      ctx.stroke();
      ctx.fillStyle = i ? "#61ebcb" : "#7dc6ff";
      for (const time of times) {
        if (time > slider.max) break;
        ctx.globalAlpha = time <= end ? 1 : 0.25;
        ctx.fillRect(x(time) - 1, y + 4, 2, 28);
      }
      ctx.globalAlpha = 1;
      return "AB"[i] + " " + times.filter(t => t <= end).length + " 次" +
        (end > duration ? "（已结束）" : "");
    });
    ctx.fillStyle = "#ffcf76";
    ctx.fillRect(x(end) - 1, 3, 2, 92);
    ctx.fillStyle = "white";
    ctx.fillText("0 ms", 5, 112);
    ctx.textAlign = "right";
    ctx.fillText(slider.max + " ms", width - 5, 112);
    panel.querySelector("#tally").textContent =
      "截至 " + Number(end.toFixed(3)) + " ms　" + counts.join("　");
  }

  function show(limit) {
    slider.max = limit;
    slider.value = limit;
    draw();
  }
  panel.querySelector("#common-window").onclick = () => show(Math.min(...durations));
  panel.querySelector("#full-window").onclick = () => show(Math.max(...durations));
  slider.oninput = draw;
  show(Math.max(...durations));
  new ResizeObserver(draw).observe(canvas);
})();
