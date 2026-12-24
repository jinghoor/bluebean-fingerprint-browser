"""Native Chromium extension-scoping fixture. All pages and rules are loopback only.

Run with: python verify/test_startup_check_native.py --extension-scope
"""
import json
import time
import sys


def prepare(out, home):
    source = home.rsplit('/', 1)[0] + '/fixture/'
    extension = out / 'ScopeFixture'
    control = out / 'ControlFixture'
    extension.mkdir()
    control.mkdir()
    match = 'http://127.0.0.1/fixture/*'
    for root, title, mark in ((extension, 'BlueBean Scope Test', 'scope'),
                              (control, 'Independent Control', 'control')):
        manifest = {'name': title, 'version': '1.0', 'manifest_version': 3, 'action': {},
                    'content_scripts': [{'matches': [match], 'js': ['content.js'],
                                         'run_at': 'document_start', 'all_frames': True}]}
        (root/'content.js').write_text(f"document.documentElement.dataset.{mark}='yes';", encoding='utf8')
        if root == extension:
            manifest.update(permissions=['scripting', 'tabs', 'webRequest', 'declarativeNetRequest'],
                            host_permissions=['http://127.0.0.1/*'],
                            background={'service_worker':'local-worker.js'},
                            declarative_net_request={'rule_resources':[{
                                'id':'test_rules','enabled':True,'path':'rules.json'}]})
            rule = {'id':1, 'priority':1, 'action': {'type':'modifyHeaders', 'requestHeaders':[
                        {'header':'X-BlueBean-Fixture','operation':'set','value':'scope-test'}]},
                    'condition':{'urlFilter': '|' + source, 'resourceTypes':['main_frame','sub_frame']}}
            (root/'rules.json').write_text(json.dumps([rule]), encoding='utf8')
            (root/'dynamic.js').write_text(
                "document.documentElement.dataset.dynamic='yes';", encoding='utf8')
            worker = """
self.requests = [];
self.updates = [];
const base = BASE;
chrome.webRequest.onCompleted.addListener(event => {
  if (event.url.startsWith(base)) self.requests.push(event.url.slice(base.length));
}, {urls:['http://127.0.0.1/fixture/*']});
chrome.tabs.onUpdated.addListener((id, changed, tab) => {
  if (tab.url?.startsWith(base)) self.updates.push(tab.url.slice(base.length));
});
self.ready = (async () => {
  if (!(await chrome.scripting.getRegisteredContentScripts({ids:['local-script']})).length) {
    await chrome.scripting.registerContentScripts([{id:'local-script',
      matches:['http://127.0.0.1/fixture/*'], js:['dynamic.js'], runAt:'document_end', allFrames:true}]);
  }
  return true;
})();
""".replace('BASE',json.dumps(source))
            (root/'local-worker.js').write_text(worker, encoding='utf8')
        (root/'manifest.json').write_text(json.dumps(manifest), encoding='utf8')
    return '--load-extension=' + str(extension) + ',' + str(control)


def run(t):
    origin = t.home.rsplit('/',1)[0] + '/fixture/'
    def passed(name):
        t.checks[name] = True
        print('ok',name,flush=True)

    def rpc(page, method, params):
        with t.Cdp(page['webSocketDebuggerUrl']) as cdp:
            return cdp.send(method, params).get('result', {})

    def extension_page(exclude=None):
        return next((p for p in t.targets() if p['url'].startswith('chrome://extensions/')
                     and p['id'] != exclude), None)

    def open_manager(source, typed=False, url='chrome://extensions/', menu=None, exclude=None):
        if menu:
            t.menu_command(menu)
        else:
            rpc(source, 'Page.navigate' if typed else 'Target.createTarget', {'url':url})
        page = t.wait(lambda: extension_page(exclude), 7)
        t.wait(lambda: t.evaluate(page, "!!document.querySelector('extensions-manager')?.shadowRoot?.querySelector('extensions-toolbar')?.shadowRoot?.querySelector('#devMode')"))
        return page

    def close_manager(source, page):
        rpc(source, 'Target.closeTarget', {'targetId':page['id']})
        t.wait(lambda: not extension_page())

    def worker():
        return next((entry for entry in t.all_targets() if entry['type']=='service_worker'
                     and entry['url'].endswith('/local-worker.js')), None)

    def background(expression):
        return t.evaluate(t.wait(worker,6),expression)

    def wait_for_registration():
        # Chromium exposes the new worker target before its top-level script
        # is evaluated, particularly immediately after a disable/enable pair.
        t.wait(lambda: background('self.ready') is True, 10)

    def ui(code):
        return t.evaluate(page, """(() => {
          const manager = document.querySelector('extensions-manager')?.shadowRoot;
          const toolbar = manager?.querySelector('extensions-toolbar')?.shadowRoot;
          const dev = toolbar?.querySelector('#devMode');
          const drawer = toolbar?.querySelector('#devDrawer');
          const items = [...(manager?.querySelector('extensions-item-list')?.shadowRoot?.querySelectorAll('extensions-item') || [])];
          const item = items.find(el=>el.data?.name==='BlueBean Scope Test');
          const control = items.find(el=>el.data?.name==='Independent Control');
          const card = item?.shadowRoot;
          const scope = card?.querySelector('.bluebean-scope');
          const detail = manager?.querySelector('extensions-detail-view')?.shadowRoot;
          const dlg = document.getElementById('bluebean-scope-dialog');
          const only = dlg?.querySelector('.options button:last-child');
          const every = dlg?.querySelector('.options button:first-child');
          const search = dlg?.querySelector('input[type=search]');
          const save = dlg?.querySelector('.save');
          const box = id => dlg?.querySelector('input[value="'+id+'"]');
          """ + code + "})()")

    def wait_ui(expression, timeout=8):
        return t.wait(lambda: ui("return "+expression),timeout)

    def select(ids, via_detail=False):
        ui("detail.querySelector('.bluebean-scope').click()" if via_detail else "scope.click()")
        wait_ui("dlg?.open")
        if ids is None:
            ui("every.click()")
        else:
            ui("only.click()")
            wait_ui("!!box('alpha')")
            ui("for(const b of dlg.querySelectorAll('input[type=checkbox]')) if (b.checked !== "+
               json.dumps(ids)+".includes(b.value)) b.click()")
        assert ui("return !save.disabled")
        ui('save.click()')
        try:
            wait_ui('!dlg')
        except TimeoutError:
            raise AssertionError(ui("return dlg?.querySelector('.error').textContent"))
        assert ui("return control.shadowRoot.querySelector('.bluebean-scope').textContent")=='全部环境'

    def new_page(env, name):
        url = origin + name
        assert t.command({'command':'newtab', 'env_id':env, 'url':url}).get('ok')
        return t.wait(lambda:next((target for target in t.targets() if target['url']==url),None))

    def inspect(target, allowed):
        t.wait(lambda: t.evaluate(target,"document.readyState==='complete' && document.documentElement.dataset.control==='yes'"))
        result = t.evaluate(target, '({...document.documentElement.dataset})')
        assert result.get('control')=='yes'
        assert result.get('scope')==('yes' if allowed else None), ('static',target['url'],result)
        assert result.get('dynamic')==('yes' if allowed else None), ('dynamic',target['url'],result)
        assert result.get('header')==('yes' if allowed else 'no'), ('header',target['url'],result)

    def reload(target, name, allowed):
        # Same origin and same existing tab; exercise already running renderer processes.
        rpc(target, 'Page.navigate', {'url':origin+name})
        t.wait(lambda: t.evaluate(target,'location.href') == origin+name)
        inspect(target, allowed)

    def tabs():
        return background("chrome.tabs.query({}).then(tabs=>Object.fromEntries(tabs.filter(t=>t.url?.startsWith(base)).map(t=>[t.url.slice(base.length),t.id])))")

    def inject(tab_id):
        return background("chrome.scripting.executeScript({target:{tabId:"+str(tab_id)+
                          "},func:()=>{document.documentElement.dataset.testAction='yes';return true}}).then(a=>a[0]?.result,()=>false)")

    approved = t.activate('alpha')
    page = open_manager(approved)
    wait_ui("!!card && !!control")
    assert ui("return !!card.querySelector('#removeButton') && !!card.querySelector('#detailsButton')")
    for mode in (True, False):
        if ui("return dev.checked") != mode:
            ui("dev.click()")
        wait_ui("dev.checked==="+json.dumps(mode))
        if mode:
            wait_ui("drawer.hasAttribute('expanded') && !toolbar.querySelector('#loadUnpacked').hidden")
            if '--fixture-baseline' not in sys.argv:
                wait_ui("scope?.getBoundingClientRect().width>0 && scope.getBoundingClientRect().bottom <= card.querySelector('#button-strip').getBoundingClientRect().top + 1")
                t.screenshot(page, 'extensions-developer-mode.png')
    passed('extension_manager_loads_unpacked_controls_and_developer_toggle')
    wait_for_registration()
    assert ui("return !!card.querySelector('#enableToggle')")
    if '--fixture-baseline' in sys.argv:
        # Establish that every probe can fire before measuring exclusion.
        a = new_page('alpha', 'first-alpha')
        t.activate('beta')
        b = new_page('beta', 'first-beta')
        inspect(a, True)
        inspect(b, True)
        baseline = tabs()
        assert set(baseline) == {'first-alpha','first-beta'}
        assert all(inject(tab) for tab in baseline.values())
        assert background("self.requests.includes('first-beta') && self.updates.includes('first-alpha')")
        passed('fixture_default_scripts_events_and_rules_active')
        return
    close_manager(approved,page)
    # IDC_MANAGE_EXTENSIONS and IDC_EXTENSIONS_SUBMENU_MANAGE_EXTENSIONS.
    page = open_manager(approved, menu=40022)
    wait_ui("!!card && !!dev && !!scope")
    assert t.target('alpha')
    close_manager(approved, page)
    passed('native_menu_opens_manager_in_approved_environment')
    locked = t.activate('mismatch')
    page = open_manager(locked, menu=40268)
    wait_ui("!!card && !!dev && !!scope")
    passed('native_extensions_submenu_works_during_pending_check')
    assert t.target('mismatch') and not t.command({'command':'newtab','env_id':'mismatch','url':t.home}).get('ok')
    before = len(t.hits)
    rpc(page, 'Page.navigate', {'url':t.home})
    time.sleep(.55)
    assert len(t.hits) == before and extension_page()
    passed('locked_manager_available_but_regular_navigation_still_blocked')
    close_manager(locked, page)
    page = open_manager(locked,typed=True)
    assert t.target('mismatch')
    passed('typed_extension_manager_keeps_original_locked_environment')
    close_manager(locked,page)
    approved = t.activate('alpha')
    page = open_manager(approved,typed=True)
    assert t.target('alpha')
    passed('typed_extension_manager_keeps_original_approved_environment')
    if '--manager-only' in sys.argv:
        return
    wait_ui("scope?.textContent==='全部环境'")
    ui("card.querySelector('#detailsButton').click()")
    wait_ui("!!detail?.querySelector('.bluebean-scope')")
    assert ui("return detail.querySelector('.bluebean-scope').textContent")=='全部环境'
    t.screenshot(page,'extensions-detail.png')
    ui("detail.querySelector('#closeButton').click()")
    wait_ui("scope?.getBoundingClientRect().width>0")
    t.screenshot(page,'extensions-list.png')
    passed('default_all_scope_in_native_list_and_detail')
    main_id = ui('return item.data.id')
    a = new_page('alpha','default-alpha')
    t.activate('beta')
    b = new_page('beta','default-beta')
    inspect(a,True)
    inspect(b,True)
    ids=tabs()
    assert set(ids)=={'default-alpha','default-beta'},ids
    aid,bid=ids['default-alpha'],ids['default-beta']
    assert inject(aid) and inject(bid)
    passed('default_all_static_dynamic_programmatic_and_network')
    assert t.command({'command':'create','env_id':'acct-test-scope','display_name':'Hidden account session',
                      'ua_parent':'alpha','proxy':'direct','start_url':t.home}).get('ok')
    rpc(page,'Page.bringToFront',{})
    ui('scope.click()')
    wait_ui('dlg?.open')
    ui('only.click()')
    wait_ui("!!box('alpha')")
    assert ui("return save.disabled && !box('acct-test-scope')")
    ui("search.value='ALPHA';search.dispatchEvent(new Event('input'))")
    assert ui("return !!box('alpha') && !box('beta')")
    ui("box('alpha').click();search.value='';search.dispatchEvent(new Event('input'))")
    assert ui("return box('alpha').checked && !box('beta').checked && !save.disabled")
    assert ui("return dlg.querySelector('input[type=checkbox]') === box('alpha')")
    t.screenshot(page,'extensions-scope.png')
    ui("dlg.querySelector('.cancel').click()")
    wait_ui("!dlg && scope.textContent==='全部环境'")
    passed('search_keeps_selection_cancel_is_non_destructive_and_child_hidden')
    # Leave a second manager with an unsaved edit. Its stale selection must
    # never silently replace the other page's newer settings.
    original = page
    ui('scope.click()')
    wait_ui('dlg?.open')
    ui("only.click(); box('beta').click()")
    page = open_manager(approved, exclude=original['id'])
    wait_ui("scope?.textContent==='全部环境'")
    select(['alpha'])
    wait_ui("scope.textContent.includes('ALPHA')")
    rpc(page, 'Target.closeTarget', {'targetId':page['id']})
    page = original
    rpc(page, 'Page.bringToFront', {})
    ui('save.click()')
    wait_ui("dlg?.querySelector('.error').textContent.includes('其他页面')")
    assert ui("return !save.disabled && box('beta').checked")
    ui("dlg.querySelector('.cancel').click()")
    wait_ui('!dlg')
    ui('scope.click()')
    wait_ui("dlg?.open && box('alpha')?.checked && !box('beta')?.checked")
    ui("dlg.querySelector('.cancel').click()")
    wait_ui("!dlg && scope.textContent.includes('ALPHA')")
    passed('stale_manager_save_rejected_and_reopen_reads_current_scope')
    assert inject(aid) and not inject(bid)
    reload(b,'blocked-beta',False)
    reload(a,'allowed-alpha',True)
    assert t.evaluate(b,"document.documentElement.dataset.testAction || ''")==''
    assert set(tabs())=={'allowed-alpha'},tabs()
    assert background('chrome.windows.getAll({populate:true}).then(ws=>ws.flatMap(w=>w.tabs).filter(t=>t.url?.startsWith(base)).map(t=>t.id))')==[aid]
    assert not background('chrome.tabs.get('+str(bid)+').then(()=>true,()=>false)')
    assert not background('chrome.tabs.update('+str(bid)+',{muted:true}).then(()=>true,()=>false)')
    t.wait(lambda: background("self.requests.includes('allowed-alpha')"))
    assert not background("self.requests.includes('blocked-beta')")
    t.wait(lambda: background("self.updates.includes('allowed-alpha')"))
    assert not background("self.updates.includes('blocked-beta')")
    passed('scoped_static_dynamic_script_execution_tabs_events_webrequest_and_dnr')
    passed('unrelated_extension_unaffected_and_existing_renderers_reconfigured')
    for target, expect in ((a,True),(b,False)):
        src=json.dumps(origin+'frame-'+str(expect))
        frame=t.evaluate(target,"""new Promise(resolve=>{
          const frame=document.createElement('iframe');
          frame.onload=()=>setTimeout(()=>resolve({...frame.contentDocument.documentElement.dataset}),100);
          frame.src="""+src+""";document.body.append(frame);
        })""")
        assert frame.get('header')==('yes' if expect else 'no') and frame.get('control')=='yes',frame
        assert frame.get('scope')==('yes' if expect else None) and frame.get('dynamic')==('yes' if expect else None),frame
    passed('subframe_rules_and_scripts_follow_parent')
    t.activate('acct-test-scope')
    child=new_page('acct-test-scope','child-alpha')
    inspect(child,True)
    assert t.command({'command':'create','env_id':'late','display_name':'新环境','proxy':'direct',
                      'start_url':t.home}).get('ok')
    t.activate('late')
    extra=new_page('late','created-later')
    inspect(extra,False)
    passed('child_inherits_scope_new_environment_is_not_implicitly_allowed')
    rpc(page,'Page.bringToFront',{})
    ui("card.querySelector('#detailsButton').click()")
    wait_ui("detail?.querySelector('.bluebean-scope')?.textContent.includes('ALPHA')")
    select(['alpha','beta'],via_detail=True)
    wait_ui("detail.querySelector('.bluebean-scope').textContent.includes('2 个环境')")
    reload(b,'multi-beta',True)
    reload(a,'multi-alpha',True)
    reload(extra,'multi-late',False)
    passed('multi_selection_in_native_detail_view')
    ui("detail.querySelector('#closeButton').click()")
    wait_ui("scope.getBoundingClientRect().width>0")
    select(['beta'])
    reload(child,'child-blocked',False)
    reload(a,'alpha-blocked',False)
    reload(b,'beta-allowed',True)
    passed('scope_reversal_updates_existing_child_and_tabs')
    # The visible page is the manager. Background requests must be resolved
    # from the actual tab even before that tab is shown for the first time.
    batch = {}
    for n, env in enumerate(('beta', 'alpha', 'late', 'beta', 'acct-test-scope', 'beta')):
        url = origin + 'background-' + str(n)
        reply = t.command({'command':'newtab','env_id':env,'background':True,'url':url})
        assert reply.get('ok') and reply.get('target_id'), reply
        batch[reply['target_id']] = (url, env=='beta')
    assert len(batch) == 6
    for target_id, (url, expected) in batch.items():
        tab = t.wait(lambda: next((p for p in t.targets() if p['id']==target_id and p['url']==url), None))
        inspect(tab, expected)
    assert {name for name in tabs() if name.startswith('background-')} == {
        'background-0', 'background-3', 'background-5'}
    passed('first_navigation_in_background_tabs_uses_each_real_partition')
    # Exercise the native enable switch without modifying any user extension.
    ui("card.querySelector('#enableToggle').click()")
    wait_ui("!card.querySelector('#enableToggle').checked")
    wait_ui("scope?.textContent.includes('BETA')")
    ui("card.querySelector('#enableToggle').click()")
    wait_ui("card.querySelector('#enableToggle').checked")
    # The toggle can update before the new worker finishes registering its
    # listeners. Exercise the enabled worker before the next disable, or a
    # late registration can arrive after Chromium has unloaded its owner.
    wait_for_registration()
    reload(b,'enabled-beta',True)
    wait_ui("scope?.textContent.includes('BETA')")
    passed('scope_survives_native_disable_and_enable')
    ui("card.querySelector('#enableToggle').click()")
    wait_ui("!card.querySelector('#enableToggle').checked")
    select(['alpha'])
    wait_ui("scope?.textContent.includes('ALPHA')")
    assert ui("return !card.querySelector('#enableToggle').checked")
    reload(a,'disabled-alpha',False)
    ui("card.querySelector('#enableToggle').click()")
    wait_ui("card.querySelector('#enableToggle').checked")
    wait_for_registration()
    reload(a,'reenabled-alpha',True)
    reload(b,'reenabled-beta',False)
    select(['beta'])
    wait_ui("scope?.textContent.includes('BETA')")
    passed('changing_scope_while_disabled_does_not_enable_the_extension')
    t.restart()
    initial=t.activate('beta')
    page=open_manager(initial)
    wait_ui("scope?.textContent.includes('BETA')")
    assert main_id==ui('return item.data.id')
    wait_for_registration()
    b=new_page('beta','restart-beta')
    inspect(b,True)
    t.activate('alpha')
    a=new_page('alpha','restart-alpha')
    inspect(a,False)
    passed('scope_survives_clean_browser_restart')
    rpc(page,'Page.bringToFront',{})
    assert t.command({'command':'create','env_id':'removed','display_name':'待移除','proxy':'direct'}).get('ok')
    ui("scope.click()")
    wait_ui("dlg?.open && !!box('removed')")
    ui("box('beta').click(); box('removed').click()")
    assert t.command({'command':'delete','env_id':'removed'}).get('ok')
    ui('save.click()')
    wait_ui("dlg?.querySelector('.error').textContent.includes('改变')")
    ui("dlg.querySelector('.cancel').click()")
    wait_ui("!dlg && scope.textContent.includes('BETA')")
    reload(b,'preserved-beta',True)
    passed('deleted_environment_rejected_during_edit_and_original_scope_intact')
    assert t.command({'command':'create','env_id':'removed','display_name':'待移除','proxy':'direct'}).get('ok')
    select(['removed'])
    assert t.command({'command':'delete','env_id':'removed'}).get('ok')
    reload(a,'deleted-scope-alpha',False)
    reload(b,'deleted-scope-beta',False)
    rpc(page,'Page.reload',{'ignoreCache':True})
    wait_ui("scope?.textContent.includes('已移除')")
    passed('deleted_environment_never_broadens_scope')
    select(None)
    reload(a,'restored-alpha',True)
    reload(b,'restored-beta',True)
    assert set(tabs())=={'restored-alpha','restored-beta'}
    passed('reset_to_all_restores_both_environments')
    t.activate('alpha')
    rpc(page,'Page.bringToFront',{})
    url = origin + 'from-extension-manager'
    rpc(page, 'Page.navigate', {'url': url})
    routed = t.wait(lambda: next((p for p in t.targets() if p['url']==url), None))
    assert routed['id'] != page['id'] and extension_page()
    inspect(routed, True)
    owners = [e['env_id'] for e in t.command({'command':'list'})['envs']
              if any(tab.get('url')==url for tab in e.get('tabs',[]))]
    assert owners == ['alpha'], owners
    passed('approved_manager_routes_normal_urls_to_active_environment')
    t.restart()
    initial = t.activate('alpha')
    page = open_manager(initial)
    wait_ui("scope?.textContent==='全部环境'")
    wait_for_registration()
    assert t.command({'command':'create','env_id':'new-after-reset','display_name':'新环境 2',
                      'proxy':'direct','start_url':t.home}).get('ok')
    t.activate('new-after-reset')
    inspect(new_page('new-after-reset','after-reset'),True)
    passed('reset_to_all_persists_and_includes_future_environments')
