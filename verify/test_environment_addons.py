"""Regression tests with disposable skills and a recording browser service."""
from http.server import ThreadingHTTPServer
import http.client
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest

import environment_addons as addons


EXT = 'acbd' * 8


class Browser:
    def __init__(self):
        self.calls = []
        self.fail = False

    def _kernel_request(self, request, timeout):
        self.calls.append(request)
        if self.fail:
            raise TimeoutError('do not return service diagnostics')
        if request['extensions']['action'] == 'icon':
            return {'ok': True, 'extensions_version': 1, 'icon': 'data:image/png;base64,dGVzdA=='}
        return {'ok': True, 'extensions_version': 1, 'id': EXT, 'wall_ms': 5, 'internal': 'hidden'}


class AddonTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.browser = Browser()
        self.bridge = SimpleNamespace(backend=self.browser, _session_environment=lambda session, env: env,
                                      browser_scopes=SimpleNamespace(
            get=lambda session: {'env_ids': ['demo'] if session == 'approved' else []}))
        self.service = addons.AddonBroker(self.bridge, self.base/'data')
        self.live = self.service.live
        self.live.mkdir(parents=True)

    def send(self, op, ok=True, **kwargs):
        result = self.service.dispatch({'op': op, **kwargs})
        self.assertEqual(result.get('ok'), ok, result)
        return result

    def skill(self, name='sample', root=None):
        folder = (root or self.live)/name
        folder.mkdir(parents=True)
        (folder/'SKILL.md').write_text('---\nname: ' + name + '\ndescription: 示例\nmetadata:\n'
            '  version: 1.20\n  bluebean:\n    extensions: [' + EXT + ']\n    skills: [helper]\n---\n'
            'mcp__design_tools__preview\nordinary body\n', encoding='utf8')
        return folder

    def first(self):
        return self.send('inventory')['items'][0]

    def move(self, item, action, ok=True):
        return self.send('skill', ok, key=item['key'], revision=item['revision'], action=action)

    def test_frontmatter_and_relationships_without_body(self):
        self.skill()
        row = self.first()
        self.assertEqual((row['name'], row['version'], row['description']), ('sample', '1.20', '示例'))
        self.assertEqual(row['hints'], dict(browser=[EXT], mcp=['design_tools'], skill=['helper']))
        self.assertNotIn('ordinary body', str(row))
        self.assertNotIn(str(self.base), str(row))

    def test_system_and_invalid_skills_do_not_hide_valid_siblings(self):
        valid = self.skill()
        (self.live/'one.md').write_text('---\nname: a-skill\ndescription: available\n---\n', encoding='utf8')
        (self.live/'bad.md').write_bytes(b'\xfe\xfe')
        (self.live/'large.md').write_bytes(b'X' * (addons.MAX_SKILL + 1))
        valid.rename(self.live/'.system')
        result = self.send('inventory')
        self.assertEqual(result['unreadable'], 2)
        self.assertEqual([r['name'] for r in result['items']], ['a-skill'])
        self.move(self.first(), 'disable')
        self.assertTrue((self.live/'.system/SKILL.md').exists())

    def test_new_state_required_for_each_move(self):
        src = self.skill()
        row = self.first()
        self.move(row, 'disable')
        self.move(row, 'uninstall', False)
        now = self.first()
        self.assertFalse(now['enabled'])
        self.assertEqual(row['key'], now['key'])
        self.move(now, 'enable')
        (src/'SKILL.md').write_text((src/'SKILL.md').read_text(encoding='utf8') + 'changed', encoding='utf8')
        self.move(row, 'uninstall', False)
        self.assertTrue(src.exists())

    def test_disabled_conflict_never_overwrites_another_skill(self):
        self.skill()
        self.move(self.first(), 'disable')
        self.skill()
        rows = self.send('inventory')['items']
        self.assertEqual(len({r['key'] for r in rows}), 2)
        disabled = next(r for r in rows if not r['enabled'])
        self.assertFalse(disabled['can_enable'])
        self.move(disabled, 'enable', False)
        self.assertTrue((self.live/'sample').exists())

    def test_removal_is_reversible_and_checks_conflicts(self):
        src = self.skill()
        original = (src/'SKILL.md').read_bytes()
        self.move(self.first(), 'uninstall')
        row = self.send('removed')['items'][0]
        self.send('restore', False, key='../bad', revision=row['revision'])
        self.skill()
        self.send('restore', False, key=row['key'], revision=row['revision'])
        src.rename(self.base/'later')
        self.send('restore', key=row['key'], revision=row['revision'])
        self.assertFalse(self.first()['enabled'])
        self.assertEqual(self.send('removed')['items'], [])
        self.assertEqual(original, (self.service.disabled/'sample/SKILL.md').read_bytes())
        self.send('restore', False, key=row['key'], revision=row['revision'])

    def test_skill_preview_covers_every_file(self):
        folder = self.skill(root=self.base)
        args = dict(kind='skill', path=str(folder))
        plan = self.send('prepare-install', **args)
        (folder/'readme.txt').write_text('new')
        self.send('install', False, revision=plan['revision'], **args)
        self.assertFalse((self.live/'sample').exists())
        plan = self.send('prepare-install', **args)
        self.send('install', revision=plan['revision'], **args)
        self.assertEqual((self.live/'sample/readme.txt').read_text(), 'new')
        self.send('prepare-install', False, **args)
        self.assertTrue(folder.exists())

    def test_previews_show_declared_permissions_and_detect_edits(self):
        folder = self.base/'extension'
        folder.mkdir()
        contents = dict(manifest_version=3, name='Preview', version='3.1', permissions=['storage'],
                        optional_permissions=['clipboardWrite'], content_scripts=[{'matches': ['https://example.test/*']}])
        (folder/'manifest.json').write_text(json.dumps(contents))
        args = dict(path=str(folder), kind='browser')
        plan = self.send('prepare-install', **args)
        self.assertEqual(plan['preview']['permission_count'], 3)
        (folder/'extra.txt').write_text('one more file')
        self.send('install', False, revision=plan['revision'], **args)
        self.assertFalse(self.browser.calls)
        current = self.send('prepare-install', **args)
        self.send('install', revision=current['revision'], **args)
        self.assertEqual(self.browser.calls[-1], {'extensions': dict(action='install', path=str(folder), manifest_key='')})

    def test_bad_manifest_paths_and_self_import(self):
        self.send('prepare-install', False, kind='skill', path=str(self.skill()))
        for path in [None, '..', str(self.base/'..'/'sample'), r'\\example.invalid\folder']:
            self.send('prepare-install', False, path=path, kind='browser')
        for content in ['{}', '[0]', '{bad', json.dumps(dict(manifest_version=2, name='Sample', version='1'))]:
            (self.base/'manifest.json').write_text(content)
            self.send('prepare-install', False, path=str(self.base), kind='browser')
        self.assertFalse(self.browser.calls)

    def test_links_are_canonical_and_stale_edits_rejected(self):
        original = self.send('inventory')['links_revision']
        pair = ['skill:local:'+'b'*32, 'browser:'+EXT]
        saved = self.send('links', revision=original, pairs=[pair, pair[::-1]])
        self.assertEqual(saved['pairs'], [sorted(pair)])
        self.send('links', False, revision=original, pairs=[])
        self.send('links', False, revision=saved['links_revision'], pairs=[['path:/fake', 'mcp:demo']])
        self.assertEqual(self.send('inventory')['pairs'], [sorted(pair)])

    def test_unreadable_links_do_not_hide_skills_or_overwrite_data(self):
        self.skill()
        self.service.base.mkdir()
        path = self.service.base/'links.json'
        path.write_text('invalid JSON')
        result = self.send('inventory')
        self.assertTrue(result.get('links_error'))
        self.assertTrue(result['items'])
        self.send('links', False, revision=None, pairs=[])
        self.assertEqual(path.read_text(), 'invalid JSON')

    def test_allowlist_session_and_scope_validation(self):
        for payload in [dict(action='install'), dict(action='arbitrary'), dict(action='developer', previous=0, enabled=True),
                        dict(action='scope', id=EXT, previous={'id': EXT}, env_ids=[]),
                        dict(action='scope', id=EXT, previous={'id': EXT}, env_ids=['demo','demo']),
                        dict(action='uninstall', id=EXT, previous={'id': 'a'*32}),
                        dict(action='popup', id=EXT, session_id='other', env_id='demo')]:
            self.send('browser', False, **payload)
        self.assertFalse(self.browser.calls)
        self.send('browser', action='popup', id=EXT, session_id='approved', env_id='demo', unrelated='ignore')
        self.assertEqual(self.browser.calls, [{'extensions': {'action': 'popup', 'id': EXT, 'env_id': 'demo'}}])
        self.assertEqual(self.send('browser', action='list', injected={}), dict(ok=True, id=EXT))

    def test_popup_and_store_resolve_account_and_reject_foreign_websites(self):
        commands = []
        self.bridge.env_management = SimpleNamespace(
            lock=threading.RLock(), _send=lambda cmd: commands.append(cmd) or {'ok': True})
        self.bridge._session_environment = lambda session, env: 'bound-child'
        args = dict(session_id='approved', env_id='demo', id=EXT)
        self.send('browser', action='popup', **args)
        self.assertEqual(self.browser.calls[-1]['extensions']['env_id'], 'bound-child')
        self.send('browser', action='store', url='https://example.invalid/', **args)
        self.assertEqual(commands, [dict(command='newtab', env_id='bound-child',
                                        url='https://chromewebstore.google.com/detail/' + EXT)])
        self.send('browser', False, action='store', env_id='other', session_id='approved')
        self.send('browser', False, action='store', env_id='demo', session_id='approved', id='invalid')
        self.assertEqual(len(commands), 1)

    def test_missed_ack_is_never_retried(self):
        self.browser.fail = True
        result = self.send('browser', False, action='uninstall', id=EXT, previous={'id': EXT})
        self.assertTrue(result['outcome_unknown'])
        self.assertNotIn('diagnostics', str(result))
        self.assertEqual(len(self.browser.calls), 1)

    def test_icon_cache_invalidation(self):
        args = dict(action='icon', id=EXT)
        for stamp in ['123','123','456']:
            self.send('browser', updated=stamp, **args)
        self.assertEqual(len(self.browser.calls), 2)
        self.send('browser', action='uninstall', id=EXT, previous=dict(id=EXT))
        self.send('browser', updated='456', **args)
        self.assertEqual(len(self.browser.calls), 4)

    def test_bridge_requires_server_authorization_and_rejects_web_origins(self):
        from lan_bridge import make_handler
        self.bridge.addon_broker = self.service
        with ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.bridge, 'fixture')) as httpd:
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                auth = {'Authorization': 'Bearer fixture'}
                for headers, expected in [({}, 401), (dict(auth, Origin='http://127.0.0.1:12345'),401), (auth, 200)]:
                    conn = http.client.HTTPConnection('127.0.0.1', httpd.server_port, timeout=5)
                    try:
                        conn.request('POST','/v1/addon-host', '{"op":"inventory"}', headers)
                        reply = conn.getresponse()
                        self.assertEqual(reply.status, expected)
                        self.assertEqual(json.loads(reply.read())['ok'], expected == 200)
                    finally:
                        conn.close()
            finally:
                httpd.shutdown()
                t.join(3)


if __name__ == '__main__':
    unittest.main()
