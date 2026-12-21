// Exercise the actual plugin with the temporary endpoint created by the test.
// No DSH conversation, model connection or existing session is needed.
const assert = require('node:assert/strict')
const {pathToFileURL} = require('node:url')

async function main() {
  const [plugin, selected, background, mode] = process.argv.slice(2)
  const {apply} = await import(pathToFileURL(plugin))
  const tools = new Map()
  apply({tools:{register(t){ tools.set(t.name, t) }}, inject(){}})
  const task = tools.get('browser_task')
  const env = 'cursor-env'
  if (mode === 'screenshots') {
    const { testScreenshots } = require('./browser_screenshot_roundtrip.cjs')
    return { checks: await testScreenshots(apply, { env, tab_id: background }) }
  }
  const execute = (args, session = 'fixture-chat') =>
    task.execute(args, {agent:{session:{id:session}}})
  const call = async (steps, tab = background, options = {}) => {
    const args = {pages:[{env, tab_id:tab}], steps, ...options}
    const reply = await execute(args)
    const text = task.output.render(args, reply)[0].text
    const failure = reply.per_page?.[tab]
    assert.equal(reply.ok, true, JSON.stringify({
      code:failure?.error_code ?? reply.error_code, error:failure?.error ?? reply.error,
      completed:failure?.results?.length, last:failure?.results?.at(-1)?.error_code
    }).slice(0,450))
    assert.deepEqual(JSON.parse(text), JSON.parse(JSON.stringify(reply)))
    assert.deepEqual(Object.keys(reply.per_page), [tab])
    return {results:reply.per_page[tab].results, bytes:Buffer.byteLength(text)}
  }
  if (mode.startsWith('cells_')) {
    const [,kind,height,width] = mode.split('_')
    const names = ['品名','库存','销量','单价','仓库','状态','款号','编码','型号','尺寸','颜色','渠道','发货','含税','退货','地区']
    const fields = Object.fromEntries(names.slice(0,Number(width)).map((name,j)=>[name,'.c'+j]))
    const expected = Array.from({length:Number(height)},(_,i)=>Array.from({length:Number(width)},(_,j)=>i+'-'+j))
    const classic = kind === 'classic'
    const steps = classic
      ? expected.flatMap((_,i)=>Object.values(fields).map(css=>({read:{selector:'#r'+i+' '+css}})))
      : [{read:{selector:'article',fields,limit:Number(height)}}]
    const samples = []
    let bytes
    for (let i = 0; i <= Number(process.env.BLUEBEAN_TEST_CONTROL_FIELDS); ++i) {
      const start = performance.now()
      const result = await call(steps)
      const elapsed = performance.now()-start
      bytes = result.bytes
      if (classic) assert.deepEqual(result.results.map(row=>row.text), expected.flat())
      else {
        assert.deepEqual(result.results[0].headers,Object.keys(fields))
        assert.deepEqual(result.results[0].rows,expected)
      }
      if (i) samples.push(Number(elapsed.toFixed(3)))
    }
    return {samples,bytes,cells:Number(height)*Number(width)}
  }
  if (mode === 'lifecycle') {
    const session_id = 'fixture-chat'
    const agent = {session:{id:session_id}}
    const page = {env,tab_id:background}
    const action = {act:{target:'保存'}}
    const submit = () => task.execute({pages:[page],steps:[action]}, {agent,callId:'submit-once'})
    const results = await Promise.all([submit(),submit()])
    assert.equal(results.filter(r=>r.ok).length,1)
    assert.equal(results.find(r=>!r.ok).error_code,'TASK_ALREADY_RECEIVED')
    assert.equal((await submit()).error_code,'TASK_ALREADY_RECEIVED')
    const endpoint = JSON.parse(require('node:fs').readFileSync(
      require('node:path').join(process.env.BLUEBEAN_DATA,'.lan-bridge.json'),'utf8'))
    const post = async (path,data,headers={})=>{
      const response = await fetch('http://127.0.0.1:'+endpoint.port+'/v1/session/'+path,
        {method:'POST',headers:{Authorization:'Bearer '+endpoint.token,...headers},body:JSON.stringify(data)})
      return response.json()
    }
    const denied = await post('task/cancel',{session_id,call_id:'a'.repeat(64),attempt_id:'b'.repeat(32)},
                              {Origin:'http://localhost:8000'})
    assert.equal(denied.ok,false)
    const until = async active => {
      const deadline = performance.now()+4000
      do {
        const {pages} = await post('page-activity',{session_id})
        if (pages.some(p=>p.tab_id===background) === active) return
        await new Promise(resolve=>setTimeout(resolve,15))
      } while (performance.now() < deadline)
      throw Error('page activity did not settle')
    }
    const controller = new AbortController()
    const waiting = task.execute({pages:[page],steps:[{wait:{ms:5000}},action]},
                                 {agent,callId:'stop-running',signal:controller.signal})
    await until(true)
    const queued = new AbortController()
    const other = task.execute({pages:[page],steps:[action]},
                               {agent,callId:'stop-queued',signal:queued.signal})
    await new Promise(resolve=>setTimeout(resolve,80))
    queued.abort()
    assert.equal((await other).ok,false)
    await until(true)
    const start = performance.now()
    controller.abort()
    assert.equal((await waiting).ok,false)
    await until(false)
    const stop_ms = performance.now()-start
    assert(stop_ms < 3000)
    const read = await call([{observe:{query:'保存'}}])
    assert.equal(read.results[0].elements.length,1)
    const checks = ['single_delivery','reject_completed_replay','deny_origin_cancel',
      'stop_queued_call','stop_active_call','usable_after_cancel']
    // Optional installed DSH scheduler. Use only the disposable local registry
    // above. The fixture has no account, model, durable conversation or hooks.
    if (process.env.BLUEBEAN_TEST_DSH_PIPELINE) {
      const {executeToolBatch,ToolExecutionPipeline} = await import(
        pathToFileURL(process.env.BLUEBEAN_TEST_DSH_PIPELINE))
      const ctx = {tools:{checkGuards(){}},events:{dispatch(){return []}},
        waterfall(...args){return args.at(-1)()}, logger:console}
      const pipeline = new ToolExecutionPipeline(ctx,tools)
      const dispatch = async (id,steps,signal=new AbortController().signal)=>{
        const args = {pages:[page],steps}
        const result = await executeToolBatch({agent, signal, calls:[
          {id,name:'browser_task',arguments:JSON.stringify(args)}
        ]},pipeline)
        assert.equal(result.results.length,1)
        assert.equal(result.results[0].callId,id)
        return result.results[0].result
      }
      const receipt = result=>{
        assert(!result.isError,result.error?.message)
        return JSON.parse(result.content[0].text)
      }
      const replay = receipt(await dispatch('submit-once',[action]))
      assert.equal(replay.error_code,'TASK_ALREADY_RECEIVED')
      const signal = new AbortController()
      const pending = dispatch('pipeline-cancel',[{wait:{ms:5000}},action],signal.signal)
      await until(true)
      signal.abort()
      assert.equal((await pending).isError,true)
      await until(false)
      const observed = receipt(await dispatch('pipeline-continue',[{observe:{query:'保存'}}]))
      assert.equal(observed.per_page[background].results[0].elements[0].name,'保存')
      checks.push('dsh_dispatch_call_identity','dsh_dispatch_cancel','dsh_dispatch_resume')
    }
    return {stop_ms,checks}
  }
  if (mode === 'ping_bench') {
    const ping = tools.get('browser_ping')
    const args = {include_tabs:true}
    const query = session => ping.execute(args, {agent:{session:{id:session}}})
    const samples = []
    const ungranted = await query('ungranted')
    assert.deepEqual(ungranted.envs, [])
    for (let i = 0; i <= Number(process.env.BLUEBEAN_TEST_CONTROL_BENCH); ++i) {
      const start = performance.now()
      const reply = await query('fixture-chat')
      const text = ping.output.render(args,reply)[0].text
      const elapsed = performance.now()-start
      assert.equal(reply.ok, true)
      assert.deepEqual(JSON.parse(text).envs.map(e=>e.env_id),[env])
      const tabs = reply.envs[0].tabs
      assert.deepEqual(tabs.filter(t=>t.selected).map(t=>t.tab_id), [selected])
      assert(tabs.some(t=>t.tab_id === background && !t.selected))
      if (i) samples.push(Number(elapsed.toFixed(3)))
    }
    return {samples}
  }
  if (mode === 'implicit_bench') {
    const samples = []
    for (let i = 0; i <= Number(process.env.BLUEBEAN_TEST_CONTROL_BENCH); ++i) {
      const start = performance.now()
      const reply = await execute({env, steps:[{observe:{query:'保存'}}]})
      const elapsed = performance.now()-start
      assert.equal(reply.ok, true)
      assert.deepEqual(Object.keys(reply.per_page), [selected])
      assert.equal(reply.per_page[selected].results[0].elements[0].name, '保存')
      if (i) samples.push(Number(elapsed.toFixed(3)))
    }
    return {samples}
  }
  if (mode === 'checks') {
    const denied = await execute({pages:[{env,tab_id:background}], steps:[{observe:{}}]}, 'ungranted')
    assert.equal(denied.ok, false)
    assert.equal(denied.scope_denied, true)
    const [a,b] = await Promise.all([call([{observe:{}}]), call([{observe:{}}])])
    assert.notEqual(a.results[0].elements[0].id, b.results[0].elements[0].id)
    assert.equal('bbox' in a.results[0].elements[0], false)
    const full = await call([{observe:{}}], background, {response_format:'full'})
    assert.equal(full.results[0].elements[0].bbox.length, 4)
    const pages = [selected,background].map(tab_id => ({env,tab_id}))
    const both = await execute({pages,steps:[{observe:{query:'保存'}}]})
    assert.equal(both.ok,true)
    for (const id of [selected,background]) {
      const elements = both.per_page[id].results[0].elements
      assert.equal(elements.length,1)
      assert.equal(elements[0].name,'保存')
    }
    const cross = await execute({pages:[pages[0]], steps:[{act:{
      id:both.per_page[background].results[0].elements[0].id
    }}]})
    assert.equal(cross.ok,false)
    const invalid = await execute({pages:[{env,tab_id:'closed'}], steps:[{observe:{}}]})
    assert.equal(invalid.ok,false)
    const implicit = await execute({env, steps:[{observe:{query:'保存'}}]})
    assert.equal(implicit.ok,true)
    assert.deepEqual(Object.keys(implicit.per_page), [selected])
    return {checks:['ungranted_session','same_tab_observations','compact_and_full','parallel_tabs',
                   'reject_cross_tab_id','reject_closed_target','implicit_selection']}
  }
  const tab = mode === 'selected' ? selected : background
  const start = performance.now()
  if (mode === 'named') {
    const form = await call([
      {type:{target:'描述',text:'BlueBean 综合测试 2026',replace:true}},
      {check:{target:{name:'启用',role:'checkbox'},checked:true}},
      {act:{target:'保存'}},
      {wait_for:{selector:'#status',text:'已保存',state:'dom'}}
    ])
    assert.equal(form.results[0].verified, true)
    return {ms:performance.now()-start, bytes:form.bytes}
  }
  const first = await call([{observe:{}}],tab)
  const observed = performance.now()
  const id = Object.fromEntries(first.results[0].elements.map(row=>[row.name,row.id]))
  const second = await call([
    {type:{id:id['描述'], text:'BlueBean 综合测试 2026', replace:true}},
    {check:{id:id['启用'], checked:true}},
    {act:{id:id['保存']}},
    {wait_for:{selector:'#status', text:'已保存', state:'dom'}}
  ],tab)
  const end = performance.now()
  assert.equal(second.results.length,4)
  if (mode !== 'baseline') {
    assert.equal(second.results[0].verified, true)
    assert.equal('typed' in second.results[0], false)
  }
  return {ms:end-start, observe_ms:observed-start, bytes:first.bytes+second.bytes}
}

main().then(result=>process.stdout.write(JSON.stringify(result))).catch(error=>{
  console.error(error)
  process.exitCode = 1
})
