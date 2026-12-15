"""同一浏览器内让父子问题各保留一个快照，先保存子问题，再保存父问题。"""
import json

from journey import explore


QUESTION = "q('#question-experiment input[name=question]')"
LINK = 'section[aria-label="关联实验"] a'


def snapshot(send, inspect, click, name, duration, key, code):
    click("#default-experiment", "q('#run') && q('#result').innerText.includes('33.64 Hz')", name + "-open")
    click("select[name=duration_ms]", "document.activeElement.name==='duration_ms'", name + "-duration")
    keys = [(key, code)] + ([("ArrowDown", 40)] if key == "Home" else [])
    for label, number in keys + [("Enter", 13)]:
        for event in ("rawKeyDown", "keyUp"):
            send("Input.dispatchKeyEvent", type=event, key=label, code=label, windowsVirtualKeyCode=number)
    click("#run", f"q('#result')?.dataset.snapshot && q('#result-title').innerText.includes('{duration} ms') && q('#save')",
          name + "-snapshot")
    return inspect("q('#result').dataset.snapshot")


def linked(topic, key):
    return (f"{QUESTION}?.value==='{topic}' && document.querySelectorAll('{LINK}').length===1"
            f" && q('{LINK}').pathname==='/lab/trial/{key}/'")


def publish(click, name, topic, key):
    click("#save", f"q('#detail')?.pathname==='/lab/trial/{key}/'", name + "-save")
    click("#detail", f"location.pathname==='/lab/trial/{key}/' && q('#link-question')?.value==='{topic}'",
          name + "-suggestion")
    click("#link-form button", linked(topic, key), name + "-linked")


def exercise(call, read, step, url, proof, until, duplicate):
    explore(call, read, step, url, proof, until)
    parent = read(QUESTION + ".value")

    def branches(send, inspect, click):
        send("Page.bringToFront")
        click(None, f"{QUESTION}?.value==='{parent}'", "15-copy")
        click(".question-tree details > div a", "q('.question-view h1')?.innerText==='怎样排除观察窗太短？'", "16-child")
        child = inspect(QUESTION + ".value")
        if not child or child == parent:
            raise RuntimeError("未进入独立的子问题")
        call("Page.bringToFront")
        first = snapshot(call, read, step, "17-parent", 20, "Home", 36)
        send("Page.bringToFront")
        second = snapshot(send, inspect, click, "18-child", 2000, "End", 35)
        if first == second or list((proof / "trial").glob("*/run.json")):
            raise RuntimeError("两次快照编号重复或提前生成原件")
        publish(click, "19-child", child, second)
        call("Page.bringToFront")
        publish(step, "20-parent", parent, first)
        # 从父级重新进入子问题，排除后一次确认改写前一次归属。
        step(".question-tree details > div a", linked(child, second), "21-revisit-child")
        step(".question-view nav a", linked(parent, first), "22-revisit-parent")
        records = {}
        for path in (proof / "trial").glob("*/run.json"):
            data = json.loads(path.read_text(encoding="utf8"))
            if data["run_id"] != path.parent.name:
                raise RuntimeError("运行编号与原件目录不一致")
            records[path.parent.name] = data["simulation"]["duration_ms"]
        if records != {first: 20, second: 2000}:
            raise RuntimeError("隔离目录中的原件与两个标签的快照不一致")

    duplicate(branches)
