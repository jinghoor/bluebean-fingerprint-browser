// Scope editor for BlueBean's shared Chromium extension registry.
// This module runs only in the trusted extensions WebUI.
import {sendWithPromise as sendBlueBeanRequest} from 'chrome://resources/js/cr.js';

type Selection = string[]|null;
interface Environment {
  id: string;
  name: string;
}
interface ScopeState {
  envs: Environment[];
  scopes: Record<string, Selection>;
}
interface ExtensionView extends HTMLElement {
  data?: {id: string, name: string};
}
const bbScopeMessage = 'bluebeanExtensionScopes';
const bbScopeRowCss = `
  #card:has(.bluebean-row) {
    height: calc(var(--extensions-card-height) + 40px);
  }
  #card.review-prompting-enabled:has(.bluebean-row) { height: 220px; }
  #card.dev-mode:has(.bluebean-row) { height: 248px; }
  #card.dev-mode.review-prompting-enabled:has(.bluebean-row) { height: 268px; }
  .bluebean-row {
    display: flex;
    align-items: center;
    padding: 0 20px;
    min-height: 40px;
    box-sizing: border-box;
    gap: 12px;
    font-size: 13px;
    color: var(--cr-secondary-text-color);
  }
  .bluebean-row.detail {
    min-height: 58px;
    margin-inline: 0;
    border-top: var(--cr-separator-line);
    padding-inline: var(--cr-section-padding, 20px);
  }
  .bluebean-row span:first-child { flex: none; }
  .bluebean-scope {
    display: flex;
    align-items: center;
    min-width: 0;
    padding: 5px 11px;
    gap: 9px;
    margin-inline-start: auto;
    border: 0;
    border-radius: 16px;
    font: inherit;
    font-weight: 500;
    cursor: pointer;
    color: var(--cr-link-color);
    background: color-mix(in srgb, currentColor 7%, transparent);
  }
  .bluebean-scope span:only-child {
    flex: auto;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .bluebean-scope::after {
    content: '';
    width: 5px;
    height: 5px;
    flex: none;
    border-block-end: 1.5px solid;
    border-inline-end: 1.5px solid;
    transform: rotate(45deg) translateY(-2px);
    margin-inline-end: 3px;
  }
  .bluebean-scope:hover { background: color-mix(in srgb, currentColor 13%, transparent); }
  .bluebean-scope:focus-visible { outline: 2px solid var(--cr-focus-outline-color); outline-offset: 2px; }
`;
const bbScopeDialogCss = `
  #bluebean-scope-dialog {
    color-scheme: light dark;
    --blue: var(--cr-link-color, light-dark(#345ed9, #a4bcff));
    --soft: color-mix(in srgb, currentColor 5%, transparent);
    --edge: color-mix(in srgb, currentColor 13%, transparent);
    --hint: var(--cr-secondary-text-color, light-dark(#657188, #a9b4c6));
    color: var(--cr-primary-text-color);
    background: var(--cr-card-background-color, light-dark(#fff, #24262d));
    border: none;
    border-radius: 20px;
    padding: 0;
    width: min(468px, calc(100vw - 36px));
    max-height: calc(100dvh - 32px);
    overflow: auto;
    box-shadow: 0 20px 65px #0a163634;
    font: 14px/1.55 "Segoe UI","Microsoft YaHei UI",sans-serif;
    overflow-wrap: anywhere;
  }
  #bluebean-scope-dialog::backdrop { background: rgba(18, 26, 42, .36); }
  #bluebean-scope-dialog * { box-sizing: border-box; }
  #bluebean-scope-dialog .body { padding: 22px 24px 18px; }
  #bluebean-scope-dialog h2 { margin: 0; font-weight: 600; line-height: 1.5; font-size: 19px; }
  #bluebean-scope-dialog p { margin: 5px 0 0; color: var(--hint); font-size: 13px; }
  #bluebean-scope-dialog .options {
    margin-block: 18px 12px;
    display: flex;
    padding: 4px;
    background: var(--soft);
    border-radius: 12px;
    gap: 4px;
  }
  #bluebean-scope-dialog button, #bluebean-scope-dialog input {
    font: inherit; color: inherit;
  }
  #bluebean-scope-dialog button {
    cursor: pointer; font-weight: 500; border: 0; padding: 8px 15px;
    background: none; border-radius: 9px;
  }
  #bluebean-scope-dialog button:focus-visible, #bluebean-scope-dialog input:focus-visible {
    outline: 2px solid var(--blue); outline-offset: 2px;
  }
  #bluebean-scope-dialog button[disabled] { opacity: .48; cursor: default; }
  #bluebean-scope-dialog .options button { flex: 1; color: var(--hint); font-size: 13px; }
  #bluebean-scope-dialog .options button[aria-pressed=true] {
    color: var(--blue); background: var(--cr-card-background-color); box-shadow: 0 1px 5px #111b3521;
  }
  #bluebean-scope-dialog input[type=search] {
    width: 100%; background: none; border: 1px solid var(--edge); border-radius: 10px;
    padding: 9px 12px; font-size: 13px; margin: 2px 0 8px;
  }
  #bluebean-scope-dialog .list { max-height: min(260px,35dvh); overflow: auto; overscroll-behavior: contain; }
  #bluebean-scope-dialog label {
    display: flex; gap: 12px; align-items: center; min-height: 42px;
    padding: 9px 10px; border-radius: 9px; cursor: pointer;
  }
  #bluebean-scope-dialog label:hover { background: var(--soft); }
  #bluebean-scope-dialog label:has(:checked) { background: color-mix(in srgb, var(--blue) 8%, transparent); }
  #bluebean-scope-dialog label small { font-size: 11px; color: var(--hint); margin-inline-start: auto; }
  #bluebean-scope-dialog input[type=checkbox] { width: 16px; height: 16px; margin: 0; flex: none; accent-color: #3e63da; }
  #bluebean-scope-dialog .count { color: var(--blue); margin-block: 9px; }
  #bluebean-scope-dialog .hint { margin-top: 14px; font-size: 12px; line-height: 1.75; }
  #bluebean-scope-dialog .error { margin-top: 12px; color: light-dark(#bc3647,#ff9ca6); }
  #bluebean-scope-dialog .error:empty { display: none; }
  #bluebean-scope-dialog footer {
    position: sticky; bottom: 0; display: flex; gap: 8px; justify-content: flex-end;
    border-top: 1px solid var(--edge); background: var(--cr-card-background-color);
    padding: 13px 22px;
  }
  #bluebean-scope-dialog .save { color: white; background: #3b61dc; padding-inline: 22px; }
  #bluebean-scope-dialog .save:hover:not(:disabled) { background: #2f52ca; }
  #bluebean-scope-dialog .cancel:hover { background: var(--soft); }
`;

function bbElement<K extends keyof HTMLElementTagNameMap>(
    tag: K, text?: string, className?: string): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (text !== undefined) {
    node.textContent = text;
  }
  if (className) {
    node.className = className;
  }
  return node;
}

function bbSelectionLabel(envs: Environment[], selection: Selection): string {
  if (selection === null) {
    return '全部环境';
  }
  const enabled = new Set(selection);
  const names = envs.filter(e => enabled.has(e.id)).map(e => e.name);
  if (!names.length) {
    return '指定环境已移除';
  }
  const extra = names.length > 1 ? ' 等 ' + names.length + ' 个环境' : '';
  return names[0]! + extra + (names.length !== selection.length ? ' · 有变更' : '');
}

function bbOpenDialog(
    id: string, name: string, snapshot: ScopeState,
    onSaved: (state: ScopeState) => void, onClose: () => void) {
  const before = snapshot.scopes[id];
  if (before === undefined) {
    onClose();
    return;
  }
  let all = before === null;
  const valid = new Set(snapshot.envs.map(e => e.id));
  const selected = new Set((before || []).filter(s => valid.has(s)));
  const missing = (before?.length || 0) - selected.size;
  const dialog = bbElement('dialog');
  dialog.id = 'bluebean-scope-dialog';
  dialog.setAttribute('aria-labelledby', 'bluebean-dialog-title');
  const body = bbElement('div', undefined, 'body');
  const title = bbElement('h2', '应用环境');
  title.id = 'bluebean-dialog-title';
  const options = bbElement('div', undefined, 'options');
  options.setAttribute('role', 'group');
  options.setAttribute('aria-label', '扩展应用范围');
  const every = bbElement('button', '全部环境');
  const only = bbElement('button', '仅指定环境');
  options.append(every, only);
  const content = bbElement('div');
  const search = bbElement('input');
  search.type = 'search';
  search.autocomplete = 'off';
  search.placeholder = '搜索环境名称或编号';
  search.setAttribute('aria-label', '搜索环境');
  const list = bbElement('div', undefined, 'list');
  const count = bbElement('p', '', 'count');
  count.setAttribute('aria-live', 'polite');
  const info = bbElement('p');
  info.setAttribute('role', 'status');
  const error = bbElement('p', '', 'error');
  error.setAttribute('role', 'alert');
  const footer = bbElement('footer');
  const cancel = bbElement('button', '取消', 'cancel');
  const save = bbElement('button', '保存', 'save');
  footer.append(cancel, save);
  content.append(search, list, count);
  body.append(title, bbElement('p', name), options, content, info,
      bbElement('p', '范围控制网页脚本、工具栏操作和标签页网络规则。账号会话跟随所属环境。扩展后台、存储和浏览器全局权限仍共享。已打开的网页需刷新后完整生效。', 'hint'),
      error);
  dialog.append(body, footer);
  let saving = false;
  function update() {
    only.setAttribute('aria-pressed', String(!all));
    every.setAttribute('aria-pressed', String(all));
    content.hidden = all;
    save.disabled = saving || (!all && !selected.size);
    count.textContent = '已选择 ' + selected.size + ' / ' + snapshot.envs.length;
    info.textContent = all ? '适用于所有现有环境和以后新建的环境。' :
        missing ? '原选择中有 ' + missing + ' 个环境已移除，保存后将清理。' :
        '仅在勾选的环境中启用，新增环境不会自动加入。';
  }
  function fill() {
    const term = search.value.trim().toLowerCase();
    // Keep checked rows within reach after clearing a search. Don't reorder
    // during a click, which would move the next checkbox under the pointer.
    const matches = snapshot.envs.filter(
        e => !term || (e.name + ' ' + e.id).toLowerCase().includes(term));
    const visible = selected.size ? [
      ...matches.filter(e => selected.has(e.id)),
      ...matches.filter(e => !selected.has(e.id)),
    ] : matches;
    const fragment = document.createDocumentFragment();
    for (const entry of visible) {
      const label = bbElement('label');
      const box = bbElement('input');
      box.type = 'checkbox';
      box.value = entry.id;
      box.checked = selected.has(entry.id);
      box.addEventListener('change', () => {
        if (box.checked) {
          selected.add(entry.id);
        } else {
          selected.delete(entry.id);
        }
        update();
      });
      label.append(box, bbElement('span', entry.name));
      if (entry.name !== entry.id) {
        label.append(bbElement('small', entry.id));
      }
      fragment.append(label);
    }
    if (!visible.length) {
      fragment.append(bbElement('p', snapshot.envs.length ?
          '没有找到匹配的环境。' : '请先在“我的环境”中创建环境。'));
    }
    list.replaceChildren(fragment);
    list.scrollTop = 0;
    update();
  }
  search.addEventListener('input', fill);
  every.addEventListener('click', () => {
    all = true;
    update();
  });
  only.addEventListener('click', () => {
    all = false;
    fill();
    search.focus();
  });
  cancel.addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', e => {
    if (saving) {
      e.preventDefault();
    }
  });
  dialog.addEventListener('close', () => {
    dialog.remove();
    onClose();
  }, {once: true});
  save.addEventListener('click', async () => {
    if (saving || (!all && selected.size === 0)) {
      return;
    }
    saving = true;
    error.textContent = '';
    save.textContent = '保存中…';
    for (const el of dialog.querySelectorAll('button,input')) {
      el.setAttribute('disabled', '');
    }
    try {
      const result = await sendBlueBeanRequest<ScopeState>(
          bbScopeMessage, id, before, all ? null : Array.from(selected));
      onSaved(result);
      dialog.close();
    } catch (reason) {
      saving = false;
      save.textContent = '保存';
      for (const el of dialog.querySelectorAll('button,input')) {
        el.removeAttribute('disabled');
      }
      error.textContent = typeof reason === 'string' ? reason : '保存失败，请重试。';
      update();
    }
  });
  if (all) {
    update();
  } else {
    fill();
  }
  document.body.append(dialog);
  dialog.showModal();
}

async function bbInstallScopeEditor() {
  await customElements.whenDefined('extensions-manager');
  const manager = document.querySelector<HTMLElement&{updateComplete: Promise<boolean>}>('extensions-manager');
  if (!manager) {
    return;
  }
  await manager.updateComplete;
  const root = manager.shadowRoot;
  if (!root) {
    return;
  }
  document.head.append(bbElement('style', bbScopeDialogCss));
  const watched = new WeakSet<ShadowRoot>();
  let snapshot: ScopeState|null = null;
  let queued = false;
  let editing = false;
  let request = 0;
  let pending = false;
  let refreshNeeded = false;
  const observer = new MutationObserver(schedule);
  function watch(shadow: ShadowRoot) {
    if (watched.has(shadow)) {
      return;
    }
    watched.add(shadow);
    observer.observe(shadow, {
      childList: true, subtree: true, attributes: true, attributeFilter: ['id'],
    });
  }
  function schedule() {
    if (!queued) {
      queued = true;
      requestAnimationFrame(() => {
        queued = false;
        sync();
      });
    }
  }
  async function refresh() {
    if (pending || editing) {
      refreshNeeded = true;
      return;
    }
    refreshNeeded = false;
    pending = true;
    const seq = ++request;
    try {
      const value = await sendBlueBeanRequest<ScopeState>(bbScopeMessage);
      if (seq === request) {
        snapshot = value;
        schedule();
      }
    } catch {
      // The browser may still be starting up or the WebUI may be unloading.
      // Never interfere with the native manager's developer controls.
    } finally {
      pending = false;
      if (refreshNeeded && !editing) {
        void refresh();
      }
    }
  }
  async function edit(host: ExtensionView, button: HTMLButtonElement) {
    if (editing || !host.data?.id) {
      return;
    }
    editing = true;
    ++request;
    const {id, name} = host.data;
    button.disabled = true;
    const finish = () => {
      editing = false;
      button.disabled = false;
      if (button.isConnected) {
        button.focus({preventScroll: true});
      }
      // The list may have changed in another tab while the dialog was open.
      if (refreshNeeded) {
        void refresh();
      }
    };
    try {
      snapshot = await sendBlueBeanRequest<ScopeState>(bbScopeMessage);
      schedule();
      if (!host.isConnected || id !== host.data?.id) {
        finish();
        return;
      }
      bbOpenDialog(id, name, snapshot, state => {
        snapshot = state;
        schedule();
      }, finish);
    } catch {
      button.querySelector('span')!.textContent = '读取失败，点击重试';
      finish();
    }
  }
  function mount(host: ExtensionView, detail: boolean) {
    const shadow = host.shadowRoot;
    if (!shadow) {
      return;
    }
    watch(shadow);
    const data = host.data;
    let row = shadow.querySelector<HTMLDivElement>('.bluebean-row');
    if (!data?.id || snapshot?.scopes[data.id] === undefined) {
      row?.remove();
      return;
    }
    const anchor = shadow.querySelector(detail ? '#enable-section' : '#button-strip');
    if (!anchor) {
      return;
    }
    if (!row) {
      if (!shadow.querySelector('style[data-bluebean]')) {
        const style = bbElement('style', bbScopeRowCss);
        style.setAttribute('data-bluebean', '');
        shadow.append(style);
      }
      row = bbElement('div', undefined, detail ? 'bluebean-row detail' : 'bluebean-row');
      const button = bbElement('button', undefined, 'bluebean-scope');
      button.type = 'button';
      button.append(bbElement('span'));
      button.addEventListener('click', e => {
        e.preventDefault();
        e.stopPropagation();
        void edit(host, button);
      });
      row.append(bbElement('span', '应用环境'), button);
      if (detail) {
        anchor.after(row);
      } else {
        anchor.before(row);
      }
    }
    const button = row.querySelector('button')!;
    const label = bbSelectionLabel(snapshot.envs, snapshot.scopes[data.id]!);
    if (button.querySelector('span')!.textContent !== label) {
      button.querySelector('span')!.textContent = label;
    }
    button.title = '设置应用环境 · ' + label;
    button.setAttribute('aria-label', data.name + ' 应用环境 ' + label);
    button.setAttribute('aria-haspopup', 'dialog');
  }
  function sync() {
    const list = root!.querySelector('extensions-item-list')?.shadowRoot;
    if (list) {
      watch(list);
      for (const host of list.querySelectorAll<ExtensionView>('extensions-item')) {
        mount(host, false);
      }
    }
    const detail = root!.querySelector<ExtensionView>('extensions-detail-view');
    if (detail) {
      mount(detail, true);
    }
  }
  watch(root);
  window.addEventListener('focus', () => void refresh());
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
      void refresh();
    }
  });
  chrome.developerPrivate.onItemStateChanged.addListener(() => void refresh());
  await refresh();
  schedule();
}
void bbInstallScopeEditor();
