// Optional integration with an extracted local DSH runtime. The page and profile
// belong to test_cursor_native. Only the disposable bridge receives HTTP traffic.
const assert = require('node:assert/strict')
const { createRequire } = require('node:module')
const path = require('node:path')

async function testScreenshots(apply, page) {
  const runtime = createRequire(process.env.BLUEBEAN_TEST_DSH_PIPELINE)
  const { executeToolBatch, ToolExecutionPipeline } = runtime('./pipeline.js')
  const { Context } = runtime('@deepseek-ai/cordis')
  const { LocalAttachmentStore } = runtime('@deepseek-ai/dsh-attachment-local')
  const { LlmRuntime, projectImagesForTextModel } = runtime('@deepseek-ai/dsh-llm')
  const { DeepSeekAdapter, resolveAdapterOptions } = runtime('@deepseek-ai/dsh-llm-deepseek')
  const ctx = new Context()
  const store = new LocalAttachmentStore(ctx, { dshHome: path.join(process.env.BLUEBEAN_DATA, 'test-dsh') })
  assert(ctx.get('attachments')?.saveImages)
  const catalog = resolveAdapterOptions({
    baseURL: 'http://127.0.0.1:1',
    models: [{ id: 'vision', inputModalities: ['text', 'image'] }, { id: 'plain', inputModalities: ['text'] }],
  })
  const llm = new LlmRuntime(ctx)
  let inline = false
  const adapter = new DeepSeekAdapter({
    options: () => catalog, resolveAttachments: () => store,
    resolveAuth: () => ({ headers: {}, credentialHeaders: {} }),
    resolveUserId: () => 'fixture',
    prepareExtensions: async () => ({ fields: {}, async accept() {} }),
    resolveFiles: () => ({ async ensureUploaded() {
      if (inline) throw Error('offline fallback')
      return { record: { fileId: 'file-fixture' } }
    } }),
  })
  llm.registerAdapter(['fixture'], adapter)
  const tools = new Map()
  apply({ tools: { register(t) { tools.set(t.name, t) } }, inject() {}, get: name => ctx.get(name) })
  const pipeline = new ToolExecutionPipeline({
    tools: { checkGuards() {} }, events: { dispatch() { return [] } },
    waterfall(...args) { return args.at(-1)() }, logger: console,
  }, tools)
  async function observe(model, tab, mode) {
    const id = 'test-' + model + '-' + mode
    const agent = { session: { id: 'fixture-chat', requestHeader: () => ({ config: { model, provider: 'fixture' } }) } }
    const args = { pages: [tab], response_format: mode, steps: [{ observe: { visual: true, limit: 4 } }] }
    const calls = [{ id, name: 'browser_task', arguments: JSON.stringify(args) }]
    const { results } = await executeToolBatch({ agent, signal: new AbortController().signal, calls }, pipeline)
    const result = results[0].result
    assert.equal(result.isError, false, result.error?.message)
    const summary = JSON.parse(result.content[0].text)
    assert.equal(summary.ok, true)
    const row = summary.per_page[tab.tab_id].results[0]
    assert(row.elements.length > 0)
    assert.equal(row.visual_status, model === 'vision' ? 'captured' : 'text_only')
    assert(!row.visual && !summary.screenshots)
    assert.equal(result.content.length, model === 'vision' ? 2 : 1)
    return [
      { role: 'user', content: [{ type: 'text', text: 'test page' }] },
      { role: 'assistant', source: { kind: 'model', model, provider: 'fixture' }, content: [{ type: 'tool-call', ...calls[0] }] },
      { role: 'tool', toolCallId: id, content: result.content },
    ]
  }
  const history = await observe('vision', page, 'compact')
  const plain = await observe('plain', page, 'full')
  const picture = history[2].content[1]
  assert.deepEqual(Object.keys(picture).sort(), ['attachment', 'type'])
  const ref = picture.attachment
  assert(ref.width > 0 && ref.height > 0 && ref.bytes > 0 && ref.attachmentId)
  const read = await store.readImage(ref)
  assert.equal(read.data.byteLength, ref.bytes)
  for (const model of ['plain', 'vision']) {
    const price = llm.imageRequestPricing('fixture', model).priceImages([picture])[0]
    assert.equal(price.visualTokens > 0, model === 'vision')
  }
  const projected = projectImagesForTextModel(history)
  assert.equal(projected[2].content[1].type, 'text')
  const original = global.fetch
  const requests = []
  global.fetch = async (url, init) => {
    assert.equal(new URL(url).origin, 'http://127.0.0.1:1')
    const body = JSON.parse(init.body)
    requests.push(body.messages.at(-1).content[0].content.filter(block => block.type === 'image'))
    const events = [
      { type: 'message_start', message: { usage: { input_tokens: 1, output_tokens: 0 } } },
      { type: 'content_block_start', index: 0, content_block: { type: 'text', text: 'ok' } },
      { type: 'content_block_stop', index: 0 },
      { type: 'message_delta', delta: { stop_reason: 'end_turn' }, usage: { output_tokens: 1 } },
      { type: 'message_stop' },
    ]
    return new Response(events.map(event => 'data: ' + JSON.stringify(event) + '\n\n').join(''),
      { headers: { 'content-type': 'text/event-stream' } })
  }
  try {
    for (const [messages, model, mode] of [[history, 'vision', 'file'], [history, 'vision', 'base64'],
      [projected, 'plain'], [plain, 'plain']]) {
      inline = mode === 'base64'
      const stream = adapter.stream({ provider: 'fixture', model, messages })
      const events = []
      for await (const event of stream) events.push(event.type)
      assert(events.includes('finish'))
      assert.equal(requests.at(-1).length, mode ? 1 : 0)
      assert.equal(requests.at(-1)[0]?.source.type, mode)
    }
    assert.equal(requests.length, 4)
  } finally {
    global.fetch = original
  }
  return ['dsh_screenshot_attachment', 'dsh_screenshot_model_switch', 'dsh_screenshot_file_and_inline',
    'dsh_screenshot_text_only']
}

module.exports = { testScreenshots }
