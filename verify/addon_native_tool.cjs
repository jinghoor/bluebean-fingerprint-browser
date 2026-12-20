// Called only by the private-profile Chromium fixture, with a test approval UI.
const assert = require('node:assert/strict')
const { pathToFileURL } = require('node:url')
const fs = require('node:fs')
const path = require('node:path')

;(async () => {
  const [plugin, folder] = process.argv.slice(2)
  const data = process.env.BLUEBEAN_DATA
  assert(path.resolve(folder) === path.resolve(data, 'ToolFixture'))
  assert(fs.existsSync(path.join(data, '.test-addon-profile')))
  const { apply } = await import(pathToFileURL(plugin))
  let tool, choice = 'rejected', n = 0
  const approvals = []
  const ctx = {
    tools: { register(value) { if (value.name === 'browser_extensions') tool = value } },
    inject() {},
    get(name) {
      if (name === 'approval') return { async request({ displayReason }) { approvals.push(displayReason); return choice } }
    }
  }
  apply(ctx)
  assert(tool)
  const run = (action, args = {}) => tool.execute({ action, ...args }, { agent: { session: { id: 'allowed' } },
    callId: 'addon-test-' + ++n, signal: new AbortController().signal })
  const approved = async (action, args) => {
    const value = await run(action, args)
    assert.equal(value.ok, true, action + ' failed')
    return value
  }
  assert.equal((await approved('list')).developer, false)
  assert.equal((await run('developer', { enabled: true })).ok, false)
  assert.equal((await approved('list')).developer, false)
  choice = 'allowed-once'
  await approved('developer', { enabled: true })
  const { id } = await approved('install', { path: folder })
  assert(approvals.at(-1).includes(folder))
  const lookup = async () => (await approved('list')).items.find(row => row.id === id)
  const row = await lookup()
  assert(row.popup && row.options && row.status === 'enabled')
  await approved('scope', { id, env_ids: ['alpha'] })
  assert.equal((await lookup()).scope, 1)
  await approved('disable', { id })
  assert.equal((await lookup()).status, 'disabled')
  await approved('enable', { id })
  await approved('details', { id })
  await approved('options', { id })
  choice = 'rejected'
  assert.equal((await run('uninstall', { id })).ok, false)
  assert(await lookup())
  choice = 'allowed-once'
  await approved('uninstall', { id })
  assert(!(await lookup()))
  await approved('developer', { enabled: false })
  assert.equal((await approved('list')).developer, false)
  console.log('ok', n, 'requests with the actual registered DSH tool and a test approval UI')
})().catch(err => { console.error(err.name, err.message); process.exitCode = 1 })
