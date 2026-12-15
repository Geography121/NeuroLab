"""用键盘编辑个人副本，停服后重新打开，再独立核对源码和数值。"""
import json
import sys

from verify import ROOT, require


def exercise(call, read, step, proof):
    sys.path.insert(0, str(ROOT))
    from lab.personal import LAB, digest
    from lab.personal.studio import Studio
    studio = Studio(proof / "studio")
    locked = [LAB / "sim/lif.py", LAB / "personal/notebook.py", LAB / "apps/lif_app.py"]
    before = list(map(digest, locked))
    ready = """q('#code')?.value.includes('applied_na = requested_na') && q('#run:enabled')"""
    def result(count, total):
        return (f"q('#run:enabled') && q('#result')?.checkVisibility() && q('#count').textContent==='{count}' && "
                f"document.querySelectorAll('#history button').length==={total}")

    def append(value, name):
        step("#locate", "document.activeElement===q('#code')", name)
        call("Input.insertText", text=value)
        require(read("q('#code').value.includes(" + json.dumps("    applied_na = requested_na" + value)
                     + ")"), "未编辑到输入变换行")

    step(None, "q('#personal-lab')", "01-home")
    step('#personal-lab', "q('#studio-start') && location.hash==='#personal'", "02-lab")
    step("#studio-start", ready, "03-studio")
    step("#run", result(63, 1), "04-base")
    first, = studio.list_versions()
    base = studio.read(first["id"])
    require(base["result"]["outputs"]["spike_count"] == 63, "基线输出不符")
    append(" * 0.8", "05-locate")
    step("#run", result(33, 2), "06-edited")
    second, old = studio.list_versions()
    changed = studio.read(second["id"])
    require(read("q('#compare').innerText.includes('63 → 33') && q('#legend').innerText.includes('上一成功版本')"),
            "未显示对应的上一次结果")
    step("#span", "q('#cursor').max==='10000' && q('#sample').innerText.includes('500.00 ms')", "06a-full")
    step("#cursor", "document.activeElement.id==='cursor'", "06b-cursor")
    for kind in ("rawKeyDown", "keyUp"):
        call("Input.dispatchKeyEvent", type=kind, key="ArrowRight", code="ArrowRight", windowsVirtualKeyCode=39)
    index = int(read("q('#cursor').value"))
    expected = changed["result"]["outputs"]
    text = read("q('#sample').textContent")
    require(f"{expected['t_ms'][index]:.2f} ms" in text and f"{expected['v_mv'][index]:.3f} mV" in text,
            "显示值与对应轨迹不一致")
    step("#span", "q('#cursor').max==='1000' && q('#sample').innerText.includes('50.00 ms')", "06c-short")
    require(old == first and changed["code"] == base["code"].replace(
        "    applied_na = requested_na\n", "    applied_na = requested_na * 0.8\n")
        and changed["result"]["inputs"]["applied_na"] == 0.4
        and changed["result"]["outputs"]["spike_count"] == 33, "归档源码与变换输出不一致")
    step("#locate", "document.activeElement===q('#code')", "07-locate")
    call("Input.insertText", text=" / 0")
    step("#run", "q('#run:enabled') && q('#error')?.innerText.includes('除零') && q('#error').checkVisibility()", "08-error")
    require(studio.list_versions() == [second, first], "错误版本意外发布")
    step("#back", "q('#studio-stop')", "09-back")
    step("#studio-stop", "q('#studio-start') && !q('#studio-stop')", "10-stop")
    step("#studio-start", ready + " && document.querySelectorAll('#history button').length===2", "11-restart")
    step("#history button", result(33, 2), "12-open")
    step("#restore", "q('#code').value.includes('    applied_na = requested_na * 0.8')", "13-restore")
    step("#run", result(33, 3), "14-replay")
    call("Emulation.setDeviceMetricsOverride", width=360, height=810, deviceScaleFactor=1, mobile=False)
    step(None, "document.documentElement.scrollWidth<=innerWidth", "14a-narrow")
    call("Emulation.clearDeviceMetricsOverride")
    replay, _, _ = studio.list_versions()
    restored = studio.read(replay["id"])
    require(restored["result"] == changed["result"] and restored["code"] == changed["code"]
            and restored["model"] == changed["model"] and studio.read(first["id"]) == base
            and studio.read(second["id"]) == changed and before == list(map(digest, locked)), "重跑或原件异常")
    step("#back", "q('#studio-stop')", "15-return")
    step("#studio-stop", "q('#studio-start') && !q('#studio-stop')", "16-closed")
    with (proof / "personal.json").open("x", encoding="utf8") as out:
        json.dump([dict(id=v["id"], inputs=v["result"]["inputs"], count=v["result"]["outputs"]["spike_count"],
                        hashes=v["manifest"]["sha256"]) for v in (base, changed, restored)], out, indent=2)
