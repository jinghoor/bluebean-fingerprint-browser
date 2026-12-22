"""Interaction tests on the disposable, signed-out BlueBean guest desktop."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import time


class TestMcp(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        method = request['method']
        if method.startswith('notifications/'):
            self.send_response(202)
            self.end_headers()
            return
        if method == 'initialize':
            result = dict(protocolVersion=request['params']['protocolVersion'],
                          serverInfo=dict(name='BlueBean Demo', version='2.3.4'), capabilities={'tools': {}})
        else:
            result = {'tools': []}
        response = json.dumps(dict(jsonrpc='2.0', id=request['id'], result=result)).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(response)))
        self.end_headers()
        self.wfile.write(response)


def verify(t):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'verify'))
    import addon_native_fixture
    server = ThreadingHTTPServer(('127.0.0.1', 0), TestMcp)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix='bbAddonFixture-') as tmp:
            browser = Path(tmp)/'My extension'
            skill = Path(tmp)/'design-assistant'
            addon_native_fixture.fixture(browser)
            skill.mkdir()
            (skill/'SKILL.md').write_text("""---
name: design-assistant
description: 根据设计规范整理页面组件，生成可复用的界面说明。
metadata:
  version: "1.2.3"
  bluebean:
    mcp: [design_tools]
---
Example skill.
""", encoding='utf8')
            run(t, browser, skill, server.server_port)
    except Exception:
        try:
            t.screenshot(t.view, 'addons-failure.png')
            print('Addon view', t.evaluate(t.view, """({
              message: document.querySelector('.ba-flash')?.textContent,
              dialog: document.querySelector('.bw-dialog .ba-message')?.textContent,
              cards: document.querySelectorAll('.ba-card').length
            })"""), flush=True)
        except Exception:
            pass
        raise
    finally:
        server.shutdown()
        server.server_close()


def run(t, browser, skill, port):
    view, wait, click, button, enter = t.view, t.wait_ui, t.click, t.button, t.enter
    skill_card = '.ba-card[aria-label="design-assistant"]'
    mcp_card = '.ba-card[aria-label="design_tools"]'
    ext_card = '.ba-card[aria-label="BlueBean Addon Demo"]'

    def mark(key):
        t.checks[key] = True
        print('ok', key, flush=True)

    def js(exp):
        return t.evaluate(view, exp)

    def selector(css):
        return "document.querySelector(" + json.dumps(css) + ")"

    def status(card, label):
        wait(selector(card + ' .ba-status') + '?.textContent===' + json.dumps(label))

    def ready():
        wait("!document.querySelector('.bw-dialog') && !document.querySelector('.ba-tools button.lm-primary:disabled')")

    def toggle():
        click('.ba-switch')
        button('开启', '.bw-dialog .lm-modal-foot button')
        wait("document.querySelector('.ba-switch')?.getAttribute('aria-checked')==='true'")
        ready()

    def install(kind, path):
        button('添加插件', '.ba-tools button')
        button(kind, '.ba-mode button')
        enter('.ba-field input', str(path))
        button('下一步', '.bw-dialog button')
        button('确认安装', '.bw-dialog .lm-modal-foot button')
        ready()

    click('#lm-tab-addons')
    wait("!!document.querySelector('.ba-card') && document.querySelector('.ba-sync')?.dataset.live==='true'")
    assert js("""[...document.querySelectorAll('.lm-tabs button')].map(b=>b.innerText).join('|').includes('账号库|代理库|拓展插件|备份与恢复')""")
    assert js("""[...document.querySelectorAll('.ba-card')].every(c =>
        !!c.querySelector('.ba-avatar') && !!c.querySelector('.ba-name') &&
        !!c.querySelector('.ba-meta') && !!c.querySelector('.ba-description') &&
        [...c.querySelectorAll('.ba-buttons button')].map(b=>b.textContent).join(',')==='启用,停用,卸载')""")
    assert not js("""document.querySelector('.ba-tools .ba-switch').getAttribute('aria-checked')==='true'""")
    assert not js("!!document.querySelector('.ba-view :is(select,dialog,input[type=file])')")
    mark('addons_catalog_available_without_login')
    install('Skill', skill)
    status(skill_card, '已启用')
    button('停用', skill_card+' button')
    status(skill_card, '已停用')
    button('启用', skill_card+' button')
    status(skill_card, '已启用')
    enter('.ba-filter input[type=search]', 'design-')
    wait("document.querySelectorAll('.ba-card').length===1")
    click('button[aria-label="清除搜索"]')
    mark('skill_import_toggle_and_search')
    button('添加插件', '.ba-tools button')
    button('MCP', '.ba-mode button')
    enter('.ba-field input', 'design_tools')
    enter('.ba-field + .ba-field input', f'http://127.0.0.1:{port}/mcp')
    button('下一步', '.bw-dialog button')
    button('确认安装', '.bw-dialog .lm-modal-foot button')
    ready()
    status(mcp_card, '已连接')
    button('详情', mcp_card+' button')
    button('测试连接', '.ba-shortcuts button')
    ready()
    wait(selector(mcp_card+' .ba-meta')+"?.textContent.includes('2.3.4')")
    mark('mcp_connection_and_reported_version')
    toggle()
    install('浏览器插件', browser)
    status(ext_card, '已启用')
    wait(selector(ext_card+' .ba-avatar img')+"?.naturalWidth>0")
    click(ext_card+' .ba-info [aria-label="应用环境"]')
    button('指定环境', '.ba-mode button')
    wait("document.querySelectorAll('.ba-choices input').length===2")
    click('.ba-choices input')
    button('保存', '.bw-dialog button')
    ready()
    wait(selector(ext_card+' .ba-info')+"?.textContent.includes('样例')")
    mark('load_extension_and_select_environment')
    button('详情', ext_card+' button')
    button('管理关联', '.bw-dialog button')
    enter('.ba-form input[type=search]', 'design-assistant')
    wait("document.querySelectorAll('.ba-choices input').length===1")
    click('.ba-choices input')
    button('保存', '.bw-dialog button')
    ready()
    wait(selector(skill_card+' .ba-linked')+"?.textContent.includes('2')")
    wait("!document.querySelector('.ba-flash')")
    t.screenshot(view, 'addons.png')
    # Test light and dark fallback tokens without editing the real user theme.
    saved = js("document.documentElement.getAttribute('style')")
    js("""(()=>{const root = document.documentElement.style;
      for (const name of [...root]) if (name.startsWith('--dsw-alias-')) root.removeProperty(name);
      root.colorScheme='dark'})()""")
    try:
        for width in [1280, 850, 705, 565, 430, 365]:
            js("document.getElementById('bluebean-environments').style.width='" + str(width) + "px'")
            time.sleep(.22)
            assert js("document.querySelector('.bw-window').offsetWidth") == width
            columns = js("getComputedStyle(document.querySelector('.ba-grid')).gridTemplateColumns.split(' ').length")
            assert columns == {1280: 4, 850: 2, 705: 2, 565: 1, 430: 1, 365: 1}[width], (width, columns)
            if width in (1280, 430, 705):
                t.screenshot(view, 'addons-dark-' + str(width) + '.png')
            overflow = js("""[...document.querySelectorAll('.ba-header,.ba-filter,.ba-scroll,.ba-card,.ba-tools,.ba-buttons,.ba-info,.ba-meta')]
              .filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.scrollWidth,e.clientWidth])""")
            assert not overflow, (width, overflow)
    finally:
        js("document.documentElement.setAttribute('style'," + json.dumps(saved) + ")")
        js("document.getElementById('bluebean-environments').style.removeProperty('width')")
        time.sleep(.25)
    mark('addon_cards_responsive_dark_365_to_1280')
    button('卸载', skill_card+' button')
    wait("document.querySelectorAll('.ba-choices input').length===2")
    assert not js("!!document.querySelector('.ba-choices input:checked')")
    time.sleep(.25)
    t.screenshot(view, 'addons-related.png')
    button('取消', '.bw-dialog .lm-modal-foot button')
    ready()
    assert js("!!" + selector(skill_card))
    mark('manual_automatic_links_and_cancel_keeps_all')

    # Simulate losing the list response on the disposable DSH page only.
    # Leave the real browser state unchanged so recovery also covers "unchanged".
    t.evaluate(t.panel, """(() => {
        const original = window.fetch
        window.__restoreAddonTestFetch = () => {
            window.fetch = original
            delete window.__restoreAddonTestFetch
        }
        window.fetch = function (url, options) {
            if (url?.pathname === '/bluebean/addons' && JSON.parse(options.body).op === 'list')
                return Promise.reject(new TypeError('simulated network interruption'))
            return original.apply(this, arguments)
        }
    })()""")
    try:
        click('button[aria-label="刷新插件"]')
        wait("document.querySelector('.ba-sync')?.textContent==='同步中断'")
        wait("document.querySelector('.ba-flash[data-warning=true]')?.textContent.includes('无法连接插件服务')")
        assert js("!!" + selector(ext_card) + " && !!" + selector(skill_card) + " && !!" + selector(mcp_card))
    finally:
        t.evaluate(t.panel, "window.__restoreAddonTestFetch()")
    wait("document.querySelector('.ba-sync')?.dataset.live==='true' && !document.querySelector('.ba-flash')")
    status(ext_card, '已启用')
    wait(selector(skill_card+' .ba-linked')+"?.textContent.includes('2')")
    mark('addon_list_resumes_after_interruption_without_losing_cards_or_links')
    click('button[data-filter=browser]')
    # Windows can register additional extensions even in a fresh profile.
    # Match the browser count and kind, and require exactly one fixture card.
    wait("""(() => {
        const filter = document.querySelector('button[data-filter=browser][aria-pressed=true]');
        const cards = [...document.querySelectorAll('.ba-card')];
        return cards.length === Number(filter?.querySelector('span')?.textContent) &&
            cards.every(c => c.dataset.kind === 'browser') &&
            cards.filter(c => c.matches(%s)).length === 1;
    })()""" % json.dumps(ext_card))
    button('浏览器扩展页', '.ba-tools button')
    extpage = t.wait_for(lambda: next((p for p in t.targets() if p.get('url')=='chrome://extensions/'), None), 12)
    def native(expr):
        return t.evaluate(extpage, """(() => {
           const root = document.querySelector('extensions-manager')?.shadowRoot;
           const dev = root?.querySelector('extensions-toolbar')?.shadowRoot?.querySelector('#devMode');
           const cards = root?.querySelector('extensions-item-list')?.shadowRoot?.querySelectorAll('extensions-item');
           const item = [...(cards || [])].find(i=>i.data?.name==='BlueBean Addon Demo');
           const card = item?.shadowRoot;
           const scope = card?.querySelector('.bluebean-scope');
           const toggle = card?.querySelector('#enableToggle');
           """ + expr + "})()")
    t.wait_for(lambda: native("return !!toggle && toggle.checked && dev?.checked && !!scope && scope.textContent!=='全部环境'"), 12)
    native("toggle.click()")
    status(ext_card, '已停用')
    button('启用', ext_card+' button')
    t.wait_for(lambda: native('return !!toggle?.checked'), 10)
    native("dev.click()")
    wait("document.querySelector('.ba-switch')?.getAttribute('aria-checked')==='false'")
    mark('addon_and_native_pages_live_two_way')
    click('button[data-filter=all]')
    button('卸载', skill_card+' button')
    wait("document.querySelectorAll('.ba-choices input').length===2")
    click('.ba-choice input[value="mcp:design_tools"]')
    button('卸载所选 2 项', '.bw-dialog .lm-modal-foot button')
    ready()
    wait('!' + selector(skill_card) + ' && !' + selector(mcp_card))
    assert js("!!"+selector(ext_card))
    assert not js("!!"+selector(ext_card+' .ba-linked'))
    assert any((t.data/'Addons/RemovedSkills').glob('*/design-assistant/SKILL.md'))
    mark('linked_uninstall_only_selected_and_retains_skill_backup')
    click('button[data-filter=skill]')
    click('button[aria-label="已卸载的 Skill"]')
    button('恢复', '.ba-removed button')
    ready()
    status(skill_card, '已停用')
    button('启用', skill_card+' button')
    status(skill_card, '已启用')
    assert (t.data/'DSH/skills/design-assistant/SKILL.md').read_bytes()==(skill/'SKILL.md').read_bytes()
    assert not any((t.data/'Addons/RemovedSkills').glob('*/design-assistant/SKILL.md'))
    click('button[data-filter=all]')
    mark('restore_disabled_then_enable_skill')
    button('卸载', ext_card+' button')
    button('仅卸载此项', '.bw-dialog .lm-modal-foot button')
    ready()
    wait('!' + selector(ext_card))
    t.wait_for(lambda: native('return !item'), 10)
    assert (browser/'manifest.json').exists()
    mark('native_page_sees_removal_source_files_preserved')
    # A separate client can change the registry while the workbench has
    # an open confirmation. It must never apply a stale confirmation.
    def outside(action, **fields):
        result = t.api('/v1/addon-host', dict(op='browser', action=action, **fields))
        assert result['ok'], result.get('error')
        return result

    def extension():
        return next(item for item in outside('list')['items'] if item['name']=='BlueBean Addon Demo')

    outside('developer', previous=False, enabled=True)
    wait("document.querySelector('.ba-switch')?.getAttribute('aria-checked')==='true'")
    install('浏览器插件', browser)
    status(ext_card, '已启用')
    button('卸载', ext_card+' button')
    wait("!!document.querySelector('.ba-destructive')")
    original = extension()
    outside('disable', id=original['id'], previous=original)
    button('仅卸载此项', '.bw-dialog .lm-modal-foot button')
    ready()
    status(ext_card, '已停用')
    assert js("!!document.querySelector('.ba-flash[data-warning=true]')")
    assert not extension()['enabled']
    changed = extension()
    outside('uninstall', id=changed['id'], previous=changed)
    wait('!' + selector(ext_card))
    t.wait_for(lambda: native('return !item'), 10)
    outside('developer', previous=True, enabled=False)
    wait("document.querySelector('.ba-switch')?.getAttribute('aria-checked')==='false'")
    mark('stale_confirmation_rejected_and_external_removal_synced')
    click('#lm-tab-accounts')
    wait("!!document.querySelector('.bl-table')")
