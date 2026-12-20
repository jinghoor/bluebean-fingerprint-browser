# DSH 启动与故障排查

蓝豆浏览器 1.1.4 同时准备浏览器和后台服务。浏览器窗口就绪后，启动提示框便会关闭。DSH 就绪前，网页仍可点击、滚动和输入。

## 第一次打开，还没有登录 DSH

- 没有环境时，浏览器打开随程序安装的本地欢迎页。可以直接用地址栏访问网页。侧栏准备好后，可通过「我的环境」创建或导入环境。启动时不会自动创建演示环境。
- 首次使用 DSH 时，阅读说明后选择「继续」。可以登录 DeepSeek 账号、添加 API Key，也可以关闭账号提示，或在添加 API Key 的页面选择「稍后配置」。使用需要模型的功能前仍要完成相应配置。
- 蓝豆插件只在用户主动关闭或选择稍后配置时记下偏好。下次重开，只在启动前 30 秒内且用户尚未操作助手的情况下尝试关闭一次相同的可选账号提示。首次说明、手动登录、授权等待、失败提示和权限确认仍会显示。需要登录时，可随时从侧栏底部的账号菜单进入。
- 偏好保存在当前浏览器配置下该本机地址的本地存储中。端口改变、清理站点数据或禁止本地存储后，DSH 可能会再次询问。偏好不含账号或密钥。

## 启动时发生了什么

1. 启动程序在打开 Chromium 前准备环境检测服务。主窗口使用 `--lan-assistant-pending` 预留原生侧栏。Chromium 根据实际环境列表决定是否显示欢迎页。此时不会打开上次运行遗留的助手地址。
2. 后台启动程序核对桥、插件、DSH 进程路径、启动时间和数据目录。它向该服务的回环地址发一次不携带登录参数的 `HEAD /`。随附的 DSH 对这个请求应返回 401。这只说明受保护的本机入口已响应。
3. 后台程序发送一次 `overlay` 的 `attach` 指令。已有窗口只更新地址，保留用户刚选择的显示或隐藏状态。若浏览器还没有窗口，启动程序会在同一个超时期限内等待重试。
4. Chromium 使用自身的浏览器登录状态打开 DSH 首页。只有这个首页直接返回 401，才会使用 DSH 本次启动输出的正式登录链接一次。503、连接失败、重定向后的 401 和再次登录失败都会保留在侧栏内处理。蓝豆不读取浏览器 Cookie。
5. 工作台内部保留桌面布局宽度。加载时原生侧栏默认占 280 个逻辑像素，后台渲染区域裁到 1×1，网页不受遮挡。侧栏插件报告界面可用后，显示正常侧栏或实际需要的弹窗。引导、账号设置、权限确认仍可展开。
6. 后台巡检通过进程身份判断 DSH 是否存活。服务无响应时不自动终止存活的进程。连续确认进程不可用且没有桥任务时，才尝试恢复，刷新已存在的助手窗口。恢复前先尝试复用该配置上一次的本机端口，端口被占用时由系统重新分配。

## 如何定位慢启动

- 浏览器本身的启动结果记录在数据目录的 `.startup-browser.json`。后台状态记录在 `.startup-services.json` 和 `logs/startup-services.log`。日志中的 `workbench-listening` 表示本机入口响应，`ready` 表示已发送并确认原生面板连接指令。两者都早于某些前端渲染步骤。
- `overlay` 查询结果中，`loading=1` 表示仍显示原生提示，`slow_load=1` 表示等待已超过 12 秒或发生了连接错误，`load_failed=1` 表示页面连接或渲染失败。
- 等待时间较长时，侧栏会根据进度显示不同操作。尚未取得本机地址时可以「收起助手」。页面已经绘制、插件尚未确认就绪时可以「显示页面」。连接失败时可以手动「重试」，只重新加载助手。
- 全新配置需要初始化插件。重启 DSH 进程时还要读取本机历史状态，大文件会拉长这一步。保留原有记录，不手动编辑或删除登录文件。如果浏览器和 DSH 都已经退出，再次打开可能比仅重开浏览器花费更长时间。
- 日常巡检不要反复调用 `_dsh_web.py --check`。这个显式诊断会新建一次登录以验证页面和 Agent API，输出也可能包含私有启动地址。不要向他人发送完整的地址、账号记录或本机状态文件。

## 本地验证

在仓库根目录运行，Python 需包含产品运行时依赖。桌面用例要求 Windows、可用的构建产物以及独立的测试数据目录。下面的路径仅为示例。

```powershell
python -B -m unittest verify.test_startup_performance verify.test_workbench_recovery verify.test_dsh_web_overlay installer.test_dsh_coexistence installer.test_clean_startup
$env:BLUEBEAN_TEST_CHROME = "D:\TestBuild\browser\chrome.exe"
python -B verify/test_environment_panel_native.py
$testHome = Join-Path $env:TEMP ("BlueBean-Test-" + [guid]::NewGuid().ToString("N"))
& "D:\TestBuild\runtime\python.exe" -B installer/test_product_desktop.py --app "D:\TestBuild" --data $testHome --check-startup
& "D:\TestBuild\runtime\python.exe" -B installer/test_product_desktop.py --app "D:\TestBuild" --data "$testHome-first" --first-use --medium
& "D:\TestBuild\runtime\python.exe" -B installer/test_product_desktop.py --app "D:\TestBuild" --data "$testHome-dismiss" --dismiss --medium
& "D:\TestBuild\runtime\python.exe" -B installer/test_product_desktop.py --app "D:\TestBuild" --data "$testHome-hide" --hide-while-loading --medium
```

面板用例使用临时配置和本机页面，主动延迟首页并验证网页收到鼠标点击。另测登录失效、服务故障、手动重试、弹窗、侧栏收起和停靠区域。桌面用例在私有桌面打开程序，检查首次设置、重开后实际渲染、登录文件大小和修改时间、插件隔离、自动化通道与退出状态。测试不需要输入真实 API Key。

`--first-use` 和 `--dismiss` 各自需要新的空目录。两项测试均先暂停 DSH 启动，验证本地欢迎页可用，再释放启动锁。前者进入 API Key 设置，清空测试文字后选择「稍后配置」。后者直接关闭可选提示，在没有环境的情况下重开一次，然后创建第一个环境并再次重开。两项测试都会验证跳过选择能保留，以及账号菜单仍可主动发起登录。

`--hide-while-loading` 使用另一份空目录，延迟 DSH 启动超过 12 秒。通过原生「收起助手」按钮隐藏面板，等后台加载完成后检查网页没有被面板挡住。点击工具栏助手图标后，仍能阅读首次说明并继续完成可选设置。
