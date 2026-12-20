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
| 获取 HTML 表格或 ARIA 网格的表头与行 | `{"read":{"selector":"table","rows":true,"query":"项目31"}}` |
| 筛选原生下拉框中的选项 | `{"read":{"target":"所在城市","options":true,"query":"杭州"}}` |
| 等待单页应用显示结果 | `{"wait_for":{"selector":"#result","url_contains":"/orders","text_absent":"加载中","text":"已完成","state":"dom"}}` |

DSH 插件默认请求 `response_format:"compact"`，每次观察默认返回最多 48 个控件。直接使用桥的其他调用方默认使用 `full`，每次观察默认返回最多 160 个控件。两种格式都可显式指定 `limit`，单次观察上限为 240。紧凑格式只预览前 12 个下拉选项。

控件列表有下一页时，把 `next_offset` 传给下次 `observe` 的 `offset`。读取下拉选项时，如需续接未筛选的预览，把 `next_option_offset` 传给 `read.offset`。如果要改用关键词筛选选项，请从 `offset:0` 开始。之后把各次返回的 `next_offset` 传给下一次请求的 `offset`。分页时保持筛选条件一致。

每次公开的 `observe` 或 `scroll` 会更新当前会话、当前环境、当前标签页的观察编号。只把最新编号原样用于对应页面。需要布局证据时用 `visual:true`，仅在 `visual_status` 为 `captured` 时使用截图。需要语义树时用 `accessibility:true`。按名称定位可穿过同源 iframe 和开放的 Shadow DOM。跨源 iframe、关闭的 Shadow DOM、仅在画布内绘制的控件和未挂载的虚拟行需要分别处理。虚拟列表可先滚动到附近，再查看最新结果。

对于正在实时预览的后台标签页，桥会在滚动前等浏览器绘制一帧。这样可以让网页自行回顶后的滚动位置生效。预览降帧时这一步会变慢。如果页面在等待中跳转、调整尺寸或未完成绘制，收到 `SCROLL_VIEW_CHANGED` 后应重新观察。选中的标签页仍使用平滑滚动。滚动后的控件以本次 `observation` 为准。

## 失败处理与兼容

- `STALE_OBSERVATION`、`TARGET_MOVED` 或 `EDIT_FOCUS_CHANGED` 表示页面或目标已变化，重新观察后再决定下一步。
- `EDIT_NOT_VERIFIED` 或 `outcome_unknown:true` 表示需要先核对当前页面。不要自动重发点击、输入、提交或导航。`snapshot_warning` 表示额外摘要失败，已完成动作仍可能生效。
- `TAB_SELECTION_REQUIRED` 需要用户确定目标标签页。收到 `TAB_IN_USE` 或页面关闭提示时停止该页任务。遇到 `BROWSER_CONTROL_UNAVAILABLE` 应先恢复控制连接。
- 新版内核在原有本机自动化服务上提供只读 `tab_status` 查询。桥先通过原生环境列表确认协议和端口。每次输入仍检查会话授权和实时归属。旧内核或传输中断时重新获取原生列表，归属不符时停止。结果不明的写操作不会切换通道重试。
- 运行时仍显示蓝豆 1.1.3。新模块由安装包的本地 Python 依赖扫描自动收集。完整构建还需应用仓库内的 Chromium 补丁并重新编译内核。

## 本地验证

在项目根目录设置 `BLUEBEAN_TEST_CHROME` 和 `BLUEBEAN_TEST_NODE`，分别指向测试用浏览器及 Node 可执行文件。下列命令均使用本地测试页面，插件链路使用临时授权和临时目录，不需要模型密钥。桌面测试需要 Windows。

```powershell
python -B -m unittest verify.test_browser_results verify.test_page_readiness verify.test_session_browser_scope
& $env:BLUEBEAN_TEST_NODE verify/test_environment_agent_plugin.cjs
python -B verify/bench_browser_tasks.py --samples 31 --output .work/browser-bench
$env:BLUEBEAN_TEST_BRIDGE_SAMPLES = "15"
python -B verify/test_cursor_native.py
Remove-Item Env:BLUEBEAN_TEST_BRIDGE_SAMPLES
$env:BLUEBEAN_TEST_PREVIEW_CYCLES = "40"
python -B verify/test_cursor_native.py
Remove-Item Env:BLUEBEAN_TEST_PREVIEW_CYCLES
$env:BLUEBEAN_TEST_WINDOW_CYCLES = "100"
python -B verify/test_cursor_native.py
Remove-Item Env:BLUEBEAN_TEST_WINDOW_CYCLES
```

`bench_browser_tasks.py` 在无头浏览器中比较页面操作，并模拟窗口归属，跳过原生光标和审计。可用 `--source` 选择另一份源码，使用 `--baseline` 记录旧版不支持的功能。安装 `tokenizers` 后，传入 `--tokenizer <tokenizer.json>` 可统计插件渲染文本及工具描述的 Token。输出的 `sizes` 对应单次渲染。控件编号会随机变化，比较版本时建议查看 `token_stats` 里去除预热后最多 31 个样本的中位数。表单的 `form_total` 先将每轮观察和操作结果相加，再计算中位数。统计不含模型推理、对话历史、图片和网络等待。

`test_cursor_native.py` 的插件模式实际执行 DSH 插件、HTTP 请求、会话授权、浏览器操作和表单结果校验。计时从首次工具调用开始，覆盖观察、输入、勾选、保存和结果等待。预热一轮后记录样本。该模式不运行模型，回归用例统计也不代表互联网上的任务成功率。
