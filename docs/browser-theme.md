# 让蓝豆跟随 DSH 外观

在蓝豆内置的 DSH 中，从左下角账号菜单打开 **设置 → 通用设置 → 外观**。首次使用可以先关闭账号配置提示。无需登录模型服务，也无需重启浏览器。

| DSH 的选择 | 蓝豆的表现 |
| --- | --- |
| 浅色 | 浏览器保持浅色，独立窗口同步使用 DSH 的浅色样式 |
| 深色 | 浏览器保持深色，助手加载背景和独立窗口一起变暗 |
| 跟随系统 | 浏览器使用 Windows 的应用颜色模式，系统更改时继续跟随 |

浏览器标签栏、工具栏、内置设置页和「我的环境」共用这项选择。支持 `prefers-color-scheme` 的网页可以自行响应。网站自己的主题、扩展自定义配色、企业策略和无障碍高对比度设置可能影响最终显示。蓝豆不会给第三方页面套反色滤镜，也不会修改 Windows 设置。

## 切换和断开

- 已连接时，在 `chrome://settings/appearance` 里手动切换颜色模式，蓝豆会恢复 DSH 的选择。联动不会反向改写 DSH 配置。
- 收起侧栏仍保留插件连接。工作台页面离开、插件卸载或连接尚未建立时，浏览器保留最近使用的原生模式。插件重新连接后会读取 DSH 当前选择。
- 同一蓝豆配置下的窗口共享浏览器外观。DSH 的第三方主题可以提供浅色或深色基调，浏览器仍使用自己的原生组件。

## 升级和验证

DSH 相关代码位于 [我的环境插件](../lan_seats/lib/client.js)。插件可选接入 DSH 的主题服务，监听 `theme/change`。服务缺失时，插件只读取工作台根元素上的 `data-ds-theme-source`。两者均不可用时不猜测明暗，也不阻止环境管理入口加载。浏览器的 [原生宿主](../patches/new-files/chrome/browser/env/env_overlay.cc) 只为本地助手主文档建立外观连接，接受三种模式，离开页面后释放监听。浏览器原生设置负责保存上次的模式。

更新 DSH 无需给官方安装目录或 `app.asar` 打补丁。已在隔离配置中验证从 0.3.0-rc.3 升至 0.3.0-rc.4，原有环境和外观仍能使用。以后的 DSH 版本如果同时调整服务和页面标记，需复测插件适配。

开发者可在仓库根目录运行以下检查。桌面测试需要 Windows、完整的蓝豆安装目录和空白的测试数据目录。脚本使用独立桌面和未登录配置。

```powershell
node --test verify/test_browser_theme.cjs
$app = 'C:\Path\To\BlueBean'
$data = Join-Path $env:TEMP ('BlueBean-Theme-' + [guid]::NewGuid().ToString('N'))
& "$app\runtime\python.exe" -s -B -X utf8 installer/test_product_desktop.py --app $app --data $data --medium --theme-sync
```
