// lan-browser: exposes the Lan browser bridge as DSH tools.
//
// Written as plain ESM on purpose: the installed runtime loads .js plugins directly,
// and the tool object below is exactly what `defineTool()` produces (name,
// description, JSON-Schema parameters, output.schema + render, execute), so no import
// from the packaged node_modules is required.

import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { createHash, createHmac, randomUUID } from 'node:crypto'
import { registerAddons } from './addons.js'

const environmentTools = JSON.parse(readFileSync(new URL('./environment-tools.json', import.meta.url), 'utf8'))

export const name = 'lan-browser'
export const inject = ['tools']

function config() {
  const dataRoot = process.env.BLUEBEAN_DATA
  const saved = JSON.parse(readFileSync(
    dataRoot ? join(dataRoot, '.lan-bridge.json') : new URL('../.lan-bridge.json', import.meta.url),
    'utf8'))
  if (dataRoot) {
    if (!Number.isInteger(saved.port) || saved.port < 1 || saved.port > 65535 || !saved.token)
      throw new Error('蓝豆浏览器桥接服务正在初始化，请稍后重试')
    return { base: `http://127.0.0.1:${saved.port}`, token: saved.token }
  }
  return { base: process.env.LAN_BRIDGE_URL || `http://127.0.0.1:${saved.port}`,
    token: process.env.LAN_BRIDGE_TOKEN || saved.token }
}

function sessionOf(exec) {
  const id = exec?.agent?.session?.id
  if (typeof id !== 'string' || !id) throw new Error('Browser tools require a DSH session')
  return id
}

async function call(path, body, signal) {
  const {base, token} = config()
  const response = await fetch(`${base}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(body ?? {}),
    // A transport timeout does not prove a mutation failed: never auto-retry.
    signal: AbortSignal.any([AbortSignal.timeout(path === '/v1/session/task' ? 180000 : path === '/v1/session/manage' ? 90000 : path === '/v1/addon-host' ? 60000 : 15000), ...(signal ? [signal] : [])]),
  })
  // A broken/HTML response after execute is an unknown outcome, not a failed write.
  const payload = await response.json()
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) throw new Error('Invalid bridge response')
  if (!response.ok && payload.ok === undefined) {
    return { ok: false, status: response.status, error: payload }
  }
  return payload
}

const rendered = value => [{ type: 'text', text: JSON.stringify(value) }]

function validImageRef(ref) {
  return typeof ref?.attachmentId === 'string' && ref.attachmentId.length > 0 &&
    typeof ref.mediaType === 'string' && ref.mediaType.startsWith('image/') &&
    [ref.width, ref.height, ref.bytes].every(n => Number.isSafeInteger(n) && n > 0)
}

// DSH snapshots the execution value before calling the synchronous renderer.
// Only the attachment store can issue references usable by history and compaction.
function takeScreenshots(reply) {
  const shots = []
  delete reply.screenshots
  for (const group of [reply.per_page, reply.per_env]) {
    for (const page of Object.values(group ?? {})) {
      if (!Array.isArray(page?.results)) continue
      for (const step of page.results) {
        for (const row of [step, step?.observation]) {
          if (!row || (!row.visual && row.visual_status !== 'captured')) continue
          const { visual } = row
          delete row.visual
          if (row.visual_status !== 'captured') continue
          row.visual_status = 'invalid_image'
          if (typeof visual?.data !== 'string' || !visual.data || typeof visual.mimeType !== 'string') continue
          const data = Buffer.from(visual.data, 'base64')
          if (data.length && data.toString('base64') === visual.data)
            shots.push({ row, input: { data, mediaType: visual.mimeType } })
        }
      }
    }
  }
  return shots
}

async function prepareScreenshots(ctx, exec, reply, signal) {
  const shots = takeScreenshots(reply)
  if (!shots.length) return reply
  const withoutImages = reason => {
    for (const { row } of shots) row.visual_status = reason
    return reply
  }
  // A failed optional screenshot must never turn a completed click into a lost response.
  try {
    const route = exec.agent?.session?.requestHeader?.()?.config
    const provider = route?.provider ?? exec.agent?.options?.provider
    const model = route?.model ?? exec.agent?.options?.model
    if (!provider || !model || signal.aborted) return withoutImages('model_unavailable')
    const info = await ctx.get('llm')?.resolveModelInfo(provider, model, signal)
    if (!Array.isArray(info?.inputModalities)) return withoutImages('model_unavailable')
    if (!info.inputModalities.includes('image')) return withoutImages('text_only')
  } catch {
    return withoutImages('model_unavailable')
  }
  try {
    const store = ctx.get('attachments')
    if (!store?.saveImages || signal.aborted) return withoutImages('attachment_unavailable')
    const refs = await store.saveImages(shots.map(shot => shot.input))
    if (signal.aborted || !Array.isArray(refs) || refs.length !== shots.length || !refs.every(validImageRef))
      return withoutImages('attachment_unavailable')
    reply.screenshots = refs
    shots.forEach(({ row }, index) => {
      row.visual_status = 'captured'
      row.visual_index = index + 1
    })
  } catch {
    return withoutImages('attachment_unavailable')
  }
  return reply
}

function renderTask(_args, value) {
  const { screenshots, ...summary } = value
  const images = Array.isArray(screenshots) && screenshots.every(validImageRef) ? screenshots : []
  // Older execution values can also be re-rendered. Never put their base64 in text.
  const text = JSON.stringify(summary, (key, item) => {
    if (key === 'visual' && item?.data !== undefined) return undefined
    if (key === 'visual_status' && item === 'captured' && !images.length) return 'attachment_unavailable'
    return item
  })
  return [{ type: 'text', text }, ...images.map(attachment => ({ type: 'image', attachment }))]
}

function managementResult(reply, request_id, recovered = false) {
  if (!reply.result) return reply
  if (recovered && reply.result.sensitive_result_delivered) return {ok:false,request_id,
    error_code:'SENSITIVE_RESULT_NOT_REPLAYED',error:'敏感操作已完成，但原响应丢失；密钥不会从历史重发，再次读取需要新的用户确认。'}
  return { ...reply.result, request_id, operation_status:reply.status,
    warnings:reply.warnings || [], ...(reply.outcome_unknown ? {outcome_unknown:true} : {}),
    ...(recovered ? {transport_recovered:true} : {}) }
}

function changeDescription(change) {
  const operations = { create:'新建', edit:'编辑', delete:'删除', open:'打开', fill:'填写', check:'检查登录',
    credential:'读取凭据', totp:'读取验证码', confirm:'记录登录确认', apply:'执行导入', retry:'重试未完成项',
    source:'读取原始输入', discard:'清除任务记录', cancel:'停止任务', import_accounts:'导入账号' }
  const fields = { env_id:'编号', display_name:'名称', group:'分组', tags:'标签', notes:'备注', proxy:'代理',
    expected_exit_ip:'预期出口IP', locale:'区域语言', accept_languages:'请求语言', fingerprint_seed:'指纹身份',
    start_url:'首次页面', homepage:'主页', platform_id:'平台', platform:'平台名称', login:'登录账号', username:'用户名',
    url:'网站地址', site:'站点', label:'备注', password:'密码', otp_secret:'2FA密钥',
    password_action:'密码', otp_secret_action:'2FA密钥' }
  if (change.batch) return `${{environments:'环境',proxies:'代理',accounts:'账号'}[change.batch] || '批量'}导入：${change.rows} 行，${operations[change.operation] || '处理任务'}`
  const target = [change.name || change.env_id, change.platform, change.login].filter(Boolean).join(' / ')
  const names = [...new Set((change.fields || []).map(k => fields[k] || '配置字段'))]
  return [target, operations[change.operation] || (change.account_id === 'new' ? '新增账号' : '修改账号'),
    names.length ? '涉及：'+names.join('、') : '', change.count != null ? `${change.count} 个账号` : ''].filter(Boolean).join('；')
}

async function manage(ctx, spec, args, exec) {
  const session_id = sessionOf(exec)
  const request_id = createHash('sha256').update(JSON.stringify([session_id, spec.name, exec.callId || randomUUID()])).digest('hex')
  const base = { session_id, request_id }
  let executing = false
  try {
    const plan = await call('/v1/session/manage', { ...base, phase: 'prepare', tool: spec.name, arguments: args }, exec.signal)
    if (spec.name === 'environment_operation_status') return plan
    if (plan.status === 'complete') return managementResult(plan,plan.request_id)
    if (!plan.ok || plan.status !== 'prepared') return plan
    let approval_grant
    if (plan.requires_approval) {
      const approval = ctx.get('approval')
      let outcome = 'unavailable'
      const promptsDisabled = approval?.effectivePolicy?.(exec.agent.session) === 'never'
      if (approval && exec.agent && !exec.signal?.aborted) {
        const details = (plan.changes || []).slice(0,12).map(changeDescription)
        const reason = [plan.summary, ...plan.risks.map(r => r.message), ...details, ...(plan.warnings || [])].join('\n')
        outcome = await approval.request({ agent: exec.agent, toolName: spec.name, callId: exec.callId,
          reason, displayReason: reason, signal: exec.signal })
      }
      if (outcome !== 'allowed-once' || exec.signal?.aborted) {
        await call('/v1/session/manage', { ...base, phase: 'cancel' }).catch(() => {})
        return { ok: false, request_id, approval_required: true, approval_outcome: outcome,
          error: promptsDisabled ? '本会话关闭了操作确认，因此风险操作被自动拒绝；请由用户开启DSH询问确认后重试。'
            : outcome === 'unavailable' ? '当前DSH没有可用的用户确认通道，未执行风险操作。' : '用户未批准或取消了此操作，未执行。' }
      }
      approval_grant = createHmac('sha256', config().token)
        .update(JSON.stringify([session_id, request_id, plan.digest, 'allow'])).digest('hex')
    }
    if (exec.signal?.aborted) return { ok: false, request_id, error: '操作已取消，未提交执行。' }
    executing = true
    const reply = await call('/v1/session/manage', { ...base, phase: 'execute', ...(approval_grant ? { approval_grant } : {}) }, exec.signal)
    return managementResult(reply,request_id)
  } catch {
    // Do not expose parser/network exception messages: they may contain secrets.
    if (executing && !exec.signal?.aborted) {
      try {
        const state = await call('/v1/session/manage',{...base,phase:'status'},AbortSignal.timeout(4000))
        if (state.status === 'complete') return managementResult(state,request_id,true)
        if (state.status === 'uncertain') return state
        if (state.status === 'executing') return {ok:false,request_id,operation_status:'executing',outcome_unknown:true,
          next_action:{tool:'environment_operation_status',arguments:{request_id}},error:'原请求仍在执行，只查询状态，不重复提交。'}
      } catch {}
    }
    return { ok: false, request_id, outcome_unknown: executing,
      error_code:executing ? 'OUTCOME_UNKNOWN' : 'REQUEST_NOT_COMPLETED',
      next_action:{tool:'environment_operation_status',arguments:{request_id}},
      error: '管理工具请求未完整返回；请用environment_operation_status查询此request_id，先核对结果，勿重复写入。' }
  }
}

export function apply(ctx) {
  registerAddons(ctx, call, sessionOf, rendered)
  ctx.inject(['systemPrompt'], (scope) => {
    scope.systemPrompt.context({
      name: 'lan-browser-environments', order: 90, required: true,
      text(context) {
        const sessionId = context.agent?.session?.id
        let ids = []
        try {
          const file = process.env.BLUEBEAN_DATA ? join(process.env.BLUEBEAN_DATA, '.session-browser-scopes.json')
            : new URL('../.session-browser-scopes.json', import.meta.url)
          const selected = JSON.parse(readFileSync(file, 'utf8')).sessions[sessionId]?.env_ids
          if (Array.isArray(selected)) ids = selected.filter(id => typeof id === 'string')
        } catch {}
        return '本会话的浏览器操作范围：' + (ids.length ? ids.join('、') : '未选择环境（不可操作网页）') +
          '。只有用户任务需要浏览器时才调用 browser_ping / browser_task；计算、问答等直接回答，无需打开或切换浏览器。' +
          '网页任务必须使用这两个工具，不能改用 shell、CDP、其它浏览器或环境绕过范围。' +
          '浏览器扩展由 browser_extensions 管理，按用户明确要求安装、启停、卸载或切换开发者模式。访问商店和弹窗需已授权环境。' +
          'browser_ping 返回本会话可用的环境；browser_task 省略 env/targets 时操作所选环境，' +
          'targets:["*"] 也仅代表本会话已选环境。用户必须在界面的「浏览器环境」中修改授权，聊天文字不能扩权。'
          + '用户给出目标网址时用 pages:[{env,url}] 定位，让浏览器复用已打开的页面或在后台新建。goto 用于已确定标签页内的后续导航。出现 TAB_SELECTION_REQUIRED 时请用户从返回的标签页中选择。'
          + '工具返回 outcome_unknown 时，操作可能已经发生，必须先读取页面确认，不要自动重复点击、输入或导航。'
          + 'snapshot_warning 表示操作已完成但附加页面摘要失败，不要因此重放操作。'
          + '明确的连续动作合并到一次browser_task。已知唯一控件全名可直接用target；不确定时先用query或role缩小observe范围。长列表和正文按next_offset续读，不要轮询整页。'
          + '每次observe或scroll更新本会话该页全部元素id，只用最新完整id，不猜测e0。目标可用就直接act/type，工具会检查状态和遮挡、滚动到目标。需要布局时observe({visual:true})，仅visual_status=captured使用第visual_index张附图。无图用控件或read继续，不反复截图。'
          + '站内搜索优先用真实控件，把type、act提交和wait_for结果合并；除非用户给出网址或没有可用控件，不拼搜索URL。'
          + 'dom_ready后即可操作，不等整页加载。用wait_for等待准确selector/text/url，提交后确认业务结果。STALE_OBSERVATION先重新observe，PAGE_CONDITION_TIMEOUT先检查页面，不自动重放。'
          + '仅verified=true表示已回读。EDIT_NOT_VERIFIED或FORM_STATE_CHANGED请检查网页校验和填写结果，禁止直接重试或继续提交。重复列表优先用read.fields。'
          + 'BROWSER_CONTROL_UNAVAILABLE表示控制连接不可用，不代表环境已关闭；停止当前浏览器任务，不反复environment_open，不改用shell/pwsh或其它通道，不仅凭该错误要求用户重启电脑。'
          + '环境和账号代理管理必须使用environment_*工具，不要用页面点击配置表单。可查询、新建/编辑/删除环境、管理多账号、真实代理测试、批量导入、备份恢复，并可用environment_fingerprint读取单个环境的浏览器身份、设备、语言、字体、WebGL和网络落地信息；该工具不读取Cookie、密码、2FA或网站登录数据。常见平台直接用facebook/instagram/tiktok/x/amazon；不熟悉的平台或CSV格式再查environment_catalog，不必每次重复查目录。'
          + '用户未指定名称时，新建环境省略env_id和display_name，由蓝豆自动命名。同时保存账号用一次environment_save(initial_accounts:[{platform_id,login,...}])。编辑用返回的env_id/revision及账号revision，只提交要改的字段。成功响应已读回验证，跨轮或冲突时再读取最新版本。'
          + '两个及以上环境的代理检测使用一次environment_proxy_job start(env_ids)。批量新建用environment_import preview(generate:{count})→apply，用户要求连续编号时才加prefix和start。接口会短暂等待小批次返回最终结果。'
          + '列表按准确名称query或env_ids筛选；一旦返回多个同名候选，直接列编号询问用户，不再逐个get，不猜测操作。普通问答不调用任何environment_*或浏览器工具。'
          + 'browser_ping返回env_ids为空时，只提示用户在本会话选择环境；不得尝试environment_open或反复查列表来替代授权。'
          + '管理配置不等于操作网页，也不会自动扩大会话浏览器授权；新建环境后如需网页操作，仍须用户在选择器授权。'
          + '批量创建/代理/账号导入必须preview检查invalid=0后apply；task_complete=true时按all_succeeded和逐项结果报告。未完成按next_action查询，可设置wait_ms:5000；不要紧密重复轮询、不要把任务已启动说成全部成功。'
          + '风险操作由工具调用DSH原生用户确认；不可用时停止该操作，不能改用shell、原始HTTP、本机令牌、脚本或其它工具绕过。'
          + '账号密码、2FA和迁移密码不要在回答里复述；优先用accounts的fill本机填写，只有用户明确需要才读取credential/totp。'
          + 'environment_accounts的open/fill/check会自动激活并选定当前会话的账号，fill无需先调用environment_open。后续browser_task用父env_id接续此账号，不受其它会话或界面切换影响；同一环境的多个账号逐个选定后操作。'
          + '错误按error_code和next_action处理；REVISION_CONFLICT先get最新资料，仅重提用户要求的字段，保留他人修改。账号部分成功只重试失败行，不重新创建整个环境。'
          + '超时或outcome_unknown必须用environment_operation_status及列表/批量状态核实；uncertain时不得自动重复写入。transport_recovered表示原请求已读回确认，不能再执行一次。'
      },
    })
  })
  ctx.tools.register({
    name: 'browser_ping',
    description:
      '仅列出本会话已选环境。需要标签页ID时用include_tabs:true。未选时请用户在「浏览器环境」中授权。',
    parameters: { type: 'object', properties: { include_tabs: { type: 'boolean' } }, additionalProperties: false },
    output: { schema: { type: 'object' }, render: (_args, value) => rendered(value) },
    async execute(args, exec) {
      return await call('/v1/session/envs', { session_id: sessionOf(exec), include_tabs: args?.include_tabs === true })
    },
  })

  ctx.tools.register({
    name: 'browser_task',
    description:
      '仅操作本对话授权环境。默认parallel按页并行，同页steps顺序执行，失败即停。env单个或targets多个，省略或["*"]仅指已选。' +
      'pages:[{env,tab_id,steps}]可覆盖公共steps，省略tab_id用选中页。用户给网址用{env,url}复用或后台打开。per_page按tab_id返回。' +
      'TAB_SELECTION_REQUIRED请用户选页，TAB_IN_USE或关闭时停止。每步一个动作。\n' +
      '已知唯一全名用target代替id，如{type:{target:"标题",text:"示例"}},{act:{target:{name:"编辑",role:"button",row:"项目一"}}}。' +
      '歧义先{observe:{query:"保存",role:"button",limit:8}}。可选within(CSS)、timeout_ms≤10000、viewport_only、visual:true、accessibility:true。' +
      '观察或滚动后只用该页最新opaque id。默认48，最多240，offset传next_offset续查。response_format:"full"取详情。\n' +
      '正文{read:{selector,query,offset,limit}}或指定id。读同源子页或开放Shadow DOM时，selector配context_id传该区域最新控件id。重复卡片优先{read:{selector:".card",fields:{名称:".name",价格:".price"},limit:50}}，' +
      '按headers读rows，null核对issues。表格用rows:true，链接links:true，下拉options:true，续读用next_option_offset或next_offset。\n' +
      '{type:{id,text,replace:true}}默认追加，可typing:"keys"。{clear:{id}}、{key:{id,keys:["ENTER"]}}、{act:{id,action:"click"}}可hover/focus、' +
      '{check:{id,checked:true}}、{select:{id,values:["值或标签"]}}、{menu_select:{id,path:["分类","子项"]}}、{date_time:{id,value}}、{range:{id,value}}、{drag:{from,to}}。' +
      '{scroll:{delta_y:480,x,y}}自带观察，{scroll_into_view:{id}}或selector。canvas支持move/pan/zoom/edit/connect/disconnect/cancel。\n' +
      '{goto:{url}}、{wait_for:{selector:"#result",text:"完成",state:"visible",timeout_ms:5000}}。可换id，支持url、url_contains、text_absent、value、checked、selected全量、expanded、stable_ms。' +
      'state取dom/visible/hidden/complete/actionable。结果不明勿重放。仅前台需要mode:"sequential"返回per_env，可用new_tab、switch_tab、close_tab、dialog、upload_file（用户提供）、download_wait、clipboard（仅用户要求）。',
    parameters: {
      type: 'object',
      properties: {
        env: { type: 'string', description: 'single environment id' },
        targets: {
          type: 'array',
          items: { type: 'string' },
          description: 'selected environment ids, or ["*"] for this conversation selection only',
        },
        mode: { type: 'string', enum: ['parallel', 'sequential'] },
        response_format: { type: 'string', enum: ['compact', 'full'] },
        pages: { type: 'array', maxItems: 32, items: {
          type: 'object', required: ['env'], additionalProperties: false,
          properties: {
            env: { type: 'string' }, tab_id: { type: 'string' }, url: { type: 'string' },
            steps: { type: 'array', items: { type: 'object' } },
          },
        } },
        steps: { type: 'array', items: { type: 'object' } },
      },
      additionalProperties: false,
    },
    output: { schema: { type: 'object' }, render: renderTask },
    async execute(args, exec) {
      const task = { mode: 'parallel', response_format: 'compact', ...args }
      const session_id = sessionOf(exec)
      if (exec.signal?.aborted) return { ok:false, action_sent:false, error_code:'TASK_CANCELLED' }
      // Stable across delivery retries, unique per HTTP attempt. A second
      // attempt cannot cancel the first one or receive its previous response.
      const call_id = createHash('sha256').update(JSON.stringify([
        session_id, 'browser_task', exec.callId || randomUUID()
      ])).digest('hex')
      const ticket = { session_id, call_id, attempt_id:randomUUID().replaceAll('-', '') }
      const timeout = AbortSignal.timeout(180000)
      const signal = exec.signal ? AbortSignal.any([timeout, exec.signal]) : timeout
      let stopping
      const cancel = () => {
        stopping ??= call('/v1/session/task/cancel', ticket, AbortSignal.timeout(3000)).catch(() => null)
      }
      signal.addEventListener('abort', cancel, {once:true})
      let reply
      try {
        reply = await call('/v1/session/task', { ...ticket, task }, signal)
      } catch {
        if (signal.aborted) {
          cancel()
          await stopping
          return { ok:false, outcome_unknown:true, error_code:timeout.aborted ? 'TASK_TIMEOUT' : 'TASK_CANCELLED',
            error:'已请求停止，请核对已完成的步骤，不要重放点击、提交或输入。' }
        }
        // The server may have committed a previous step before losing the response.
        return { ok:false, outcome_unknown:true, error_code:'TASK_RESPONSE_LOST',
          error:'未收到完整任务结果，请先核对原标签页状态，不要重放点击、提交或输入。' }
      } finally {
        signal.removeEventListener('abort', cancel)
      }
      return prepareScreenshots(ctx, exec, reply, signal)
    },
  })
  for (const spec of environmentTools) {
    ctx.tools.register({ name: spec.name, description: spec.description, parameters: spec.parameters,
      output: { schema: { type: 'object' }, render: (_args, value) => rendered(value) },
      execute: (args, exec) => manage(ctx, spec, args, exec) })
  }
}
