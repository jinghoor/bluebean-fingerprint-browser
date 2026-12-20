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

function stripVisuals(value, images) {
  if (Array.isArray(value)) return value.map(item => stripVisuals(item, images))
  if (!value || typeof value !== 'object') return value
  const summary = {}
  for (const [key, item] of Object.entries(value)) {
    if (key === 'visual' && typeof item?.data === 'string' && typeof item?.mimeType === 'string') {
      images.push({ type: 'image', data: item.data, mimeType: item.mimeType })
      continue
    }
    summary[key] = stripVisuals(item, images)
  }
  return summary
}

const rendered = (value) => {
  const images = []
  const summary = stripVisuals(value, images)
  return [{ type: 'text', text: JSON.stringify(summary) }, ...images]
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
          + '每次observe或scroll更新本会话该页全部元素id，只用最新完整id，不猜测e0。目标可用就直接act/type，工具会检查状态和遮挡、滚动到目标。需要布局时observe({visual:true})，仅visual_status=captured可使用该图。'
          + '站内搜索优先用真实控件，把type、act提交和wait_for结果合并；除非用户给出网址或没有可用控件，不拼搜索URL。'
          + 'dom_ready后即可操作，不等整页加载。用wait_for等待准确selector/text/url，提交后确认业务结果。STALE_OBSERVATION先重新observe，PAGE_CONDITION_TIMEOUT先检查页面，不自动重放。'
          + '输入仅verified=true表示已回读核对。EDIT_NOT_VERIFIED时先检查页面格式、长度和校验状态，禁止重复输入或继续提交。'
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
      'List only the browser environments selected for THIS conversation. ' +
      'Set include_tabs:true to obtain stable tab IDs for background tasks. ' +
      'Use before a browser task only when the user needs browser interaction. ' +
      'No environments selected means browser access is disabled; ask the user to select them in 浏览器环境.',
    parameters: { type: 'object', properties: { include_tabs: { type: 'boolean' } }, additionalProperties: false },
    output: { schema: { type: 'object' }, render: (_args, value) => rendered(value) },
    async execute(args, exec) {
      return await call('/v1/session/envs', { session_id: sessionOf(exec), include_tabs: args?.include_tabs === true })
    },
  })

  ctx.tools.register({
    name: 'browser_task',
    description:
      '仅操作本对话授权的蓝豆环境。默认parallel按标签页并行，同页steps按序执行，失败即停。' +
      'env单个、targets多个或省略使用已选；["*"]仅指已选。pages:[{env,tab_id,steps}]可覆盖公共steps。' +
      '省略tab_id使用选中页；用户给出网址用pages:[{env,url}]复用或后台打开，后续goto。per_page按tab_id返回。' +
      'TAB_SELECTION_REQUIRED请用户选择，TAB_IN_USE或标签关闭就停止。不得跨页复用id。\n' +
      '步骤示例（每步一个动作）\n' +
      '• 已知控件名可用target代替id，如{type:{target:"标题",text:"示例"}},{act:{target:{name:"编辑",role:"button",row:"项目一"}}}。全名须唯一，支持within、timeout_ms；歧义先observe。\n' +
      '• {observe:{query:"保存",role:"button",limit:8}} 各参数可选。按名称/提示/标识包含匹配，role精确，viewport_only仅视口。' +
      'within传CSS限定容器，row区分同名按钮。动态控件可加timeout_ms(≤10000)等待出现并直接取id。默认48个，最多240，offset传next_offset续查。每次observe或scroll产生新的opaque id，原样复制。' +
      '需要布局用visual:true，语义不清用accessibility:true。response_format:"full"可取详细属性。\n' +
      '• {read:{selector:"article",query:"价格",limit:500}} 默认正文，可用id指定控件，offset续读。' +
      '表格/ARIA网格用{read:{selector:"table",rows:true,query,limit:20}}获取表头和行，链接列表用links:true。' +
      '原生select预览不足时{read:{id,options:true,query,offset,limit}}，首次用next_option_offset，后续用next_offset。\n' +
      '• {type:{id,text,replace:true}} 默认追加，支持富文本；要求逐字输入时typing:"keys"。{clear:{id}}，{key:{id,keys:["ENTER"]}}，' +
      '{act:{id,action:"click"}} 也可hover/focus。{check:{id,checked:true}} 支持原生及ARIA开关。' +
      '{select:{id,values:["值或标签"]}} 原生选择框，{menu_select:{id,path:["分类","子项"]}} 自定义菜单，' +
      '{date_time:{id,value:"2026-12-25"}} 用HTML格式，{range:{id,value:50}}，{drag:{from,to}}。\n' +
      '• {scroll:{delta_y:480,x,y}} 可指定滚动区域，结果自带新观察。{scroll_into_view:{id}} 或selector，' +
      '{canvas:{action:"connect",selector:"#board",from_point:[10,20],to_point:[70,90]}} 支持move/pan/zoom/edit/disconnect/cancel。\n' +
      '• {goto:{url}}，{wait_for:{selector:"#result",text:"完成",state:"visible",timeout_ms:5000}}，' +
      '可用id代替selector，支持精确url、url_contains、text_absent、value、checked、selected、expanded及stable_ms。state可选dom/visible/hidden/complete/actionable。' +
      '优先等待业务结果，禁止重放结果不明的动作。{accessibility:{limit:60}}。仅必要时{wait:{ms:200}}。\n' +
      '• 仅明确需要前台操作时mode:"sequential"，它会激活环境并返回per_env。此模式可用' +
      '{new_tab:{url}}、{switch_tab:{index}}、{close_tab:{}}、{dialog:{accept:true}}、' +
      '{upload_file:{id,path}}（用户提供的文件）、{download_wait:{wait:false}}（下载前设置、点击后再用wait:true核对）、' +
      '{clipboard:{mode:"write",text}}（仅用户要求）。弹窗需先处理再继续。',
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
    output: { schema: { type: 'object' }, render: (_args, value) => rendered(value) },
    async execute(args, exec) {
      const task = { mode: 'parallel', response_format: 'compact', ...args }
      const session_id = sessionOf(exec)
      if (exec.signal?.aborted) return { ok:false, action_sent:false, error_code:'TASK_CANCELLED' }
      try {
        return await call('/v1/session/task', { session_id, task })
      } catch {
        // The server may have committed a previous step before losing the response.
        return { ok:false, outcome_unknown:true, error_code:'TASK_RESPONSE_LOST',
          error:'未收到完整任务结果，请先核对原标签页状态，不要重放点击、提交或输入。' }
      }
    },
  })
  for (const spec of environmentTools) {
    ctx.tools.register({ name: spec.name, description: spec.description, parameters: spec.parameters,
      output: { schema: { type: 'object' }, render: (_args, value) => rendered(value) },
      execute: (args, exec) => manage(ctx, spec, args, exec) })
  }
}
