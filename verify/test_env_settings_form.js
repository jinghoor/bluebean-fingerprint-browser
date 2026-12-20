// Focused renderer smoke test for the real DSH client plugin component.
// This stays isolated from the user's browser and only exercises the create/edit
// state transitions with a tiny React hook/element shim.
// This checkout can be inside a parent ESM package or a CommonJS checkout.
async function main() {
  const {createRequire} = await import('node:module');
  const require = createRequire(process.argv[1]);
  const assert = require('node:assert/strict');
  const fs = require('node:fs');
  const path = require('node:path');
  const vm = require('node:vm');

  const source = fs.readFileSync(
    path.join(path.dirname(process.argv[1]), '..', 'lan_seats', 'lib', 'client.js'),
    'utf8',
  );
  const hooks = [];
  let hookIndex = 0;
  let plugin;
  let mounting = false;
  const effects = [];
  const suggestions = ['K7M2Q9XA', 'Z0000A0A'];

  const React = {
    createElement(type, props, ...children) {
      return { type, props: props || {}, children };
    },
    useState(initial) {
      const index = hookIndex++;
      if (!(index in hooks)) hooks[index] = typeof initial === 'function' ? initial() : initial;
      return [hooks[index], value => {
        hooks[index] = typeof value === 'function' ? value(hooks[index]) : value;
      }];
    },
    useCallback: fn => fn,
    useMemo: fn => fn(),
    useLayoutEffect() {},
    useEffect(fn, dependencies) {
      if (mounting && dependencies?.length === 0) effects.push(fn);
    },
    useRef(initial) {
      const index = hookIndex++;
      return hooks[index] ||= { current: initial };
    },
  };

  const window = {
    __ModuleLoader__: {
      load({ factory }) {
        plugin = factory(name => name === 'react' ? React : {});
      },
    },
  };

  vm.runInNewContext(source, {
    window,
    document: { defaultView: window },
    URL,
    React,
    console,
    AbortSignal,
    EventTarget,
    crypto: { randomUUID: () => 'verify-12345678' },
    fetch: async url => ({ json: async () => {
      if (url.endsWith('/suggest-name')) {
        const code = suggestions.shift();
        assert.ok(code, 'editing or changing sections must not request a new ID');
        return { ok: true, env_id: code, display_name: code };
      }
      return { ok: true, envs: [], active: '' };
    }}),
    setInterval,
    clearInterval,
    setTimeout,
    clearTimeout,
  }, { filename: 'lan-seats-client.js' });

  const registrations = [];
  const slots = {
    register(config, component) {
      const registration = { config, component };
      registrations.push(registration);
      return registration;
    },
    inject(_name, register) {
      const result = register();
      if (result && typeof result.next === 'function') {
        for (const _entry of result) { /* registration is captured above */ }
      }
    },
  };
  plugin.apply({ effect() {}, slots });

  const panel = registrations.find(entry => entry.config.key === 'lan-envs')?.component;
  assert.equal(typeof panel, 'function', 'native “我的环境” panel is registered');

  function render() {
    hookIndex = 0;
    return panel();
  }

  function walk(node, result = []) {
    if (node == null || typeof node === 'boolean') return result;
    if (Array.isArray(node)) {
      for (const child of node) walk(child, result);
    } else if (typeof node === 'object') {
      result.push(node);
      if (['ProxyFields', 'AccountFields'].includes(node.type?.name)) walk(node.type(node.props), result);
      walk(node.children, result);
    }
    return result;
  }

  function buttonLabel(node) {
    return (node.children || []).flat(Infinity).filter(value => typeof value === 'string').join('');
  }

  let nodes;
  const tick = () => new Promise(resolve => setImmediate(resolve));
  async function mount(envs) {
    hooks.length = 0;
    hooks[0] = { envs, active: envs[0]?.env_id || '', error: '', loading: false, api_version: 2 };
    mounting = true;
    render();
    mounting = false;
    for (const run of effects.splice(0)) run();
    await tick();
    nodes = walk(render());
  }

  function button(label) {
    const result = nodes.find(n => n.type === 'button' && buttonLabel(n) === label);
    assert.ok(result, 'missing button ' + label);
    return result;
  }

  async function click(label) {
    const target = button(label);
    assert.ok(!target.props.disabled, label + ' should be enabled');
    await target.props.onClick({ stopPropagation() {} });
    await tick();
    nodes = walk(render());
  }

  function field(name) {
    const node = nodes.find(n => n.props?.name === name);
    assert.ok(node, 'missing field ' + name);
    return node.props.value;
  }

  async function assertFullForm(env) {
    const section = name => assert.ok(nodes.some(n => n.type === 'form' &&
      n.props['data-editor-section'] === name), 'expected section ' + name);
    section('basic');
    assert.ok(nodes.some(n => n.props?.['data-env-id'] === env.env_id));
    assert.equal(field('display_name'), env.display_name);
    for (const name of ['group','tags','notes']) field(name);
    for (const text of ['基本信息', '网络代理', '平台账号', '浏览器设置', '保存环境']) button(text);
    await click('网络代理');
    section('network');
    button('从代理库选择');
    if (!env.proxy) await click('添加代理');
    assert.equal(field('proxy.host'), env.proxy ? '127.0.0.1' : '');
    assert.equal(field('proxy.port'), env.proxy ? '55068' : '');
    for (const name of ['proxy.username','proxy.password']) assert.equal(field(name), '');
    await click('浏览器设置');
    section('browser');
    for (const key of ['start_url','homepage','locale','accept_languages','fingerprint_seed']) {
      assert.equal(field(key), env[key] || '', 'preloads ' + key);
    }
    await click('平台账号');
    section('accounts');
    button('从账号库选择');
    await click('添加账号');
    for (const name of ['platform_id','login','username','password','otp_secret']) field('account.' + name);
    assert.equal(button('保存环境').props.disabled, false);
  }

  await mount([]);
  await click('新建环境');
  let selected = false;
  nodes.find(n => n.props?.name === 'display_name').props.onFocus({currentTarget:{select(){selected=true;}}});
  assert.ok(selected, 'a manual name can replace the suggestion in one step');
  await assertFullForm({env_id:'K7M2Q9XA', display_name:'K7M2Q9XA'});

  const existing = {
    env_id: 'fb-020',
    display_name: 'fb-020 测试号',
    proxy: 'socks5://127.0.0.1:55068',
    locale: 'en-US',
    accept_languages: 'en-US,en',
    fingerprint_seed: 'fb-020-0001',
    group: '', tags: '', notes: '',
    start_url: 'https://example.test/start', homepage: 'https://example.test/home',
    accounts: [], account_count: 0, revision: 'fixture-revision',
  };
  await mount([existing]);
  await click(existing.display_name);
  await click('编辑环境');
  await assertFullForm(existing);
  assert.equal(suggestions.length, 1);
  await mount([existing]);
  await click(existing.display_name);
  await click('复制配置');
  await assertFullForm({...existing, env_id:'Z0000A0A', display_name:'Z0000A0A', fingerprint_seed:''});
  assert.equal(suggestions.length, 0);
  console.log('PASS: generated names for create/copy, editing, account and proxy library choices, preloaded fields.');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
