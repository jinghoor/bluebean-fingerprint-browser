// Run with Node. The bridge and model are local fixtures, no user profile is used.
const assert = require('node:assert/strict')
const { mkdtempSync, rmSync, writeFileSync } = require('node:fs')
const { tmpdir } = require('node:os')
const path = require('node:path')
const { pathToFileURL } = require('node:url')

const shot = (data = 'YQ==') => ({
  step: 'observe', visual_status: 'captured', visual: { data, mimeType: 'image/jpeg' },
  elements: [{ id: 'control', name: '保存', bbox: [4, 6, 80, 30] }],
})
const results = (...rows) => ({ ok: true, per_page: { tab: { results: rows } } })
const ref = n => ({ attachmentId: 'sha256:' + String(n).repeat(64),
  mediaType: 'image/jpeg', bytes: 1, width: 160, height: 90 })

async function main() {
  const { apply } = await import(pathToFileURL(path.join(__dirname, '../lan_plugin/index.js')))
  const tools = new Map()
  let response, requests = 0, lookups = 0, saved = 0
  let route = { provider: 'offline', model: 'vision' }
  const services = {
    llm: { async resolveModelInfo(provider, model, signal) {
      lookups++
      assert.equal(provider, 'offline')
      assert(signal instanceof AbortSignal)
      if (model === 'unavailable') throw Error('private diagnostics')
      if (model === 'unknown') return {}
      return { inputModalities: model === 'vision' ? ['text', 'image'] : ['text'] }
    } },
    attachments: { async saveImages(inputs) {
      saved++
      return inputs.map(({ data, mediaType }, i) => {
        assert.equal(mediaType, 'image/jpeg')
        assert(Buffer.isBuffer(data))
        assert.equal(data.toString(), i === 0 ? 'a' : 'b')
        return ref(i + 1)
      })
    } },
  }
  apply({ tools: { register(t) { tools.set(t.name, t) } }, get: name => services[name], inject() {} })
  const task = tools.get('browser_task')
  const agent = { session: { id: 'offline', requestHeader: () => ({ config: route }) },
    options: { provider: 'offline', model: 'text' } }
  global.fetch = async url => {
    assert.equal(String(url), 'http://127.0.0.1:1/v1/session/task')
    requests++
    return { ok: true, json: async () => structuredClone(response) }
  }
  async function run(input) {
    response = input
    const count = requests
    const value = await task.execute({ steps: [{ observe: { visual: true } }] },
      { agent, signal: new AbortController().signal, callId: 'test-' + count })
    assert.equal(requests, count + 1)
    const [text, ...images] = task.output.render({}, Object.freeze(structuredClone(value)))
    assert(!/YQ==|Yg==|private diagnostics/.test(JSON.stringify(value)))
    assert(!/YQ==|Yg==|sha256:|private diagnostics/.test(text.text))
    return { summary: JSON.parse(text.text), images }
  }
  const plain = results({ step: 'read', text: '正文' }, { visual_status: 'page_changed_during_capture' })
  assert.deepEqual(await run(plain), { summary: plain, images: [] })
  assert.equal(lookups, 0)
  const multi = await run({ ok: true, per_page: {
    tab1: { results: [shot()] }, tab2: { results: [{ observation: shot('Yg==') }] },
  } })
  assert.deepEqual(multi.images, [1, 2].map(n => ({ type: 'image', attachment: ref(n) })))
  assert.equal(multi.summary.per_page.tab1.results[0].visual_index, 1)
  assert.equal(multi.summary.per_page.tab2.results[0].observation.visual_index, 2)
  assert.equal(lookups, 1)
  assert.equal(saved, 1)
  const single = await run({ ok: true, per_env: { first: { results: [shot()] } } })
  assert.equal(single.summary.per_env.first.results[0].visual_status, 'captured')
  assert.deepEqual(single.images, [multi.images[0]])
  const mixed = await run(results(shot('invalid!'), shot()))
  assert.equal(mixed.summary.per_page.tab.results[0].visual_status, 'invalid_image')
  assert.equal(mixed.summary.per_page.tab.results[1].visual_index, 1)
  assert.equal(mixed.images.length, 1)

  async function fallback(reason) {
    const click = { step: 'act', ok: true, action_sent: true }
    const { summary, images } = await run(results(click, shot()))
    assert.equal(summary.ok, true)
    const [action, observation] = summary.per_page.tab.results
    assert.deepEqual(action, click)
    assert.equal(observation.visual_status, reason)
    assert.deepEqual(observation.elements, shot().elements)
    assert(!('visual' in observation))
    assert.deepEqual(images, [])
  }
  route = undefined // session without a routed override uses agent.options
  await fallback('text_only')
  route = { provider: 'offline', model: 'unavailable' }
  await fallback('model_unavailable')
  route.model = 'unknown'
  await fallback('model_unavailable')
  assert.equal(saved, 3)
  route.model = 'vision'
  for (const saveImages of [undefined, async () => { throw Error('private diagnostics') },
    async () => [], async () => [undefined], async () => [{ ...ref(1), width: 0 }]]) {
    services.attachments = saveImages && { saveImages }
    await fallback('attachment_unavailable')
  }
  console.log(JSON.stringify({ ok: true, requests, lookups, saved }))
}

const dir = mkdtempSync(path.join(tmpdir(), 'bluebean-shot-'))
const originalFetch = global.fetch
const previousData = process.env.BLUEBEAN_DATA
process.env.BLUEBEAN_DATA = dir
writeFileSync(path.join(dir, '.lan-bridge.json'), JSON.stringify({ port: 1, token: 'test' }))
main().catch(error => { console.error(error); process.exitCode = 1 }).finally(() => {
  global.fetch = originalFetch
  if (previousData === undefined) delete process.env.BLUEBEAN_DATA
  else process.env.BLUEBEAN_DATA = previousData
  rmSync(dir, { recursive: true, force: true })
})
