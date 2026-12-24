"""Exercise DSH's own appearance controls on the disposable product desktop."""
import json
import re
import time


MODE = {"system": "0", "light": "1", "dark": "2"}
LABEL = {"system": "跟随系统", "light": "浅色", "dark": "深色"}
MEDIA = "matchMedia('(prefers-color-scheme: dark)').matches"
PANEL = """[document.documentElement.dataset.dsThemeSource,
    document.documentElement.style.colorScheme,
    document.body.hasAttribute('data-ds-dark-theme')]"""
SELECT = """(function find(root) {
    const select = root.querySelector('#colorSchemeModeSelect');
    if (select) return select;
    for (const child of root.querySelectorAll('*')) if (child.shadowRoot) {
        const found = find(child.shadowRoot);
        if (found) return found;
    }
})(document)"""


def welcome(t):
    return t.wait_for(lambda: next((x for x in t.targets()
        if x.get("url") == (t.app / "assets/welcome.html").as_uri()), None), 10)


def open_settings(t, panel):
    t.click_control(panel, "document.querySelector('[aria-label=账号菜单]')")
    t.click_control(panel, """[...document.querySelectorAll('[role=menuitem],button')]
        .find(b=>b.getClientRects().length && b.innerText.trim().startsWith('设置'))""")


def close_settings(t, panel):
    t.click_control(panel, """[...document.querySelectorAll('button')]
        .find(b=>b.getClientRects().length && b.innerText.trim()==='关闭')""")
    t.wait_for(lambda: "modal=0" in t.command({"command": "overlay", "query": True})["geometry"], 8)


def verify(t, panel):
    page = welcome(t)
    checks = t.report["checks"]
    system_dark = t.evaluate(page, MEDIA)
    system = "dark" if system_dark else "light"
    assert t.evaluate(panel, PANEL) == ["system", system, system_dark]
    checks["theme_before_login"] = True
    page_ws = page["webSocketDebuggerUrl"]
    tab_id = t.rpc(page_ws, "Target.createTarget", {"url": "chrome://settings/appearance"})["targetId"]
    settings = t.wait_for(lambda: next((x for x in t.targets() if x["id"] == tab_id), None), 8)

    def native():
        return t.evaluate(settings, SELECT + "?.value")

    def change_native(mode):
        t.evaluate(settings, """(() => {
            const select = %s;
            select.value = %s;
            select.dispatchEvent(new Event('change', {bubbles: true}));
        })()""" % (SELECT, json.dumps(MODE[mode])))

    def choose(mode, popup=None):
        label = json.dumps(LABEL[mode])
        button = """[...document.querySelectorAll('button[aria-pressed]')]
            .find(b=>b.innerText.trim()===%s)""" % label
        t.click_control(panel, button)
        expected = system if mode == "system" else mode
        dark = expected == "dark"
        t.wait_for(lambda: t.evaluate(panel, PANEL) == [mode, expected, dark], 8)
        t.wait_for(lambda: native() == MODE[mode], 8)
        t.wait_for(lambda: t.evaluate(page, MEDIA) == dark and t.evaluate(settings, MEDIA) == dark, 8)
        if popup:
            t.wait_for(lambda: t.evaluate(popup, "document.documentElement.style.colorScheme") == expected, 5)
        checks["theme_" + mode + ("_with_workspace" if popup else "")] = True

    t.wait_for(lambda: native() == MODE["system"], 12)
    open_settings(t, panel)
    choose("dark")
    t.screenshot(panel, "theme-dark.png")
    t.screenshot(settings, "theme-browser-dark.png")
    # A setting made in Chromium must never be written back to the plugin.
    change_native("light")
    t.wait_for(lambda: native() == MODE["dark"], 5)
    assert t.evaluate(panel, PANEL) == ["dark", "dark", True]
    checks["theme_dsh_authoritative"] = True
    choose("light")
    t.screenshot(panel, "theme-light.png")
    choose("system")
    choose("dark")
    close_settings(t, panel)

    # The same message on an ordinary tab or in a child frame is untrusted.
    message = 'LAN_OVERLAY_UI:{"action":"theme","preference":"light"}'
    t.evaluate(page, "console.info(" + json.dumps(message) + ")")
    time.sleep(.25)
    assert native() == MODE["dark"], "ordinary tab"
    # Run the script inside the child, not via the parent's WindowProxy.
    child = "<script>console.info(%s);document.documentElement.dataset.sent='1'</script>" % json.dumps(message)
    assert t.evaluate(panel, """new Promise(resolve=>{
        const frame=document.createElement('iframe');
        frame.hidden=true;
        frame.onload=()=>{
            const sent=frame.contentDocument.documentElement.dataset.sent;
            frame.remove();
            resolve(sent==='1');
        };
        frame.srcdoc=%s;
        document.body.append(frame);
    })""" % json.dumps(child))
    time.sleep(.25)
    assert native() == MODE["dark"], "child frame"
    t.evaluate(panel, """console.info('LAN_OVERLAY_UI:{"action":"theme","preference":"light","channel":"stale"}')""")
    time.sleep(.35)
    assert native() == MODE["dark"], "stale connection"
    checks["theme_untrusted_or_invalid_ignored"] = True

    t.click_control(panel, "document.querySelector('nav button[aria-label=\"我的环境\"]')")
    popup = t.wait_for(lambda: next((x for x in t.targets() if x.get("url") == "about:blank" and
                                    "我的环境" in x.get("title", "")), None), 10)
    t.wait_for(lambda: t.evaluate(popup, "!!document.querySelector('.bw-window[data-window=true]')"), 10)
    open_settings(t, panel)
    choose("light", popup)
    t.screenshot(popup, "theme-workspace-light.png")
    choose("dark", popup)
    t.screenshot(popup, "theme-workspace-dark.png")
    choose("system", popup)
    choose("dark", popup)
    close_settings(t, panel)
    t.rpc(popup["webSocketDebuggerUrl"], "Page.close")
    t.wait_for(lambda: all(x["id"] != popup["id"] for x in t.targets()), 6)

    # The DSH UI publishes immediately and saves asynchronously. Wait for
    # the host's last write before deliberately tearing down this document.
    config = t.data / "DSH" / "profiles" / "web" / "cordis.patch.yml"
    t.wait_for(lambda: re.search(r"^\s*preference:\s*dark\s*$",
                                 config.read_text(encoding="utf8"), re.M), 8)
    checks["theme_saved_by_dsh"] = True

    # Navigating away releases control. When the plugin returns, the saved
    # DSH preference should win over any changes made while disconnected.
    panel_ws = panel["webSocketDebuggerUrl"]
    home = t.evaluate(panel, "location.origin") + "/"
    t.rpc(panel_ws, "Page.navigate", {"url": "about:blank"})
    t.wait_for(lambda: t.evaluate(panel, "location.href") == "about:blank", 6)
    change_native("light")
    t.wait_for(lambda: native() == MODE["light"] and not t.evaluate(page, MEDIA), 5)
    checks["theme_detach_releases_control"] = True
    t.rpc(panel_ws, "Page.navigate", {"url": home})
    t.wait_for(lambda: native() == MODE["dark"] and t.evaluate(page, MEDIA), 15)
    t.wait_for(lambda: "loading=0" in t.command({"command": "overlay", "query": True})["geometry"], 10)
    checks["theme_rebind_after_reload"] = True
    t.rpc(page_ws, "Target.closeTarget", {"targetId": tab_id})
    t.wait_for(lambda: all(x["id"] != tab_id for x in t.targets()), 6)


def verify_restart(t, panel):
    page = welcome(t)
    assert t.evaluate(page, MEDIA)
    assert t.evaluate(panel, PANEL) == ["dark", "dark", True]
    assert t.read("BrowserProfile/Default/Preferences")["browser"]["theme"]["color_scheme2"] == 2
    t.report["checks"]["theme_dark_after_restart"] = True
