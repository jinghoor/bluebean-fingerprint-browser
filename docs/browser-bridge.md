# DSH 自研浏览器桥

`browser_task` 只操作当前 DSH 会话获准使用的环境。不同标签页可以并行执行，同一标签页按队列依次执行。一次任务中，每页的步骤按顺序运行，某一步失败会停止该页后续步骤。

## 用更少的调用完成表单

已知唯一控件全名时，可以直接用 `target`。下面的示例使用当前授权环境中已选中的标签页。多个环境同时获准时，请用 `env` 指定其中一个。需要锁定具体页面时，使用 `pages: [{env, tab_id}]`。用户明确给出网址时可用 `pages: [{env, url}]` 复用或打开页面。

```json
{
  "env": "demo",
  "steps": [
    {"type": {"target": "描述", "text": "本次修改", "replace": true}},
    {"check": {"target": {"name": "启用", "role": "checkbox"}, "checked": true}},
    {"act": {"target": {"name": "保存", "role": "button", "within": "form"}}},
    {"wait_for": {"selector": "#status", "text": "已保存", "state": "dom"}}
  ]
}
```

- `target` 接受名字或包含 `name` 的对象。名称按规范化后的完整文本匹配，区分大小写。可选 `role`、`row`、`within` 和 `timeout_ms`。其中 `row` 为观察返回的行提示，`within` 为 CSS 选择器。默认最多等 800 毫秒让目标出现，上限为 10 秒。
- `act`、`type`、`clear`、`check`、`key`、`read`、`select`、`range`、`date_time`、`menu_select` 和 `scroll_into_view` 支持用 `target` 代替 `id`。同一步只提供一种定位方式。按名称查找不会替换外部可用的观察编号。
- 出现多个匹配时返回 `TARGET_AMBIGUOUS`，没有匹配时返回 `TARGET_NOT_FOUND`。先通过 `observe` 核对目标，再限定区域或行。例如 `{"act":{"target":{"name":"编辑","row":"项目31"}}}`。
- `type` 默认追加，`replace:true` 替换原文。默认整段输入，页面需要逐字符事件时可指定 `typing:"keys"`。只有 `verified:true` 表示输入内容通过回读，它不能证明服务端已保存。提交后仍需核对业务结果。

## 查询与分页

| 需求 | 步骤示例 |
| --- | --- |
| 动态加载的按钮 | `{"observe":{"query":"保存","role":"button","limit":8,"timeout_ms":1500}}` |
| 只看当前区域 | `{"observe":{"within":"#orders","viewport_only":true}}` |
| 查看正文中关键词附近的内容 | `{"read":{"selector":"article","query":"到货","limit":400}}` |
| 读取去重的网页链接 | `{"read":{"selector":"main","links":true,"limit":20}}` |
| 批量读取商品卡片 | `{"read":{"selector":"article.product","fields":{"品名":".name","价格":".price"},"limit":50}}` |
| 获取 HTML 表格或 ARIA 网格的表头与行 | `{"read":{"selector":"table","rows":true,"query":"项目31"}}` |
| 筛选原生下拉框中的选项 | `{"read":{"target":"所在城市","options":true,"query":"杭州"}}` |
| 等待单页应用显示结果 | `{"wait_for":{"selector":"#result","url_contains":"/orders","text_absent":"加载中","text":"已完成","state":"dom"}}` |

DSH 插件默认请求 `response_format:"compact"`，每次观察默认返回最多 48 个控件。直接使用桥的其他调用方默认使用 `full`，每次观察默认返回最多 160 个控件。两种格式都可显式指定 `limit`，单次观察上限为 240。紧凑格式只预览前 12 个下拉选项。

控件列表有下一页时，把 `next_offset` 传给下次 `observe` 的 `offset`。读取下拉选项时，如需续接未筛选的预览，把 `next_option_offset` 传给 `read.offset`。如果要改用关键词筛选选项，请从 `offset:0` 开始。之后把各次返回的 `next_offset` 传给下一次请求的 `offset`。分页时保持筛选条件一致。

每次公开的 `observe` 或 `scroll` 会更新当前会话、当前环境、当前标签页的观察编号。只把最新编号原样用于对应页面。需要布局证据时用 `visual:true`，仅在 `visual_status` 为 `captured` 时使用截图。需要语义树时用 `accessibility:true`。按名称定位可穿过同源 iframe 和开放的 Shadow DOM。跨源 iframe、关闭的 Shadow DOM、仅在画布内绘制的控件和未挂载的虚拟行需要分别处理。虚拟列表可先滚动到附近，再查看最新结果。

对于正在实时预览的后台标签页，桥会在滚动前等浏览器绘制一帧。这样可以让网页自行回顶后的滚动位置生效。预览降帧时这一步会变慢。如果页面在等待中跳转、调整尺寸或未完成绘制，收到 `SCROLL_VIEW_CHANGED` 后应重新观察。选中的标签页仍使用平滑滚动。滚动后的控件以本次 `observation` 为准。

### DSH 中的网页截图

模型是否接收截图取决于当前会话所选渠道和模型声明的 `inputModalities`。插件只在其中包含 `image` 时调用 DSH 的 `attachments.saveImages` 保存截图。工具结果的 `visual_index` 从 1 开始，按顺序对应本次返回的附图。每个图片块采用 `{type: "image", attachment: ref}`，便于重新打开对话、切换模型和计算上下文用量。桥与插件之间的原始图片数据不会写入工具文本。

如果渠道只声明文字输入，插件返回 `visual_status: "text_only"`。能力查询失败、图片无效或附件保存失败时，分别返回 `model_unavailable`、`invalid_image` 或 `attachment_unavailable`。保留同一次调用的控件、坐标和操作结果，正文可继续用 `read` 获取。不要因为缺少图片而重复提交已执行的动作。

## 重复列表与批量读取

同一页面重复出现结构相近的卡片时，用 `read.selector` 指定每一行，用 `fields` 填写列名及行内的 CSS 选择器。下面一次取出最多 50 行。用 `:scope` 可以读取整行文本。

```json
{
  "steps": [
    {
      "read": {
        "selector": ".order-list > article",
        "fields": {"订单": ".order-number", "商品": ".title", "状态": ".status"},
        "limit": 50,
        "offset": 0
      }
    }
  ]
}
```

- 读取同源 iframe 或开放 Shadow DOM 内的列表时，先观察该区域的控件。将它的完整最新编号作为 `context_id` 与 `selector` 一起传给 `read`。选择器从该控件所在的文档或 ShadowRoot 开始查找，支持正文、表格、链接和分列读取。不要同时传 `id`。控件失效时重新观察。不会改读外层同名列表，也不能通过它读取跨域框架或封闭的 Shadow DOM。
- 同一次读取中的所有列来自同一个页面快照。按 `headers` 的顺序解释 `rows`。可指定 1–16 列，默认 20 行，上限 100 行。每格最多 400 个 UTF-16 代码单元，每批最多 8,000 个。出现 `truncated_cells` 时可单独读取完整字段。
- 隐藏行会跳过，找不到或不可见的单元格为 `null`。选择器命中多个元素、密码框、一次性验证码等敏感字段也返回 `null`。检查 `issues` 计数和 `issue_cells` 中前 12 个问题单元格的行号、列号和原因。行列从本批次的 0 开始。
- `query` 在所选列中筛选。将 `next_offset` 传给下一次请求。列表在两次读取之间可能变化，跨批次合并时应保留稳定业务编号。仅能读取已挂载的元素。虚拟列表需边滚动边读取。
- 后台任务中相邻的简单 `read` 会按顺序合并，每批最多 128 个。单个读窗口须提供 `selector`，可附 `offset`、`query`、`limit`（最多 2,000）。每步仍返回独立结果并记入审计。要在两次读取之间等待页面变化，显式加入 `wait_for`。观察、等待、导航和写入都将结束当前批次。

## 目标复核与停止任务

- 控件名称和链接在输出中可能被缩短。执行前会在本机核对完整名称、链接目标、行标识和表单提交地址。重复 ID、动态换行和父子控件重叠时，桥会重新检查实际命中点。只要无法确认原目标，就会停止这一步。单页应用更换 URL 后需重新观察，即使新页面沿用同一按钮。对普通输入框和文本区，还会在写入前核对原值，防止覆盖观察之后的更改。
- 静止控件可利用 650 毫秒内的匹配观察检查布局稳定性。位置、页面、勾选状态发生变化或短暂不可操作时，重新等待稳定。显式 `stable_ms` 仍按请求执行。后台标签页首次移动鼠标时按需启用 Chromium 自带的低延迟输入，保留鼠标悬停与真实点击。
- 同一任务内，提交前会再次核对已经验证的普通输入、勾选及下拉框值。敏感输入只做原有的即时回读。收到 `FORM_STATE_CHANGED` 时先核对表单，不直接提交。每次明确点击或 Enter 会结束这一组复核。等待多选框使用 `wait_for.selected`，填写全部预期选项值，顺序不限。
- Windows 读取器短暂占用审计日志时，桥只重试打开文件，等待时间合计最多 140 毫秒。写入中途失败会停止，网页操作不会随日志重新执行。
- 插件将 DSH 调用编号和独立请求编号随任务发送。桥进程在同一会话内记住最近 10 分钟最多 4,096 个已结束的调用编号，不保存其请求或返回正文。收到 `TASK_ALREADY_RECEIVED` 时核对原页面。重启服务、超出保存范围或 DSH 分配新调用编号后，不能依靠该机制去重。
- 取消和超时会通知桥停止对应请求。单独停止某一页不会取消其他页。正在处理的浏览器事件可能已经生效，取消无法撤销它们。出现 `TASK_CANCELLED`、`TASK_TIMEOUT`、`TASK_RESPONSE_LOST` 或 `outcome_unknown` 时，先核对实际状态再决定下一步。
- 后台保留最多 128 个空闲页面的最近观察。新任务到达时清理超过 30 分钟未使用的页面缓存。前台模式切换会话后也需要重新观察。

## 失败处理与兼容

- `STALE_OBSERVATION`、`TARGET_MOVED` 或 `EDIT_FOCUS_CHANGED` 表示页面或目标已变化，重新观察后再决定下一步。
- `EDIT_NOT_VERIFIED` 或 `outcome_unknown:true` 表示需要先核对当前页面。不要自动重发点击、输入、提交或导航。`snapshot_warning` 表示额外摘要失败，已完成动作仍可能生效。
- `TAB_SELECTION_REQUIRED` 需要用户确定目标标签页。收到 `TAB_IN_USE` 或页面关闭提示时停止该页任务。遇到 `BROWSER_CONTROL_UNAVAILABLE` 应先恢复控制连接。
- 新版内核在本机自动化服务上提供只读 `tab_catalog` 和 `tab_status` 查询。前者用于选择当前页或精确匹配网址，一次最多查询 32 个已授权的实际环境，超过大小上限时会重新获取完整列表。后者用于核实具体标签页。桥先通过原生环境列表确认协议和端口。每次输入仍检查会话授权和实时归属。旧内核或传输中断时重新获取原生列表，归属不符时停止。结果不明的写操作不会切换通道重试。
- 蓝豆 1.1.4 的安装包通过本地 Python 依赖扫描收集任务控制模块。完整构建还需应用仓库内的 Chromium 补丁并重新编译内核。

## 本地验证

在项目根目录设置 `BLUEBEAN_TEST_CHROME` 和 `BLUEBEAN_TEST_NODE`，分别指向测试用浏览器及 Node 可执行文件。下列命令均使用本地测试页面，插件链路使用临时授权和临时目录，不需要模型密钥。桌面测试需要 Windows。

要同时验证图片在 DSH 中的处理流程，将 `BLUEBEAN_TEST_DSH_PIPELINE` 指向本机测试副本的 `@deepseek-ai/dsh-tools/lib/pipeline.js`，并设置 `BLUEBEAN_TEST_DSH_IMAGES=1`。测试副本需包含同版本的附件服务、Sharp 原生依赖、LLM 和 DeepSeek 适配器。测试从真实标签页截取图片，通过本地模拟的模型接口检查文字模式、图片模式、模型切换计价、文件引用和内嵌图片两种请求格式。

```powershell
python -B -m unittest verify.test_browser_control verify.test_browser_results verify.test_page_readiness verify.test_session_browser_scope
& $env:BLUEBEAN_TEST_NODE verify/test_environment_agent_plugin.cjs
& $env:BLUEBEAN_TEST_NODE verify/test_browser_screenshots.cjs
python -B verify/bench_browser_tasks.py --samples 31 --output .work/browser-bench
python -B verify/bench_browser_control.py --samples 31 --rounds 5 --output .work/control-bench
$env:BLUEBEAN_TEST_BRIDGE_SAMPLES = "31"
$env:BLUEBEAN_TEST_CONTROL_BENCH = "41"
$env:BLUEBEAN_TEST_CONTROL_FIELDS = "11"
$env:BLUEBEAN_TEST_STATUS_BURST = "4000"
$env:BLUEBEAN_TEST_CONTROL_GRID = "1"
$env:BLUEBEAN_TEST_CONTROL_WINDOWS = "1"
python -B verify/test_cursor_native.py
Remove-Item Env:BLUEBEAN_TEST_BRIDGE_SAMPLES
Remove-Item Env:BLUEBEAN_TEST_CONTROL_BENCH
Remove-Item Env:BLUEBEAN_TEST_CONTROL_FIELDS
Remove-Item Env:BLUEBEAN_TEST_STATUS_BURST
Remove-Item Env:BLUEBEAN_TEST_CONTROL_GRID
Remove-Item Env:BLUEBEAN_TEST_CONTROL_WINDOWS
$env:BLUEBEAN_TEST_PREVIEW_CYCLES = "40"
python -B verify/test_cursor_native.py
Remove-Item Env:BLUEBEAN_TEST_PREVIEW_CYCLES
$env:BLUEBEAN_TEST_WINDOW_CYCLES = "100"
python -B verify/test_cursor_native.py
Remove-Item Env:BLUEBEAN_TEST_WINDOW_CYCLES
```

`bench_browser_tasks.py` 在无头浏览器中比较页面操作，并模拟窗口归属，跳过原生光标和审计。可用 `--source` 选择另一份源码，使用 `--baseline` 记录旧版不支持的功能。安装 `tokenizers` 后，传入 `--tokenizer <tokenizer.json>` 可统计插件渲染文本及工具描述的 Token。输出的 `sizes` 对应单次渲染。控件编号会随机变化，比较版本时建议查看 `token_stats` 里去除预热后最多 31 个样本的中位数。表单的 `form_total` 先将每轮观察和操作结果相加，再计算中位数。统计不含模型推理、对话历史、图片和网络等待。

`bench_browser_control.py` 增加页面变化、误点、回读、分列提取和动态加载测试。使用旧版源码时可加 `--classic --source <旧版目录>`，保留每项测试的通过次数并使用原来的逐字段读取。原生测试的 `CONTROL_BENCH` 分开统计桥获取实时标签页列表、插件调用 `browser_ping(include_tabs:true)` 并渲染结果、以及默认选页并观察指定控件的耗时。`CONTROL_FIELDS` 比较同一工具调用中 60 行 × 6 列的逐字段与分列读取。`CONTROL_GRID` 添加 100 行 × 16 列，`CONTROL_WINDOWS` 额外在新桥上测旧格式。所有单元格都要逐一与预期值比对。仅在支持新版标签页列表协议的测试副本上设置 `BLUEBEAN_TEST_STATUS_BURST`，最多连续检查 4,000 次真实归属和选中状态。可将 `BLUEBEAN_TEST_DSH_PIPELINE` 指向本机测试环境中的 `@deepseek-ai/dsh-tools/lib/pipeline.js`，额外验证 DSH 调度时的调用编号、取消和下一次调用。不要把官方依赖打入仓库。

`test_cursor_native.py` 的插件模式实际执行 DSH 插件、HTTP 请求、会话授权、浏览器操作和表单结果校验。计时从首次工具调用开始，覆盖观察、输入、勾选、保存和结果等待。预热一轮后记录样本。该模式不运行模型，回归用例统计也不代表互联网上的任务成功率。
