# Changelog

## 1.1.5 (2026-12-24 build)

- Follow DSH's Light, Dark or System setting in the browser and the My Environments window. The plugin reads the saved preference without changing the official DSH files. See [外观联动说明](docs/browser-theme.md).
- Match the assistant loading surface and tab separators to the browser palette. Keep the middle of a docked assistant transparent.
- Wait for the test extension's worker to register and verify its behavior before disabling it again in the native scope test.

- Add **下载TikTok无水印视频** directly above **链接另存为** on TikTok video links. The browser checks the public post ID and MP4 tracks, supports cancellation and saves the original playback stream. Embedded watermarks remain visible. See [TikTok 视频列表右键菜单](docs/tiktok-video-menu.md).
- Right-click a TikTok video card to open its post in a new tab in the same environment. The native link menu also works on hover previews and identifiable feed players.
- Fix a browser crash when a pending environment check cancels Back or Forward within a page. The check still blocks navigation until approval.
- Keep the agent cursor from creating a temporary page during tab layout when switching environments.
- Retry a briefly locked environment file during Windows startup. Use the same snapshot for both relay checks.

## 1.1.5 - 2026-12-21

- Save browser screenshots through the DSH attachment service. Valid image references let DSH prepare the next request, estimate image tokens and switch models without failing on missing `attachmentId` or `width` fields.
- Match screenshots to page observations by index. Keep page text, controls and completed actions available when a route lacks image input or an attachment cannot be stored. See [DSH 网页截图](docs/browser-bridge.md#dsh-中的网页截图).
- Show the Chrome major version and Windows in the fingerprint view. Expand or copy the exact User-Agent, including its compatibility tokens and environment identifier.
- Add regression tests for screenshot storage, text and image requests, Windows User-Agent consistency and the fingerprint view.

## 1.1.4 - 2026-12-20

- Ship the Windows x64 installer with Chromium 158.0.8122.0, DSH 0.3.0-rc.4, the proxy worker and the private Python and Node.js runtimes.
- Build the setup bootstrap alongside the native launcher and sandbox permission helper. Keep local scripts and settings out of installations packaged from a runtime baseline.

### DSH browser control

- Resolve live tabs through a scoped, read-only native catalog. Retain per-event ownership checks and support earlier kernels.
- Validate full target identities and form values, avoid nested controls when clicking a parent and reject changed or ambiguous targets.
- Share work across adjacent plain reads, extract repeated cards with `read.fields` and reduce delays for stable targets and background pointer movement.
- Scope reads to observed controls in same-origin frames and open shadow roots with `read.context_id`. Reject stale routes and edits that would overwrite changed values.
- Retry opening a temporarily locked audit file on Windows while keeping browser actions and partial writes single-shot.
- Hold live proxy relay handlers until completion so garbage collection during parallel page loads cannot drop an active connection.
- Release Windows ephemeral ports promptly after complete one-shot tab status and catalog replies. Keep all per-input authorization and ownership checks.
- Propagate cancellation to queued and active tasks. Suppress duplicate deliveries within a bounded in-memory window and release idle observations.
- See [DSH 浏览器任务](docs/browser-bridge.md) for examples and [本地实测](docs/browser-control-2026-12-20.md) for performance, regressions and limitations.

## 1.1.3 add-on management - 2026-12-20

- Add a searchable card view for DSH skills, MCP servers and browser extensions after the proxy library in My Environments. Show source, version, availability and actions, including MCP connection checks and local skill recovery.
- Show manual links and detected references before removal. Leave related items unchecked, warn about shared dependencies and reject stale confirmations.
- Keep browser controls in sync with the native extensions manager, including developer mode and environment selection. Register the DSH `browser_extensions` tool for inspection, opening extension pages and individually approved changes.
- See [拓展插件使用说明](docs/environment-addons.md) for installation, limitations and verification.

## 1.1.3 environment checks and extension settings - 2026-12-20

- Open the local environment check at `/check` without putting the launch key or the environment ID in the address. Compare IPv4 and IPv6 observations, inspect available network and location details, and copy the exit IP.
- Let a verified route open while site checks finish. Show site restrictions, timeouts and IP lookup failures separately. Show the last recorded account status and its timestamp alongside a searchable account list.
- Restore the native extensions manager and developer mode from the browser menu and address bar, even while an environment is waiting for confirmation.
- Apply extensions to all environments by default or select individual environments from an extension card or its details. Account sessions follow their parent. Existing pages need a refresh. Extension background processes, storage and browser-wide permissions remain shared.
- See [环境检测与扩展设置](docs/environment-checks.md) for setup, scope and verification.

## 1.1.3 environment names - 2026-12-20

- New and copied environments use an eight-character code for the default name and ID. It starts with an uppercase letter and contains at least one digit. Existing names and IDs stay unchanged.
- Batch creation and DSH use the same defaults. Enter a prefix for sequential names, or supply individual names in the editor or CSV. Import previews retain the chosen codes through confirmation and retry.

## 1.1.3 account and proxy libraries - 2026-12-20

- Manage accounts and proxy routes in their own tabs in My Environments. Search, edit, test routes, view linked environment names and IDs, and bind or unlink individual environments.
- Create resources inline or select existing ones. Review other uses before sharing. The bridge rechecks the approved use list before saving. Account sessions remain separate across environments.
- Keep unbound accounts and reusable proxy profiles in the local Windows profile. Include unbound accounts and sharing relationships in encrypted account transfers.
- Append a random public BlueBean identifier to the real browser User-Agent for each environment. Related account partitions inherit the parent identifier. This makes repeat visits easier to correlate.
- See [账号库、代理库和环境 UA](docs/environment-library.md) for migration, privacy and verification details.

## 1.1.3 environment window update - 2026-12-20

- Open My Environments in a browser-owned window centered over the full BlueBean frame. Reopening the window recenters the existing editor and preserves its input. The DSH sidebar and current page retain their layout.
- Organize environments in two levels of groups. Search, filter, drag, reorder, select across pages, and edit settings in a wider layout with plugin-rendered controls and the current DSH theme.
- Close individual or selected running environments, including their account tabs. Check the planned tabs again on confirmation, respect unsaved-page prompts and return to the welcome page when the last environment closes.
- Keep definitions, website data, saved accounts and group structure. Reload running status promptly after reconnection and load configuration history on demand.
- See [My Environments](docs/environment-window.md) for usage, compatibility and verification.

## 1.1.3 DSH startup and stability update - 2026-12-19

- Keep the browsing page visible and clickable while DSH starts. Show a native loading rail until the sidebar or a setup dialog mounts, with a retry control for failed loads.
- Close the splash when the browser is ready. Show a local welcome page on empty profiles so first-time users can browse while DSH initializes. Leave existing environments intact.
- Keep the first-run notice and account setup accessible. Remember an explicit choice to close or defer optional setup for the current local origin. Manual sign-in, API key entry, authorization and permission prompts remain available.
- Reuse the current browser login on the local home page. Use the official launch link once on a direct 401. Prefer the previous profile's loopback port when restarting a service, with a system-assigned fallback.
- Remove extra sign-ins, browser-wide cookie scans and duplicate startup attachments. Use an anonymous listener check on launch and process identity for the watchdog. The explicit diagnostic still checks the authenticated agent API.
- Preserve hidden panels and open dialogs across layout updates. Skip redundant on-disk state writes, stream session metadata once, and avoid rescanning the whole conversation on every text update.
- Add [startup verification and troubleshooting](docs/dsh-startup.md), including offline first use, reopening without an account or environment, delayed responses, permission dialogs, recovery and warm-start checks.

## 1.1.3 browser bridge update - 2026-12-19

- Add an authenticated, read-only native check for the exact tab and environment before input. Older kernels continue to use fresh file-channel checks.
- Let DSH act on a unique control name, narrow observations by role or container, and page through text, links, table rows and select options. The DSH plugin defaults to compact results. Other callers keep the full response by default.
- Improve targeting in same-origin frames, open shadow roots, dialogs, virtual lists, ARIA controls and custom checkboxes. Stop on ambiguous matches, redirected focus, unverified edits or uncertain outcomes.
- Synchronize scrolling with the next frame in a live background preview so a page-initiated reset does not shorten the next gesture. Preserve smooth scrolling for the selected tab.
- Retry an atomic state file replacement briefly if a Windows reader is holding the old file open when the bridge, DSH or the shortcut launcher publishes an update.
- Add local page fixtures, offline token measurements, and a complete plugin-to-browser test on a private desktop. See [browser bridge usage and verification](docs/browser-bridge.md).

## 1.1.3 window crash fix - 2026-12-19

- Fix a browser crash when opening another window or adding a tab after closing a secondary window, including during an Agent task.
- Discard pending tab adoption work when its source window closes or the environment manager starts observing a different window.
- Exercise both paths on a private desktop and verify that the original browser window still accepts Agent commands.

## 1.1.3 - 2026-12-13

- Add an opt-in visual frame to page observations and deliver it as an image alongside the matching DOM result.
- Drop visual evidence if the page navigates while the frame is being captured, preventing stale images from being used for coordinate actions.
- Add optional accessibility-tree data to observations that request it.
- Read back text and editable values after input, report whether the requested value was verified, and direct uncertain results to observation instead of replay.
- Allow additional time for DSH's authenticated health check on workbenches with larger user data, avoiding a false startup failure.
- Add isolated Chromium regression coverage for synchronized visual/accessibility observations and input read-back verification.

## 1.0.9 - 2026-12-08

- Add a GitHub repository shortcut above the contact email in the DSH account menu through the BlueBean plugin.
- Add a proxy node library and per-environment support for transit and exit proxy chains.
- Check the configured route when starting an environment, and allow proxy changes to restart the selected environment while retaining its site data.
- Preserve the active DSH workbench authentication cookie when clearing stale DSH cookies.

## 1.0.8 - 2026-12-04

- Schedule DSH tasks by tab, with parallel execution across tabs and a queue for each tab.
- Show Agent task status in the tab strip and stop individual tasks from the DSH session.
- Preview active Agent work in a movable, resizable native browser overlay.

## 1.0.7 - 2026-12-04

- Bundle DSH 0.2.2-rc.5 in the Windows installer.

- Add a safe official DSH updater using the signed stable feed, SHA-512 validation, an atomic program-directory swap, and a rollback backup. DSH homes, sessions, plugins, accounts, environments, and browser data stay outside the replaceable runtime.
- Add a right-side conversation dock for “我的环境” with floating and fixed-insert modes.
- Add native single- and multi-select support to Agent browser tasks, with option metadata in observe results and a controlled-form fallback when a platform popup keeps keyboard focus.
- Add date/time input handling for native calendar controls and a re-locating menu_select action for cascading menus with multiple levels.
- Add replaceable text input, clear and keyboard actions, desired checkbox/radio state, range controls, scroll-into-view, file upload, and state-aware action summaries.
- Add Agent tab lifecycle controls for opening, switching, and closing tabs inside the selected environment.
- Capture JavaScript alert, confirm, and prompt events and expose an explicit dialog action so blocked pages do not receive accidental follow-up input.
- Observe same-origin iframe and open Shadow DOM controls with context paths, and map nested targets back to top-level trusted click coordinates.
- Add trusted drag paths for sortable controls, drop zones, and pointer-driven sliders.
- Add per-environment download waiting with a private download directory and completed-file verification.
- Add explicit clipboard read/write and accessibility-tree inspection capabilities for tasks that need semantic page context.
- Extend wait_for with value, checked, selected, expanded, iframe, and Shadow DOM conditions for post-action verification.
- Add an infinite-canvas action protocol for node movement, connections, disconnections, editing, panning, zooming, selection, and Escape cancellation.
- Recognize visible div-based dropdown triggers such as `wj-select` and `select-content-wrap`, deduplicate nested visual wrappers, and move the pointer over custom menu items before clicking them.
- Keep the custom-menu hover settle window at 40 ms after measurement, reducing each cascading level without sacrificing the real Wenjuan dropdown selection.
- Rebind the native DSH overlay to the new authenticated Web URL after an idle DSH Web restart, preventing the assistant panel from disappearing after a service reload.
- Make cascading menu selection tolerate an already-open popup and labels with visual prefixes such as `A.` or `2.`, avoiding the trigger toggle and false `MENU_ITEM_NOT_FOUND` retries.
- Observe custom scale, star, NPS, radio, and geolocation controls as actionable choices, including the location permission handoff.
- Keep rendered controls outside the current viewport in observe results and automatically scroll them into a stable visible position before Agent actions.
- Refresh Agent observations after scrolling so virtualized lists and lazy-loaded form controls can be located and filled without stale element ids.
- Raise the default Agent observation window to 160 controls, so late questionnaire fields remain discoverable after long runs of earlier inputs.
- Resolve the active environment's visible tab before using the native tab-list order, preventing Agent actions from landing on a different background tab.
- Include connected hidden file inputs in observations so custom upload cards can use upload_file without relying on a visible native input.
- Expose file input accept and multiple metadata so agents can choose the correct image or video upload slot.
- Observe contenteditable rich-text bodies, including ProseMirror, so Agent can focus and type into product descriptions.
- Prioritize rich-text and file controls during observation so long product forms do not truncate these critical inputs.
- Mark contenteditable controls explicitly with editable metadata so Agent can select rich-text bodies without guessing from layout.
- Make infinite-canvas actions validate finite coordinates and the selected board, focus the board before keyboard follow-up, use complete double-click cycles for editing, and preserve the zoom anchor while panning and zooming.
- Add a ten-round graph-editor regression that verifies node selection, connections, disconnections, editing, cancellation, layout-shifted coordinates, panning, anchored zooming, and invalid-input rejection.
- Keep fixed-insert conversation docks persistent when the user clicks the page or other browser content. Page input continues normally without folding the dock.
- Keep the DSH sidebar and conversation interactive while the middle browser page remains visible and clickable.
- Keep DSH full-permission confirmation dialogs fully interactive, including releases that render the checkbox panel without dialog semantics.
- Remove stale loopback DSH authentication cookies during browser startup and refresh the current workbench URL, preventing accumulated `dsh-auth-*` cookies from causing HTTP 431 or an authentication-required screen.
- Add a native compositor-side Agent pointer for move, click, focus, typing and scrolling. It is isolated per environment and does not modify page content or intercept page input.
- Show the native pointer for direct Agent navigation as well, before dispatching the real page navigation.
- Refine the native pointer appearance with a light motion trail and click-only ripple, removing the persistent outer ring during ordinary movement.
- Add a low-latency scroll action to the browser control bridge with the same native pointer feedback.
- Keep custom development profiles aligned across the browser, bridge, and environment services.

## 1.0.6 - 2026-11-12

- 网络代理使用 IP、端口、用户、密码四字段，支持粘贴自动拆分；凭据通过 Windows DPAPI 保存在本机。

- Give the browser and DSH services a persistent product-private temporary directory instead of inheriting disposable installer paths.
- Isolate embedded DSH Web, SDK and plugin initialization from another Desktop's Electron/Node carrier variables and bridge credentials.
- Bind the embedded DSH Web service explicitly to loopback with an OS-assigned port.
- Check the authenticated Agent preset API as well as the HTML shell before reporting DSH healthy.
- Add disposable two-backend regressions for simultaneous API requests, prompt admission, WebSocket connectivity, authentication isolation and independent shutdown.
- These local checks do not establish that every standalone DSH Desktop coexistence issue or online model workflow has been resolved.

## 1.0.5 - 2026-11-11

- Improve Windows browser startup compatibility without disabling the renderer sandbox, and report early startup failures accurately.
- Add explicit page readiness waits and actionable element checks without requiring every background resource to finish loading.
- Reject stale observed element IDs before sending input and avoid replaying actions after uncertain outcomes.
- Combine observation and baseline summaries in one renderer traversal and bypass system proxies for loopback control traffic.
- Detect outdated bridge processes, replace confirmed idle owned instances, and preserve busy tasks and other installations.
- Distinguish an unavailable browser control connection from a stopped environment and stop unnecessary reopen/shell fallback loops.
- Bundle the product README next to its license notice and update Windows installer, launcher and assistant menu versions to 1.0.5.

## 1.0.4 - 2026-11-02

- Include H.264/AAC playback support, with MP4, MSE/DASH and VP9/Opus playback regression checks.
- Stabilize authenticated proxy negotiation with fragmented TCP replies; preserve reverse responses after a TCP half-close and clean up connections on shutdown.
- Reduce full environment catalog polling, pause it in hidden documents, and keep immediate updates after local edits.
- Preserve clean first-run data, show setup guidance only on first use, and improve assistant/onboarding and environment panel behavior.
- Include the environment check page, saved account details and initial connectivity fixes in the published application sources.
- Show the BlueBean product version and contact email in the lower-left DSH menu and General settings.
- Add a shared product version and Windows executable version metadata.

## 1.0.1 - 2026-11-02

- Correct final local installer integrity labels inherited from restricted build folders; verify labels using Windows SIDs after the last delivery copy.
- Detect a Low-integrity installer before extraction and report an actionable error (silent exit 13).
- Configure sandbox file access with a native GUI helper instead of a hidden console command; retain existing ACLs and apply inherited read/execute entries only to the installation tree.
- Return failure code 20 if sandbox permission configuration fails.
- Keep the raw Inno payload separate from the final executable during rebuilds.
- Add normal-install checks for uninstall registration, real shortcut targets/icons, installed integrity and sandbox file access.

## 1.0.0 - 2026-11-01

- First packaged Windows x64 installer release.
- Bundled Chromium runtime, DSH, Python, Node.js and application dependencies.
- Added isolated browser environments, local account and proxy management, DSH agent APIs, and native environment sidebar.
- Installer verified on the build machine with sandbox rendering, DSH first-run plugin setup, private runtime checks and data-preserving uninstall.
