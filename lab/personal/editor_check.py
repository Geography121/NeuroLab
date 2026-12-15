"""只读检查独立编辑器，使用本次新建的草稿和浏览器配置。"""
import base64
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from . import BASE, ROOT, digest
from .probe import probe

sys.path.insert(0, str(ROOT / "scripts/verification"))
import verify


def check(root, url, token):
    original = digest(root / "draft/notebook.py")

    def observe(ws, origin, proof, log, mode, port):
        seq = 0

        def call(method, **params):
            nonlocal seq
            seq += 1
            ws.send(json.dumps(dict(id=seq, method=method, params=params)))
            while True:
                msg = json.loads(ws.recv(timeout=12))
                if msg.get("id") == seq:
                    return msg["result"]

        def inspect():
            result = call("Runtime.evaluate", expression="""(()=>{
                if(location.search || !document.body)return null
                const editors = [...document.querySelectorAll('.cm-content[contenteditable=true]')]
                const cell = editors.find(e=>e.innerText.includes('applied_na = requested_na'))
                if (cell) cell.scrollIntoView({block:'center',behavior:'instant'})
                return {count:editors.length, transform:!!cell,
                    output:document.body.innerText.includes('63 次放电'),
                    notebook:document.body.innerText.includes('个人 LIF 副本')}
            })()""", returnByValue=True)
            return result["result"].get("value")

        reconnected = False

        def ready():
            nonlocal reconnected
            state = inspect()
            if not reconnected and state and not state["count"]:
                result = call("Runtime.evaluate", expression="""(()=>{
                    const button = [...document.querySelectorAll('button,a,span')].find(
                        e=>e.innerText?.trim()==='Click to connect')
                    if(!button)return null
                    const rect = button.getBoundingClientRect()
                    return {x:rect.x+rect.width/2,y:rect.y+rect.height/2}
                })()""", returnByValue=True)
                pos = result["result"].get("value")
                if pos:
                    for kind in ("mousePressed", "mouseReleased"):
                        call("Input.dispatchMouseEvent", type=kind, button="left", clickCount=1, **pos)
                    reconnected = True
            return state and state["transform"] and state["notebook"]

        call("Page.enable")
        call("Page.navigate", url=origin + "/?access_token=" + token)
        try:
            verify.until(ready, "未确认可编辑的输入变换单元格")
        finally:
            state = inspect()
            if state:
                print(state)
                with (root / "editor-ui.json").open("x", encoding="utf8") as f:
                    json.dump(state, f)
                image = call("Page.captureScreenshot", format="png")
                with (root / "editor.png").open("xb") as f:
                    f.write(base64.b64decode(image["data"]))

    temp = Path(tempfile.mkdtemp(dir=BASE, prefix="tmp-"))
    previous = verify.drive
    try:
        verify.drive = observe
        verify.browser(temp, root, url, [], dict(os.environ, TEMP=str(temp), TMP=str(temp)), None)
    finally:
        verify.drive = previous
        verify.require(temp.resolve() == temp and temp.parent == BASE and temp.name.startswith("tmp-"), "拒绝清理")
        shutil.rmtree(temp)
    verify.require(original == digest(root / "draft/notebook.py"), "草稿已发生变化")


if __name__ == "__main__":
    probe(check)
