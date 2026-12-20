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
  const execute = (args, session = 'fixture-chat') =>
    task.execute(args, {agent:{session:{id:session}}})
  const call = async (steps, tab = background, options = {}) => {
    const args = {pages:[{env, tab_id:tab}], steps, ...options}
    const reply = await execute(args)
    const text = task.output.render(args, reply)[0].text
    assert.equal(reply.ok, true, text.slice(0,450))
    assert.deepEqual(JSON.parse(text), JSON.parse(JSON.stringify(reply)))
    assert.deepEqual(Object.keys(reply.per_page), [tab])
    return {results:reply.per_page[tab].results, bytes:Buffer.byteLength(text)}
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
