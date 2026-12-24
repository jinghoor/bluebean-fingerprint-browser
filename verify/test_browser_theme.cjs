// Run with node --test verify/test_browser_theme.cjs. No DSH installation needed.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const client = readFileSync(join(__dirname, '../lan_seats/lib/client.js'), 'utf8');
const start = client.indexOf('    function installBrowserTheme(ctx)');
const end = client.indexOf('    function installOverlayHost(ctx)', start);
assert.ok(start > 0 && end > start);
const channel = 'A'.repeat(32);

function fixture({marker, initial, child, remote, noService, broken} = {}) {
  const messages = [];
  const cleanups = [];
  const listeners = new Map();
  const win = {
    addEventListener(name, callback) { listeners.set(name, callback); },
    removeEventListener(name, callback) {
      assert.equal(listeners.get(name), callback);
      listeners.delete(name);
    },
  };
  win.top = child ? {} : win;
  let watch, attach, changed;
  const documentElement = {getAttribute(name) {
    assert.equal(name, 'data-ds-theme-source');
    return marker;
  }};
  const install = vm.runInNewContext(client.slice(start, end) + '\ninstallBrowserTheme', {
    window: win, location: {protocol: 'http:', hostname: remote ? 'example.org' : '127.0.0.1'},
    document: {documentElement},
    console: {info(text) {
      assert.ok(text.startsWith('LAN_OVERLAY_UI:'));
      messages.push(JSON.parse(text.slice('LAN_OVERLAY_UI:'.length)));
    }},
    MutationObserver: class {
      constructor(callback) { watch = callback; }
      observe(root, options) {
        assert.equal(root, documentElement);
        assert.equal(options.attributeFilter.join(','), 'data-ds-theme-source');
        assert.ok(!options.subtree);
      }
      disconnect() { watch = null; }
    },
  });
  const ctx = {effect(fn) { cleanups.push(fn()); }};
  if (!noService) ctx.inject = (names, callback) => {
    assert.equal(names.join(','), 'theme');
    attach = callback;
  };
  install(ctx);
  function provide(snapshot) {
    attach({
      ...ctx,
      on(name, callback) { assert.equal(name, 'theme/change'); changed = callback; },
      theme: {
        getTheme() { if (broken) throw Error('temporarily unavailable'); return snapshot; },
        setTheme() { assert.fail('a client must never write the DSH preference'); },
      },
    });
  }
  if (initial) provide(initial);
  return {
    messages, provide,
    dom(value) { marker = value; watch?.(); },
    emit(snapshot) { changed?.(snapshot); },
    connect(event) {
      listeners.get('message')?.({source: null, isTrusted: true, data: 'LAN_BROWSER_THEME:' + channel, ...event});
    },
    dispose() {
      while (cleanups.length) cleanups.pop()();
      assert.equal(listeners.size, 0);
      assert.ok(!watch);
    },
  };
}

test('use the latest preference on connect, keep system even across OS palette changes', () => {
  const f = fixture({marker: 'light', initial: {preference: 'dark'}});
  f.emit({preference: 'system', active: {colorScheme: 'light'}});
  f.connect({source: {}});
  f.connect({isTrusted: false});
  f.connect({data: 'LAN_BROWSER_THEME:bad'});
  assert.deepEqual(f.messages, [{action: 'theme-connect'}]);
  f.connect();
  f.connect();
  f.emit({preference: 'system', active: {colorScheme: 'dark'}});
  f.dom('light');
  f.emit({preference: 'dark'});
  f.emit({preference: 'dark', fontSizes: {body: 13}});
  f.emit({preference: 'light'});
  assert.deepEqual(f.messages.slice(1), ['system', 'dark', 'light'].map(preference =>
    ({action: 'theme', preference, channel})));
  f.dispose();
});

test('fallback works at first use, with no service, and after a service failure', () => {
  for (const options of [{noService: true}, {broken: true, initial: {preference: 'dark'}}]) {
    const f = fixture(options);
    f.connect();
    f.dom('unsupported');
    assert.equal(f.messages.length, 1);
    f.dom('system');
    f.dom('dark');
    f.dom(null);
    assert.deepEqual(f.messages.slice(1), [
      {action: 'theme', preference: 'system', channel},
      {action: 'theme', preference: 'dark', channel},
      {action: 'theme-detach', channel},
    ]);
    f.dispose();
    assert.equal(f.messages.length, 4);
  }
});

test('delayed DSH services and custom palettes do not outlive the plugin', () => {
  const f = fixture({marker: 'light'});
  f.connect();
  f.provide({preference: 'custom', active: {colorScheme: 'dark'}});
  f.dom('dark');
  f.dispose();
  f.dom('light');
  f.emit({preference: 'system'});
  f.connect();
  assert.deepEqual(f.messages, [
    {action: 'theme-connect'},
    {action: 'theme', preference: 'light', channel},
    {action: 'theme', preference: 'dark', channel},
    {action: 'theme-detach', channel},
  ]);
});

test('standalone, subframe and remote pages never receive control', () => {
  const standalone = fixture({initial: {preference: 'dark'}});
  standalone.dispose();
  assert.deepEqual(standalone.messages, [{action: 'theme-connect'}]);
  for (const options of [{child: true}, {remote: true}]) {
    const f = fixture(options);
    f.connect();
    f.dom('dark');
    f.dispose();
    assert.deepEqual(f.messages, []);
  }
});
