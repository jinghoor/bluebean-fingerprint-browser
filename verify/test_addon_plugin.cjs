// Isolated tests of the DSH extension tool, authenticated route and management plans.
const assert = require('node:assert/strict')
const { pathToFileURL } = require('node:url')
const { resolve } = require('node:path')
const { Readable } = require('node:stream')
const { test } = require('node:test')
const service = import(pathToFileURL(resolve(__dirname, '../lan_plugin/addons.js')))
const id = 'a'.repeat(32)
const item = (overrides = {}) => ({
  id, name: 'Test Browser', version: '1.2.3', description: 'Fixture only', source: 'unpacked', enabled: true,
  can_scope: true, can_disable: true, can_enable: false, can_uninstall: true, has_icon: false, updated: '1',
  popup: true, options: true, status: 'enabled', env_ids: null, ...overrides
})

async function setup() {
  const { createAddonService, registerAddons } = await service
  const skill = { name: 'design-skill', key: 'skill:local:abc', kind: 'skill', source: 'local', enabled: true,
    status: 'enabled', version: '1.0', can_disable: true, can_uninstall: true, revision: '1',
    hints: { mcp: ['demo'], browser: [id] } }
  const state = { browser: item(), skill, developer: true, changes: [], requests: [], approval: 'rejected',
    asks: [], pairs: [], links: 'initial', inherited: {}, statuses: [], signal: new AbortController() }
  const entry = { id: 'demo-mcp', options: { name: '@deepseek-ai/dsh-mcp-manager', config: {
    servers: { demo: { transport: 'stdio', command: 'never-run', env: { SAMPLE: 'private-fixture-value' } } }
  } } }
  const services = {
    skills: { list: async () => [{ name: 'protected', description: 'Bundled', source: 'bundled' }] },
    configEditor: {
      configuration: () => [{ entry, inherited: state.inherited, inserted: false }],
      async edit(e, modify) {
        assert.equal(e, entry)
        state.duringEdit?.(e)
        if (state.editFail) throw new Error('private-fixture-value')
        e.options.config = modify(structuredClone(e.options.config), structuredClone(state.inherited))
      }
    },
    mcpManager: { list() { return state.statuses }, async probe() {
      return { ok: true, closeConfirmed: true, serverInfo: { version: '3.2' }, toolNames: ['never-return'] }
    } },
    approval: {
      effectivePolicy: () => state.policy,
      async request(details) { state.asks.push(details); state.approvalHook?.(); return state.approval }
    }
  }
  const ctx = { get: name => services[name], tools: { register: tool => { state.tool = tool } }, inject() {} }
  async function call(path, payload) {
    assert.equal(path, '/v1/addon-host')
    state.requests.push(payload)
    if (payload.op === 'inventory') return structuredClone({ ok: true, items: state.skill ? [state.skill] : [],
      pairs: state.pairs, links_revision: state.links })
    if (payload.op === 'browser' && payload.action === 'list') {
      if (state.offline) throw new Error('private-fixture-value')
      return structuredClone({ ok: true, developer: state.developer, can_developer: true, can_install: true,
        items: state.browser ? [state.browser] : [], envs: [{ id: 'alpha', name: 'Alpha' }] })
    }
    if (payload.op === 'prepare-install') return { ok: true, revision: 'folder1',
      preview: { name: 'Addon Fixture', version: '3.1', permission_count: 1, permissions: ['storage'] } }
    state.changes.push(payload)
    if (state.timeout) throw new Error('private-fixture-value')
    if (payload.op === 'links') {
      assert.equal(state.links, payload.revision)
      state.pairs = payload.pairs
      return { ok: true, links_revision: state.links += '1' }
    }
    if (payload.op === 'install') return { ok: true, id, name: 'Addon Fixture', version: '3.1' }
    if (payload.op === 'skill' && payload.action === 'uninstall') state.skill = null
    if (payload.op === 'browser') {
      if (payload.action === 'developer') state.developer = payload.enabled
      if (payload.action === 'uninstall') state.browser = null
      if (payload.action === 'disable') state.browser = item({ enabled: false, can_disable: false, can_enable: true, status: 'disabled' })
    }
    return { ok: true }
  }
  registerAddons(ctx, call, exec => exec.agent.session.id, value => value)
  const ops = createAddonService(ctx, call)
  const ui = ops.ui
  const run = (args, key = '1') => state.tool.execute(args, { callId: key, agent: { session: { id: 'fixture' } }, signal: state.signal.signal })
  const row = async key => (await ui({ op: 'list' })).items.find(row => row.key === key)
  const prepare = async (action, key, args = {}) => {
    const { revision } = await row(key)
    return ui({ op: 'prepare', action, key, revision, ...args })
  }
  const commit = (plan, selected) => ui({ op: 'commit', ticket: plan.ticket, selected })
  return { ctx, services, ops, skill, state, entry, ui, run, row, prepare, commit }
}

test('status, minimal metadata, signed-in and signed-out host inventories', async () => {
  const { state, ui } = await setup()
  const result = await ui({ op: 'list' })
  assert.equal(result.items.length, 4)
  assert(!JSON.stringify(result).includes('private-fixture-value'))
  assert(!JSON.stringify(result).includes('never-run'))
  assert(!JSON.stringify(result).includes('hints'))
  assert((await ui({ op: 'list', previous: result.revision, quick: true })).unchanged)
  state.developer = false
  assert.equal((await ui({ op: 'list', previous: result.revision, quick: true })).developer, false)
  state.offline = true
  const partial = await ui({ op: 'list' })
  assert.equal(partial.items.length, 3)
  assert(!partial.connected && partial.errors.length)
})

test('loss and recovery of the browser keep local rows and links and invalidate pending removal', async () => {
  const { state, skill, ui, prepare, commit } = await setup()
  const online = await ui({ op: 'list' })
  const extension = online.items.find(item => item.kind === 'browser')
  const plan = await prepare('uninstall', skill.key)
  assert(plan.related.some(item => item.key === extension.key))
  state.offline = true
  const offline = await ui({ op: 'list', quick: true, previous: online.revision })
  assert.equal(offline.connected, false)
  assert.equal(offline.can_developer, false)
  assert.equal(offline.can_install, false)
  assert(offline.errors.some(text => text.includes('浏览器未连接')))
  assert(!JSON.stringify(offline).includes('private-fixture-value'))
  assert(offline.items.some(row => row.key === skill.key))
  assert(offline.items.some(row => row.kind === 'mcp'))
  const stale = await commit(plan, [extension.key])
  assert.equal(stale.ok, false)
  assert.equal(state.changes.length, 0)
  state.offline = false
  const back = await ui({ op: 'list', quick: true, previous: offline.revision })
  assert(back.connected && back.can_install && back.can_developer)
  assert.equal(back.errors.length, 0)
  assert.equal(back.items.filter(item => item.key === extension.key).length, 1)
  assert(back.items.find(item => item.key === skill.key).related.some(r => r.key === extension.key))
  assert.equal(state.changes.length, 0)
})

test('web route rejects missing peer, foreign origin, wrong method or malformed request', async () => {
  const { webHandler } = await service
  const { ops } = await setup()
  const origin = 'http://127.0.0.1:35421'
  const handler = webHandler({ getOrigin: () => origin }, ops)
  async function request(headers = {}, peer = { signal: {} }, method = 'POST', text = '{"op":"list"}') {
    const req = Readable.from([Buffer.from(text)])
    req.method = method
    req.headers = { host: new URL(origin).host, origin, 'content-length': Buffer.byteLength(text),
      'content-type': 'application/json', 'x-bluebean-addons': '1', ...headers }
    const res = { writeHead(status, headers) { this.status = status; assert.equal(headers['Cache-Control'], 'no-store') },
      end(txt) { this.data = JSON.parse(txt) } }
    await handler(req, res, peer)
    return res
  }
  assert.equal((await request()).status, 200)
  assert.equal((await request({}, null)).status, 403)
  assert.equal((await request({ origin: 'https://example.invalid' })).status, 403)
  assert.equal((await request({ host: 'localhost:35421' })).status, 403)
  assert.equal((await request({ 'x-bluebean-addons': '' })).status, 403)
  assert.equal((await request({}, {}, 'GET')).status, 403)
  assert.equal((await request({ 'content-length': 300000 })).status, 413)
  assert.equal((await request({}, {}, 'POST', '{~}')).status, 400)
})

test('links are symmetric, shared connections are visible, protected rows cannot be removed', async () => {
  const { ui, row, state, skill, prepare, commit } = await setup()
  const kit = (await ui({ op: 'list' })).items.find(r => r.source === 'bundled')
  assert.equal((await row(skill.key)).related.length, 2)
  assert.equal((await row('browser:' + id)).related[0].key, skill.key)
  const plan = await prepare('links', 'mcp:demo', { targets: [kit.key], links_revision: state.links })
  assert((await commit(plan)).ok)
  assert((await row(kit.key)).related[0].reasons.includes('手动关联'))
  const removal = await prepare('uninstall', skill.key)
  assert.deepEqual(removal.related.find(r => r.kind === 'mcp').others, [kit.name])
  assert(!(await commit(removal, [kit.key])).ok)
  assert.equal(state.changes.length, 1)
  assert(!(await prepare('uninstall', kit.key)).ok)
})

test('changed relations and replayed tickets stop before removal', async () => {
  const { state, skill, prepare, commit } = await setup()
  const plan = await prepare('uninstall', skill.key)
  state.skill.hints.mcp = []
  assert(!(await commit(plan, ['mcp:demo'])).ok)
  assert(!(await commit(plan)).ok)
  assert.equal(state.changes.length, 0)
})

test('only checked direct items are removed, failures stop the batch and hide diagnostics', async () => {
  const { state, skill, prepare, commit } = await setup()
  state.editFail = true
  const result = await commit(await prepare('uninstall', skill.key), ['mcp:demo', 'browser:' + id])
  assert.equal(result.removed, 1)
  assert(!result.ok && result.outcome_unknown)
  assert(!JSON.stringify(result).includes('private-fixture-value'))
  assert(state.browser && !state.skill)
})

test('MCP edits preserve protected config and compare in the DSH write lock', async () => {
  const { state, entry, prepare, commit, row } = await setup()
  state.inherited = { servers: { demo: {} } }
  assert(!(await row('mcp:demo')).can_uninstall)
  const plan = await prepare('disable', 'mcp:demo')
  state.duringEdit = e => { e.options.config.servers.demo.args = ['changed'] }
  assert(!(await commit(plan)).ok)
  assert.equal(entry.options.config.servers.demo.enabled, undefined)
  state.duringEdit = null
  assert((await commit(await prepare('disable', 'mcp:demo'))).ok)
  assert.equal(entry.options.config.servers.demo.enabled, false)
  assert.equal(entry.options.config.servers.demo.env.SAMPLE, 'private-fixture-value')
})

test('only explicit probes obtain an MCP version, even after a toggle', async () => {
  const { state, prepare, commit, row } = await setup()
  state.statuses = [{ name: 'demo', configured: true, status: { state: 'connected', toolCount: 4 } }]
  assert.equal((await row('mcp:demo')).version, '')
  const result = await commit(await prepare('probe', 'mcp:demo'))
  assert(result.ok && !JSON.stringify(result).includes('never-return'))
  assert.equal((await row('mcp:demo')).version, '3.2')
  assert((await commit(await prepare('disable', 'mcp:demo'))).ok)
  assert.equal((await row('mcp:demo')).version, '3.2')
})

test('MCP additions accept only supported addresses without inline credentials and are unique', async () => {
  const { ui, commit, row } = await setup()
  const add = (url, name = 'sample') => ui({ op: 'prepare', action: 'install', kind: 'mcp', name, url })
  for (const url of ['file:///x', 'http://example.invalid','https://user@test.invalid','https://test.invalid/?key=x','https://test.invalid/#test']) {
    assert(!(await add(url)).ok)
  }
  assert(!(await add('https://example.invalid', 'constructor')).ok)
  const addr = 'http://127.0.0.1:12345/mcp'
  const plan = await add(addr)
  assert((await commit(plan)).ok)
  assert(!(await add(addr)).ok)
  assert((await row('mcp:sample')).enabled)
})

test('tool never includes descriptions, private settings, or arbitrary commands', async () => {
  const { run, state } = await setup()
  assert.equal(state.tool.name, 'browser_extensions')
  const list = await run({ action: 'list' })
  assert(list.items.length && !JSON.stringify(list).includes('Fixture only'))
  assert(!(await run({ action: 'unknown' })).ok)
  assert((await run({ action: 'popup', id, session_id: 'not-allowed', env_id: 'alpha' })).ok)
  assert.equal(state.changes[0].session_id, 'fixture')
  assert(!(await run({ action: 'scope', id, env_ids: [], all_environments: true }, '2')).ok)
  assert.equal(state.asks.length, 0)
})

test('store requests only forward the requested extension, environment and real DSH session', async () => {
  const { run, state } = await setup()
  assert.equal((await run({action: 'store', id: 'https://example.invalid/', env_id: 'alpha'})).ok, false)
  assert.equal(state.changes.length, 0)
  const store = {action: 'store', id, env_id: 'alpha'}
  assert((await run({...store, session_id: 'another', url: 'https://example.invalid/'})).ok)
  assert.deepEqual(state.changes, [{op: 'browser', ...store, session_id: 'fixture'}])
  assert.equal(state.asks.length, 0)
})

test('tool denies cancelled, unavailable, never and non-single-use approvals', async () => {
  const { run, state, services } = await setup()
  const args = { action: 'uninstall', id }
  for (const choice of ['rejected', 'allowed', 'allowed-always']) {
    state.approval = choice
    assert(!(await run(args, choice)).ok)
  }
  state.approval = 'allowed-once'
  state.policy = 'never'
  assert(!(await run(args, 'never')).ok)
  state.policy = undefined
  const approval = services.approval
  services.approval = undefined
  assert(!(await run(args, 'missing')).ok)
  services.approval = approval
  state.approvalHook = () => state.signal.abort()
  assert(!(await run(args, 'aborted')).ok)
  assert.equal(state.changes.length, 0)
  assert(state.asks[0].reason.includes('design-skill'))
})

test('install approval includes path, permissions and program revision and is consumed once', async () => {
  const { run, state } = await setup()
  state.approval = 'allowed-once'
  const path = 'C:\\Demo\\sample'
  const args = { action: 'install', path }
  const replies = await Promise.all([run(args), run(args)])
  assert(replies.every(value => value.ok))
  assert.equal(state.asks.length, 1)
  assert.equal(state.changes.length, 1)
  assert.equal(state.changes[0].revision, 'folder1')
  assert(state.asks[0].reason.includes('storage') && state.asks[0].reason.includes(path))
  assert(!(await run({ action: 'disable', id })).ok)
})

test('developer approval is explicit, limited to a boolean and bound to the previous value', async () => {
  const { run, state } = await setup()
  state.approval = 'allowed-once'
  assert(!(await run({ action: 'developer', enabled: 'false' })).ok)
  assert((await run({ action: 'developer', enabled: false }, 'developer')).ok)
  assert.deepEqual(state.changes[0], { op: 'browser', action: 'developer', enabled: false, previous: true })
  assert(!state.developer)
})

test('a new browser revision during approval cannot uninstall the replacement', async () => {
  const { run, state } = await setup()
  state.approval = 'allowed-once'
  state.approvalHook = () => { state.browser.updated = '2' }
  assert(!(await run({ action: 'uninstall', id })).ok)
  assert.equal(state.changes.length, 0)
})

test('a lost response is never silently retried', async () => {
  const { run, state } = await setup()
  state.approval = 'allowed-once'
  state.timeout = true
  const result = await run({ action: 'disable', id })
  assert(!result.ok && result.outcome_unknown)
  assert.equal(state.changes.length, 1)
  assert(!JSON.stringify(result).includes('private-fixture-value'))
})
