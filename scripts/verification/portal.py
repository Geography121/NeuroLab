"""首页在键盘、窄屏、放大和外网不可用时的行为。"""
import time


def check_portal(call, read, shot, log, url):
    def wait_for(expr):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if read("!!(" + expr + ")"):
                return
            time.sleep(.1)
        raise RuntimeError("首页未满足条件 " + expr)

    def keyboard(key, number):
        for kind in ("rawKeyDown", "keyUp"):
            call("Input.dispatchKeyEvent", type=kind, key=key, code=key,
                 windowsVirtualKeyCode=number, nativeVirtualKeyCode=number)

    def evidence(name, action):
        wait_for("document.documentElement.scrollWidth <= innerWidth")
        log.append(dict(action=action, visible=read("""({
            width:innerWidth, scrollWidth:document.documentElement.scrollWidth,
            focus:document.activeElement.pathname, page:location.pathname,
            zoom:visualViewport.scale, reducedMotion:matchMedia('(prefers-reduced-motion:reduce)').matches
        })""")))
        shot(name)

    wait_for("document.readyState==='complete' && q('#resume-atlas')")
    call("Emulation.setEmulatedMedia", features=[dict(name="prefers-reduced-motion", value="reduce")])
    call("Network.enable")
    # 浏览器启动时已禁止解析外部域名，叠加阻止 HTTPS 请求。
    call("Network.setBlockedURLs", urls=["https://*"])
    try:
        call("Emulation.setDeviceMetricsOverride", width=320, height=850,
             deviceScaleFactor=1, mobile=False)
        for _ in range(24):
            keyboard("Tab", 9)
            if read("document.activeElement.id==='resume-atlas'"):
                break
        wait_for("q('#resume-atlas:focus-visible') && getComputedStyle(q('#resume-atlas')).outlineWidth==='3px'")
        wait_for("matchMedia('(prefers-reduced-motion:reduce)').matches && !q('.modules').getAnimations({subtree:true}).length")
        evidence("portal-narrow", "320 像素宽，减少动效，Tab 进入脑图谱入口")
        keyboard("Tab", 9)
        wait_for("q('#resume-scope:focus-visible')")
        call("Emulation.setDeviceMetricsOverride", width=720, height=500,
             deviceScaleFactor=2, mobile=False)
        wait_for("q('#resume-scope:focus-visible') && document.documentElement.scrollWidth<=innerWidth")
        evidence("portal-reflow", "双倍像素密度下以 720 像素布局核对重排")
        call("Emulation.setPageScaleFactor", pageScaleFactor=2)
        wait_for("visualViewport.scale >= 1.99")
        evidence("portal-zoom", "双倍捏合缩放，核对缩放比例及焦点对象")
        # 缩放中心可能远离原焦点。用键盘离开并返回，验证浏览器将入口带回可见区。
        keyboard("Tab", 9)
        for kind in ("rawKeyDown", "keyUp"):
            call("Input.dispatchKeyEvent", type=kind, key="Tab", code="Tab",
                 modifiers=8, windowsVirtualKeyCode=9)
        wait_for("""(()=>{const el=q('#resume-scope:focus-visible'), v=visualViewport;
            if(!el || v.scale<1.99) return false;
            const r=el.getBoundingClientRect();
            return r.left<v.offsetLeft+v.width && r.right>v.offsetLeft &&
                r.top<v.offsetTop+v.height && r.bottom>v.offsetTop})()""")
        evidence("portal-refocus", "双倍缩放下用 Shift+Tab 返回示波器入口，焦点与可视区相交")
        keyboard("Enter", 13)
        wait_for("location.pathname==='/lab/scope/' && q('#currents:enabled') && q('#markers circle')")
        evidence("portal-offline", "外网不可用，按 Enter 打开本地示波器")
    finally:
        call("Network.setBlockedURLs", urls=[])
        call("Emulation.setPageScaleFactor", pageScaleFactor=1)
        call("Emulation.clearDeviceMetricsOverride")
        call("Emulation.setEmulatedMedia", features=[])
        call("Page.navigate", url=url + "/")
