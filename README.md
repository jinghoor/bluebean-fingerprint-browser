# 蓝豆指纹浏览器

蓝豆指纹浏览器是面向 Windows x64 的本地多环境浏览器。每个环境拥有独立的浏览器数据、账号、代理和指纹设置；环境与账号资料保存在本机。

当前版本为 **1.1.5**。12 月 24 日的构建新增 DSH 外观联动和 [TikTok 视频右键菜单](docs/tiktok-video-menu.md)，包含浏览器返回、切换环境及 DSH 截图相关修复。详见[更新记录](CHANGELOG.md)。

## 安装

1. 从 [1.1.5 发布页](https://github.com/jinghoor/bluebean-fingerprint-browser/releases/tag/v1.1.5%2B20261224) 下载 [Windows x64 完整安装包](https://github.com/jinghoor/bluebean-fingerprint-browser/releases/download/v1.1.5%2B20261224/BlueBean-Setup-1.1.5-Windows-x64.exe) 和 `SHA256.txt`。可在下载目录运行 `Get-FileHash .\BlueBean-Setup-1.1.5-Windows-x64.exe -Algorithm SHA256` 核对校验值。
2. 运行安装程序并按向导完成安装。升级前请等待浏览器任务结束，退出蓝豆，选择原安装目录。
3. 从桌面快捷方式、开始菜单或安装目录中的 `BlueBean.exe` 启动。

安装包为 Windows 10 2004（19041）及以上的 x64 版本。浏览器、DSH、Python 和 Node 运行时均随安装包附带。模型服务、代理和网站账号仍需使用者自行配置。

DSH 可以按页并行执行任务，批量读取表格和卡片，取消排队中或正在执行的任务。浏览器会复核目标控件和表单内容，并拦截同一次调用的重复投递。已生效的操作无法通过取消撤销。详见 [DSH 浏览器操作说明](docs/browser-bridge.md) 和 [1.1.4 本机对照测试](docs/browser-control-2026-12-20.md)。卸载会保留用户数据。

打开环境后可查看落地 IP、网站连通性和账号上次确认状态。在 `chrome://extensions/` 的「应用环境」中可为单个扩展选择使用范围。详见[环境检测与扩展设置](docs/environment-checks.md)。

「我的环境 → 拓展插件」集中管理 DSH Skill、MCP 和浏览器扩展。可查看关联、选择一起卸载的项目，并与原生扩展页同步启停状态和应用环境。DSH 也可通过 `browser_extensions` 查询和管理扩展。详见[拓展插件使用说明](docs/environment-addons.md)。

## 从源码构建

仓库不含 Chromium 内核源码。构建内核需要单独取得 Chromium 158.0.8122.0 源码和 Windows 构建工具，并按 Chromium 要求保留第三方声明。复制 `chromium-src.example.json` 为未跟踪的 `chromium-src.json`，填写本机源码路径，并把源码目录连接到仓库的 `chromium` 路径。运行 `patches/manage.ps1 -Action restore` 应用补丁，再按 Chromium 官方文档生成 Release 构建。

应用安装包需要 Windows x64、Python 3.12、`requirements-build.txt` 所列 Python 依赖、一个本机 DSH 安装和 Inno Setup 7.1.1。设置 `BLUEBEAN_ISCC` 指向 `ISCC.exe`，然后运行：

```powershell
python build-installer.py
```

产品版本以 `bluebean_version.py` 为准，打包时写入安装器和原生启动器；DSH 菜单显示的版本也会在插件同步时更新。内核编译须保留 `proprietary_codecs=true` 和 `ffmpeg_branding="Chrome"`，构建示例见 `dev-args.gn` 与 `setup-chromium-build.ps1`；组件自己的许可和声明仍须保留。

构建结果写入 `build/installers`。独立安装验证脚本见 `installer/verify_install.py`。自动验收需要使用一次性测试目录和独立数据目录。

### DSH 官方无损升级

`dsh_updater.py` 使用 DSH 官方稳定更新源，先校验版本、文件大小和 SHA-512，再替换程序目录并保留回滚备份。`Data\DSH` 中的会话、插件、账号、环境和浏览器数据不会随程序目录移动。先关闭蓝豆浏览器及其后台服务，再执行：

```powershell
python dsh_updater.py --check
$env:BLUEBEAN_DSH_EXTRACTOR = "C:\\Program Files\\7-Zip\\7z.exe"
python dsh_updater.py --update
```

更新失败会保留旧目录和临时目录，便于重试或回滚。

本地交付前须纠正安装 EXE 可能继承的 Low Integrity 标签，构建脚本已内置此检查。
如果又将文件复制到另一个交付目录，最后运行
`python installer/windows_security.py "安装包的完整路径"` 再验证最终文件。
详细说明见 [安装器说明](installer/README.md)。1.0.1 同时移除了安装收尾对隐藏控制台命令的依赖。

安装器首先选择随机命名、仅当前用户/管理员/SYSTEM 可访问的可写临时目录，验证内嵌安装包的 SHA-256 后启动安装向导。它只为自身进程设置 TEMP/TMP，不改变系统设置或系统目录权限。系统临时目录不可用时，会尝试用户本地数据目录和安装包所在目录；至少一个候选目录必须允许当前用户写入。

## 外观

在蓝豆内置 DSH 左下角打开账号菜单，进入 **设置 → 通用设置 → 外观**。选择「浅色」「深色」或「跟随系统」后，浏览器工具栏、标签栏和「我的环境」窗口会一起切换。跟随系统使用 Windows 的应用颜色模式。初次使用可先关闭登录提示，再设置外观。

联动由「我的环境」插件提供。连接期间以 DSH 的选择为准，手动修改 `chrome://settings/appearance` 不会改写 DSH。插件未加载或退出后，蓝豆保留上次使用的模式。网页是否响应取决于网站自身的颜色设置。详见[外观联动说明](docs/browser-theme.md)。

## 我的环境代理

在「我的环境 → 环境设置 → 网络代理」分别开启中转节点和落地代理。中转节点从节点库中选择，落地代理可用 SOCKS5、HTTP 或 HTTPS。两者同时开启时，中转节点负责连接落地代理，网页请求从落地代理出网。保存代理修改后，使用「重启此环境并重新检测」应用新线路。也可以用「测试完整链路」核对配置的出口 IP。

节点库支持 Clash 订阅地址、Clash YAML 文件和 SS、SSR、VMess、VLESS、Trojan 分享链接。导入读取节点，跳过订阅中的路由规则和代理组。订阅中引用的远程 Provider 会列出域名，确认后开始读取。文件型 Provider 可直接选择其节点 YAML 导入。刷新失败时保留上一次的节点列表。当前使用的节点从订阅移除后，环境保留原线路配置，节点选择器会显示该节点已失效。

蓝豆内置 TCP 代理组件，支持 SS、SSR、VMess、VLESS、Trojan 等中转节点。节点的加密和传输参数需受协议组件支持。开发构建方法见 [代理组件说明](proxy-worker/README.md)，安装器会自动构建并附带该组件，要求 Go 1.23 或更新版本。

安装 Python 依赖后，可执行 `python -m unittest verify.test_proxy_chains` 验证节点导入和代理链路。设置 `BLUEBEAN_TEST_CHROME` 后会额外运行浏览器测试。使用编译了当前补丁的 Chromium 时，设置 `BLUEBEAN_TEST_RELAY_ONLY=1` 可验证 DNS、WebRTC、QUIC 和回环旁路。兼容模式中的 SOCKS4 需要在本机解析目标的 IPv4 地址。

## 数据和安全

登录资料、Cookie、代理密码、API Key 和 DSH 会话属于本机用户数据，不应提交到版本库。应用默认把用户数据放在 `%LOCALAPPDATA%\BlueBean Fingerprint Browser\Data`。公开提交前请检查配置文件、日志、测试目录和构建产物。

发现安全问题请勿在公开 issue 中附上令牌、密码、Cookie 或可复现的真实账号数据。

## 源码说明

本仓库提供蓝豆指纹浏览器的源码维护版本，适合希望自行构建、接入自己的服务或进行二次开发的用户。内容包括蓝豆原创应用代码、DSH 插件、Chromium 修改补丁、Windows 启动器和打包脚本；Chromium 内核源码及完整构建树需单独获取，构建方法见上文。

如果你更希望开箱即用，或想优先体验最新功能，建议直接下载 [Releases](https://github.com/jinghoor/bluebean-fingerprint-browser/releases) 中的 **Windows x64 EXE 安装版**。安装包附带浏览器、DSH 及所需运行环境。构建版会持续维护，部分新功能可能先在构建版中发布，再逐步同步到源码维护版本。

## License / 授权

BlueBean Fingerprint Browser is **source-available for non-commercial use only**. You may read, fork, modify, and redistribute the original BlueBean materials and derivative works for personal, educational, research, evaluation, and other non-commercial purposes, provided you retain this notice and clear attribution to the original project and its maintainer contact.

Commercial use requires prior written authorization. This includes business production use, selling the project or derivative works, operating paid hosted/SaaS/relay services, charging for deployment or maintenance, reselling access, or otherwise monetizing the project. For authorization, contact **277030704@qq.com**.

If you fork, modify, redistribute, or publish derivative works, retain the project name **BlueBean Fingerprint Browser**, the maintainer contact **277030704@qq.com**, and a link to the original repository: [jinghoor/bluebean-fingerprint-browser](https://github.com/jinghoor/bluebean-fingerprint-browser). Clearly identify your changes and do not imply official endorsement.

This is not an OSI-approved open source license because it restricts commercial use. These terms apply only to original BlueBean materials; third-party components, Chromium-derived code and patches, and third-party names and marks remain governed by their respective licenses and rights. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The software is provided "as is", without warranty of any kind.

中文说明：蓝豆指纹浏览器的原创内容仅允许个人、学习、研究、评估等非商业用途使用；允许 fork、修改及继续公开发布，但必须保留本许可说明、项目名称 **蓝豆指纹浏览器**、维护联系邮箱 **277030704@qq.com** 以及[原项目链接](https://github.com/jinghoor/bluebean-fingerprint-browser)，并清楚标明修改，不得暗示获得官方背书。未经事先书面授权，不得用于企业生产运营、商业服务、付费托管、SaaS、中转服务、代部署或维护收费、转售访问权及其他商业化用途。第三方组件及 Chromium 衍生代码和补丁遵循各自许可；本软件按原样提供，不作任何担保。
