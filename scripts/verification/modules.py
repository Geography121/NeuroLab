"""在隔离空库验证切片定位、跨库搜索和来源入口，不点击同步。"""
import json


def check_modules(call, read, step, url, until):
    call("Page.navigate", url=url + "/")
    home = "location.pathname==='/' && q('#resume-atlas') && q('a.index') && q('a.references')"
    step(None, home, "modules-01-home")
    # 不能把空白画布、文字和十字线当作切片。要求各视图有足量非透明灰阶像素。
    planes = """['axial','coronal','sagittal'].every(id=>{
      const c=q('#'+id), data=c.getContext('2d').getImageData(0,0,c.width,c.height).data
      const levels=new Set()
      for(let i=0;i<data.length;i+=64) {
        if(data[i+3] && data[i]===data[i+1] && data[i]===data[i+2]) levels.add(data[i])
      }
      return levels.size>20
    })"""
    ready = "q('#x:enabled') && q('#xyz').textContent.includes('MNI') && " + planes
    pons = ("q('#landmark').innerText.includes('脑桥') && q('#cross').checked && "
            r"q('#xyz').textContent.replace(/\s+/g,' ')==='MNI X 0 Y -26 Z -32 mm' && " + planes)
    step("#resume-atlas", ready, "modules-02-atlas")
    step('.landmarks a[href="#pons"]', pons, "modules-03-pons")
    # 滑块中点恰好是正中切面，按一次方向键移动到右侧一毫米。
    step("#x", "q('#x:focus')", "modules-04-slider")
    for kind in ("rawKeyDown", "keyUp"):
        call("Input.dispatchKeyEvent", type=kind, key="ArrowRight", code="ArrowRight",
             windowsVirtualKeyCode=39, nativeVirtualKeyCode=39)
    step(None, "q('#x').value!=='0' && !q('#xyz').textContent.includes('X 0') && " + planes,
         "modules-05-offset")
    step("#cross", "!q('#cross').checked", "modules-06-hide-cross")
    step("#returnPoint", pons, "modules-07-restored")

    def search(page, term=""):
        expected = json.dumps(term, ensure_ascii=False)
        return (f"location.pathname==='/{page}/' && q('.search-form input[name=q]').value==={expected} "
                f"&& (new URL(location.href).searchParams.get('q') || '')==={expected}")

    step('.nav-item[href="/notes/"]', search("notes"), "modules-08-nav-notes")
    step('.nav-item[href="/atlas/"]', ready, "modules-09-nav-atlas")
    step("#notebook summary", "q('#notebook').open", "modules-10-guide")
    step('button[data-place="pons"]', "q('#enter').hash==='#pons' && q('#enter').innerText.includes('脑桥')",
         "modules-11-guide-pons")
    step("#enter", "!q('#notebook').open && " + pons, "modules-12-guide-slice")
    step("a.brand-name", home, "modules-13-home")
    step("a.index", search("notes"), "modules-14-notes")
    step(".search-form input[name=q]", "q('.search-form input:focus')", "modules-15-search")
    call("Input.insertText", text="动作电位")
    until(lambda: read("q('.search-form input').value==='动作电位'"), "笔记搜索框未收到关键词")
    step(".search-form button[type=submit]", search("notes", "动作电位"), "modules-16-results")
    step('.hint a[href^="/papers/?q="]', search("papers", "动作电位"), "modules-17-papers")
    step('.hint a[href^="/notes/?q="]', search("notes", "动作电位"), "modules-18-return")
    step('.search-form a[href="/notes/"]', search("notes"), "modules-19-clear")
    step('.nav-item[href="/papers/"]', search("papers"), "modules-20-nav-papers")
    step("a.brand-name", home, "modules-21-home")
    step("a.references", search("papers"), "modules-22-library")
    scope = "q('#currents:enabled') && q('.related-reading')"
    step('.nav-item[href="/lab/scope/"]', scope, "modules-23-scope")
    step('.related-reading a[href^="/notes/?q="]', search("notes", "动作电位"), "modules-24-model-notes")
    step('.nav-item[href="/lab/scope/"]', scope, "modules-25-scope")
    step('.related-reading a[href^="/papers/?q="]', search("papers", "integrate-and-fire"),
         "modules-26-model-papers")
    step('.search-form a[href="/papers/"]', search("papers"), "modules-27-clear-papers")
