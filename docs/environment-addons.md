# 拓展插件

打开蓝豆的「我的环境」，在「代理库」右侧选择「拓展插件」。无需先登录 DSH 即可查看本机项目。切换类别或状态，或输入名称、简介、扩展 ID 来筛选。点击卡片名称或「详情」可以看完整信息。按 `Ctrl+K` 或 `Ctrl+F` 聚焦搜索框，按 `Esc` 清空搜索。状态不可用时，先查看详情中的来源和说明。

## 添加和使用

| 类型 | 在「添加插件」中填写 | 如何管理 |
| --- | --- | --- |
| Skill | 可信的本机目录，文件夹名和 `SKILL.md` 中的 `name` 一致，文件头需有 `description` | 蓝豆复制到 DSH 技能目录。停用会移出该目录。卸载后在「Skill」分类打开「已卸载的 Skill」，可恢复为停用状态。 |
| MCP | 服务名称和 Streamable HTTP 地址，支持 HTTPS 和本机 HTTP | 「详情」可测试连接、读取服务报告的版本或重新连接。卸载会移除对应的 DSH 配置，不删除服务程序。需要本地命令或凭据时，先在 DSH 中配置。 |
| 浏览器插件 | 打开「开发者模式」，输入含 `manifest.json` 的已解压 Manifest V3 扩展目录 | 确认名称、权限和匹配范围。浏览器从原目录加载，请保留目录。点击「浏览器扩展页」进入原生管理页，或在卡片详情打开扩展设置。 |

DSH 内置和来源插件维护的 Skill 由其来源管理。继承的 MCP 配置不能在这里删除，浏览器管理策略仍然生效。未声明版本的项目显示「版本未标注」。为避免反复连接外部服务，页面只在手动测试 MCP 连接时查询版本。请勿在 MCP 地址中填写凭据、查询参数或片段。

导入时请选插件自身的目录，避免使用符号链接、目录联接或网络共享。蓝豆会在确认前预览信息，再检查一次文件是否有更改。界面导入的单个目录最多 12,000 项、256 MB。

浏览器扩展列表、开关、开发者模式和应用环境与 `chrome://extensions/` 共用同一份浏览器状态。面板可见时自动更新，切回窗口后立即检查，也可以手动刷新。「浏览器未连接」表示暂时无法读取浏览器状态。「同步中断」表示暂时未收到列表，之前的卡片可能还在显示。连接恢复后面板会重新核对。已安装的第三方扩展不会因此被卸载。

新扩展默认应用于全部现有和未来环境。点击卡片的环境名称可切换为「指定环境」。修改后请刷新已打开的网页。此范围控制页面上的使用，扩展后台进程、存储及浏览器级权限仍然共享。详见[环境检测与扩展设置](environment-checks.md)。

## 关联和卸载

在「详情 → 管理关联」中勾选需要配合使用的项目，关联会在双方显示。蓝豆也会从 Skill 识别下列线索。

- `metadata.bluebean.mcp` 和 `metadata.bluebean.skills` 填服务名和技能名，`metadata.bluebean.extensions` 填扩展 ID。各字段可填写单个值或列表。
- 兼容 `metadata.mcp_servers`、`metadata.extension_ids`，以及本机 Skill 正文中的 `mcp__服务名__工具名` 和 `chrome-extension://扩展ID/` 引用。
- 跨类型同名仅作提示。未声明的调用关系可能无法识别，可手动补充。删除手动关联后，自动识别的线索会保留。

在「拓展插件」中卸载时，默认只卸载当前项目。确认框列出直接关联的项目、关联依据和其他依赖者。只勾选确实要移除的项目。单次确认两分钟内有效，列表状态或关联发生变化时需要重新核对。多项卸载逐项执行，失败即停止，已完成的卸载不会自动撤销。原生扩展页及 DSH 工具执行单项卸载，不会连带卸载其他项目。

本机 Skill 的停用目录、卸载副本和手动关联信息位于用户数据下的 `Addons/DisabledSkills`、`Addons/RemovedSkills` 和 `Addons/links.json`。恢复时不会覆盖同名项目。浏览器卸载可能同时清除该扩展保存的数据，MCP 和浏览器扩展均不进入 Skill 恢复列表。

## 在 DSH 中操作浏览器扩展

蓝豆插件为 DSH 注册 `browser_extensions`。例如可以要求 DSH「列出我的浏览器插件」「打开这个插件的设置」或「开启开发者模式，安装我指定文件夹里的扩展」。安装、切换开发者模式、启停、修改应用环境和卸载都需要逐次确认。取消或无法确认时不执行。

| `action` | 参数及行为 |
| --- | --- |
| `list` | 查看扩展 ID、版本、状态、适用范围数量和可用入口。 |
| `manager`、`details`、`options` | 打开管理页，后两项用 `id` 指定扩展。 |
| `popup` | 提供 `id` 和已授权的 `env_id`。当前活动网页需位于该环境且在扩展应用范围内。 |
| `store` | 在授权的 `env_id` 打开官方商店，可提供 `id` 打开详情。商店安装仍需用户在浏览器中确认。 |
| `developer` | 用 `enabled` 切换浏览器全局开发者模式。 |
| `install` | 开发者模式已开启时，用 `path` 指定可信的本机已解压扩展目录。 |
| `enable`、`disable`、`uninstall` | 用 `id` 指定单个扩展。 |
| `scope` | 用 `id` 指定扩展，并提供非空 `env_ids` 或明确指定 `all_environments: true`。 |

工具只返回管理所需的扩展信息。打开插件弹窗和设置页不会将扩展内部存储、账号凭据或页面内容发送给模型。插件通过蓝豆的 DSH 配置加载，更新无需修改 DSH 官方程序文件。

## 验证

从仓库根目录运行单元测试。原生和桌面测试需要带有蓝豆内核及上述插件的测试安装目录。桌面测试会在隔离桌面上执行真实的添加和卸载，请始终使用全新测试数据目录。

```powershell
python -B -m unittest verify.test_environment_addons
node verify/test_addon_plugin.cjs
node verify/test_environment_agent_plugin.cjs

$testApp = 'D:\BlueBean-Test'
$env:BLUEBEAN_TEST_CHROME = Join-Path $testApp 'browser\chrome.exe'
$runtime = Join-Path $testApp 'runtime\python.exe'
& $runtime -B verify/test_startup_check_native.py --addons --installed
& $runtime -B verify/test_startup_check_native.py --extension-scope --installed
$testData = Join-Path $env:TEMP ('BlueBean-Addons-' + [guid]::NewGuid())
& $runtime -B installer/test_product_desktop.py --app $testApp --data $testData --addons --medium --dismiss
```
