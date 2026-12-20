'use strict';

const $ = id => document.getElementById(id);
const text = (id, value) => {
  const node = $(id), next = String(value ?? '');
  if (node.textContent !== next) node.textContent = next;
};
const make = (tag, value, className) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
};
const env = $('check-context')?.dataset.env || '';
document.documentElement.dataset.envId = env;
const api = (() => {
  const context = $('check-context'), key = context?.dataset.key;
  context?.remove();
  return async (path, data = {}) => {
    if (!env || !key) throw new Error('检测入口已过期，请重新打开环境。');
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), data.action === 'open' ? 34000 : 14000);
    try {
      const response = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...data, env, key}), credentials:'omit', cache:'no-store',
        redirect:'error', signal:controller.signal});
      const row = await response.json();
      if (!response.ok || !row.ok) {
        const error = new Error(row.error || '操作失败，请重试。');
        error.retry = response.status >= 500;
        throw error;
      }
      return row;
    } catch (error) {
      if (error.name !== 'AbortError' && !(error instanceof TypeError) && !(error instanceof SyntaxError)) throw error;
      throw Object.assign(new Error('本地检测服务未响应，请稍后重试。'), {retry:true});
    } finally { clearTimeout(timeout); }
  };
})();
let result = null, busy = false, run = 0, accounts = [], opening = '', accountLoading = false;
const codes = new Map(), passwords = new Map();
let codeRequests = 0;
text('lang', navigator.languages.join(', '));
text('tz', Intl.DateTimeFormat().resolvedOptions().timeZone);
text('intl', Intl.DateTimeFormat().resolvedOptions().locale);
text('ua', navigator.userAgent);
text('platform', navigator.userAgentData?.platform || navigator.platform);
text('screen', screen.width + ' × ' + screen.height + ' · ' + Math.round(devicePixelRatio * 100) + '%');

function accountMessage(message, error = false) {
  text('account-message', message);
  $('account-message').dataset.tone = error ? 'error' : 'status';
}
function button(label, action, primary = false) {
  const el = make('button', label, 'btn' + (primary ? ' primary' : ''));
  el.disabled = busy;
  el.addEventListener('click', () => decide(action));
  $('actions').appendChild(el);
}
function countryName(country = '') {
  if (!/^[a-z]{2}$/i.test(country)) return country;
  try {
    const code = country.toUpperCase();
    const name = new Intl.DisplayNames(['zh-CN'], {type:'region'}).of(code);
    return name && name !== code ? name + ' (' + code + ')' : code;
  } catch { return country; }
}
function timezoneName(zone, at) {
  if (!zone) return '';
  try {
    const parts = new Intl.DateTimeFormat('en', {timeZone:zone, timeZoneName:'longOffset'})
      .formatToParts(new Date((at || Date.now()/1000) * 1000));
    const offset = parts.find(p => p.type === 'timeZoneName')?.value;
    return [zone, offset?.replace('GMT', 'UTC')].filter(Boolean).join(' · ');
  } catch { return zone; }
}
const latency = ms => Number.isFinite(ms) && ms >= 0 ? ms + ' ms' : '';
function renderIP(row, querying) {
  const geo = row.geo || {}, ip = row.exit_ip || '';
  const route = {direct:'直连', system:'系统代理', proxy:'环境代理'}[row.route];
  const direct = row.status === 'direct' || row.route === 'direct';
  text('mode', direct ? '直连' : route ? route + (row.ip_mode === 'dynamic' ? ' · 动态 IP' : ' · 静态 IP') : '等待检测');
  const placeholder = querying ? '正在查询出口 IP…' : '出口 IP 暂未取得';
  text('ipnum', ip || placeholder);
  $('ipnum').className = !ip ? 'empty' : ip.length > 16 ? 'long' : '';
  $('copy-ip').hidden = !ip;
  $('family').hidden = !ip;
  text('family', geo.version === 6 || ip.includes(':') ? 'IPv6' : 'IPv4');
  text('current', ip || placeholder);
  text('expected', row.expected_exit_ip || '尚未保存');
  $('comparison').hidden = direct || !route || (row.ip_mode === 'dynamic' && !row.expected_exit_ip);
  const list = $('geo'), fields = [];
  const location = [...new Set([countryName(geo.country), geo.region, geo.city].filter(Boolean))].join(' · ');
  const coords = Number.isFinite(geo.latitude) && Number.isFinite(geo.longitude) ?
    geo.latitude + ', ' + geo.longitude : '';
  const add = (label, value) => {
    if (!value) return;
    const div = make('div');
    div.append(make('dt', label), make('dd', value));
    fields.push(div);
  };
  add('IP 归属地', location || geo.location);
  add('网络运营商', geo.provider || (geo.org !== geo.asn && geo.org));
  add('自治系统 ASN', geo.asn);
  add('当地时区', timezoneName(geo.timezone, row.checked_at));
  add('近似坐标', coords);
  add('邮政编码', geo.postal);
  add('主机名', geo.hostname);
  if (!fields.length && ip) add('IP 归属地', '查询来源未提供位置信息');
  list.replaceChildren(...fields);
  const sources = row.exit_sources || [];
  $('source').hidden = !ip && !row.checked_at;
  text('ip-source', [row.ip_source, latency(geo.latency_ms), sources.length > 1 ?
    (new Set(sources.map(s => s.ip)).size === 1 ? sources.length + ' 个来源一致' :
      row.ip_conflict ? '同协议多出口' : '双栈出口') : ''].filter(Boolean).join(' · '));
  text('checked', row.checked_at ? '检测于 ' + new Date(row.checked_at * 1000).toLocaleTimeString('zh-CN', {hour12:false})
    + (row.elapsed_ms !== undefined ? ' · 用时 ' + (row.elapsed_ms < 1000 ? latency(row.elapsed_ms) :
        (row.elapsed_ms/1000).toFixed(1) + ' 秒') : '') :
    (ip && querying ? '正在检测网站…' : ''));
  $('observations').hidden = sources.length < 2;
  $('source-list').replaceChildren(...sources.map(s => {
    const row = make('div', undefined, 'source-row');
    row.append(make('span', s.source + ' · IPv' + s.version), make('b', s.ip), make('span', latency(s.latency_ms)));
    return row;
  }));
}

const defaultSites = ['Google','Facebook','Instagram','TikTok','百度','哔哩哔哩'];
const siteNodes = new Map();
function renderSites(row) {
  const sites = row.sites || defaultSites;
  const running = row.status === 'checking' || row.checking_network;
  let ok = 0, restricted = 0, offline = 0;
  if (sites.join('|') !== [...siteNodes.keys()].join('|')) {
    siteNodes.clear();
    $('services').replaceChildren();
    for (const name of sites) {
      const el = make('div', undefined, 'svc');
      el.dataset.site = name;
      const icon = make('span', name[0], 'site-icon');
      icon.setAttribute('aria-hidden', 'true');
      const detail = make('div'), data = make('div', '', 'site-data');
      const chip = make('span', '', 'chip');
      detail.append(make('div', name, 'site-name'), data);
      el.append(icon, detail, chip);
      $('services').appendChild(el);
      siteNodes.set(name, {el, data, chip});
    }
  }
  for (const [name, {el, data, chip}] of siteNodes) {
    const item = row.probes?.[name];
    let state = 'pending', label = running ? '检测中' : '未检测';
    let info = '';
    if (item?.retrying) {
      label = '正在自动复测';
      info = '首次连接未成功';
    } else if (item) {
      if (item.ok) { state = 'ok'; label = item.recovered ? '复测通过' : '可连接'; ok++; }
      else if (item.reachable) {
        state = 'restricted';
        label = item.status >= 500 ? '服务异常' : [403,412,429,451].includes(item.status) ? '站点限制' : '响应异常';
        restricted++;
      } else { state = 'bad'; label = '未连通'; offline++; }
      const error = /Timeout/.test(item.error) ? '连接超时' : item.error === 'SSLError' ? '证书错误' :
        item.error === 'ProxyError' ? '代理连接失败' : '';
      info = [latency(item.latency_ms), item.status ? 'HTTP ' + item.status : error,
        item.attempts > 1 && !item.ok ? '已复测' : ''].filter(Boolean).join(' · ');
    }
    data.textContent = info;
    chip.className = 'chip ' + state;
    chip.textContent = label;
    el.title = [name, label, info, item?.probe_host, item?.first_error && '首次连接未成功'].filter(Boolean).join(' · ');
  }
  const done = ok + restricted + offline;
  const counts = [restricted ? restricted + ' 个响应异常' : '', offline ? offline + ' 个未连通' : ''].filter(Boolean);
  const summary = $('summary');
  if (running) summary.textContent = '已检测 ' + done + ' / ' + sites.length;
  else if (!done) summary.textContent = '等待检测';
  else summary.replaceChildren(make('strong', ok + ' / ' + sites.length + ' 可连接'),
    counts.length ? ' · ' + counts.join(' · ') : '');
  $('progress').className = running ? 'running' : '';
  $('progress').firstElementChild.style.width = (sites.length ? 100 * (running ? done : ok)/sites.length : 0) + '%';
}

function render(row) {
  const previous = result;
  result = row;
  const label = row.display_name || previous?.display_name || env;
  text('env', label);
  $('env').title = label;
  document.title = label ? label + ' · 环境检测' : '环境检测 · 蓝豆';
  const querying = !!(row.checking_network || ['checking','restarting'].includes(row.status));
  $('refresh').disabled = busy || querying;
  $('refresh').classList.toggle('working', querying);
  $('close').disabled = busy || row.status === 'restarting';
  renderIP(row, querying);
  renderSites(row);
  const conflict = row.ip_conflict;
  let tone = '', message = '', detail = '';
  const actionsKey = [row.status, row.unlocked, conflict, busy].join('/');
  const changed = $('actions').dataset.state !== actionsKey;
  if (changed) {
    $('actions').replaceChildren();
    $('actions').dataset.state = actionsKey;
  }
  if (row.status === 'restarting') {
    message = '正在重启此环境，完成后会自动重新检测。';
  } else if (row.status === 'restart_required') {
    tone = 'warn'; message = row.error;
    if (changed) button('重启此环境并重新检测', 'restart', true);
  } else if (['error','stale','idle'].includes(row.status)) {
    tone = 'error'; message = row.error || '检测记录已失效，请重新检测。';
  } else if (row.status === 'mismatch' && !row.unlocked) {
    tone = 'warn';
    message = conflict ? '检测到多个不同的出口 IP，继续访问存在账号风险。' : '本次出口与已保存的 IP 不一致，继续访问存在账号风险。';
    detail = '接受本次风险仅在此次打开期间有效，不会覆盖已保存的 IP。';
    if (changed) {
      button('接受本次风险，继续访问', 'continue_once', true);
      button('改为动态 IP 并继续', 'dynamic');
    }
  } else if (row.status === 'unrecorded' && !row.unlocked) {
    tone = 'warn';
    message = conflict ? '尚未保存静态 IP，多个来源返回了不同出口，请确认网络后重试。' :
      '此环境尚未保存出口 IP。请先核对当前地址。';
    if (changed) {
      if (!conflict) button('保存当前 IP 并继续', 'baseline', true);
      button('使用动态 IP 并继续', 'dynamic');
    }
  } else if (!row.unlocked) {
    message = '正在通过当前环境查询出口 IP…';
  } else {
    tone = 'success';
    message = row.status === 'direct' ? '直连模式已放行，无需核对静态 IP。' :
      row.decision === 'continue_once' ? '已接受本次 IP 变化风险，已保留原静态 IP。' :
      row.ip_mode === 'dynamic' ? '动态 IP 已连接，可以打开账号网站。' :
      '出口 IP 检查通过，可以打开账号网站。';
    if (row.warning) { tone = 'warn'; message = row.warning; }
    if (conflict) { tone = 'warn'; detail = '同一协议出现多个出口，网站看到的 IP 可能不同。'; }
  }
  $('notice').className = 'notice ' + tone;
  $('status').className = 'status ' + tone;
  $('state-icon').setAttribute('href', tone === 'success' ? '#verified' : '#info');
  text('status', message);
  text('explain', detail);
  updateAccountButtons();
}
function updateAccountButtons() {
  const allowed = !!result?.unlocked && !busy;
  text('account-hint', allowed ? '打开账号时将使用该账号的独立会话。' : '完成检测和风险确认后，即可打开账号。');
  for (const el of $('account-list').querySelectorAll('[data-open-account]')) {
    const account = accounts.find(a => a.account_id === el.dataset.openAccount);
    el.disabled = !allowed || !!opening || !account?.can_open;
    el.textContent = opening === account?.account_id ? '打开中' : '打开';
    el.title = !account?.can_open ? '请在“我的环境”中补充账号网站地址' : allowed ? '打开此账号的网站' : '请先完成代理检测和风险确认';
  }
}
function hidePassword(state) {
  state.generation = (state.generation || 0) + 1;
  clearTimeout(state.timer); state.valueText = ''; state.deadline = 0; state.loading = false;
  if (state.value) { state.value.textContent = '••••••••'; state.copy.disabled = true; state.reveal.textContent = '显示'; state.reveal.disabled = false; }
}
function clearCredentials() {
  for (const state of passwords.values()) hidePassword(state);
  for (const state of codes.values()) { state.code = ''; state.deadline = 0; state.generation = (state.generation || 0) + 1; state.loading = false; if (state.value) state.value.textContent = '······'; }
}
function renderAccounts() {
  clearCredentials(); passwords.clear(); codes.clear();
  const list = $('account-list'); list.replaceChildren(); text('account-count', String(accounts.length));
  $('account-search').hidden = accounts.length < 3;
  $('filter-empty').hidden = true;
  if ($('account-search').hidden) $('account-search').value = '';
  if (!accounts.length) {
    const empty = document.createElement('p'); empty.className = 'account-empty';
    empty.textContent = '此环境尚未绑定账号。可在“我的环境”中选择已有账号或添加新账号。'; list.appendChild(empty); return;
  }
  for (const account of accounts) {
    const card = document.createElement('article'); card.className = 'account'; card.dataset.account = account.account_id;
    const main = document.createElement('div'); main.className = 'account-main';
    if (account.icon) { const icon = document.createElement('img'); icon.src = account.icon; icon.alt = ''; icon.width = icon.height = 24; main.appendChild(icon); }
    const identity = document.createElement('div'); identity.className = 'account-identity';
    const name = document.createElement('strong'); name.textContent = account.platform || '网站账号'; identity.appendChild(name);
    const status = {user_confirmed:'上次已确认登录', login_required:'需登录', verification_required:'需验证',
      saved:'已保存 · 登录待确认', unknown:'登录待确认'}[account.status] || '登录待确认';
    const recorded = account.status_at ? new Date(account.status_at * 1000) : null;
    const stamp = recorded?.toLocaleString('zh-CN', {month:'numeric', day:'numeric', hour:'2-digit', minute:'2-digit', hour12:false});
    const loginState = make('div', status + (stamp ? ' · ' + stamp : ''), 'login-state');
    loginState.dataset.kind = account.status;
    if (recorded) loginState.title = recorded.toLocaleString('zh-CN');
    identity.appendChild(loginState);
    main.appendChild(identity);
    const open = document.createElement('button'); open.className = 'btn account-open'; open.dataset.openAccount = account.account_id;
    open.setAttribute('aria-label', '打开 ' + (account.platform || '') + ' ' + (account.login || ''));
    open.addEventListener('click', () => openAccount(account)); main.appendChild(open); card.appendChild(main);
    const details = document.createElement('div'); details.className = 'account-details';
    const loginRow = document.createElement('div'); loginRow.className = 'account-field account-login-row';
    const loginLabel = document.createElement('span'); loginLabel.className = 'credential-label'; loginLabel.textContent = '账号'; loginRow.appendChild(loginLabel);
    const login = document.createElement('span'); login.className = 'account-login-value'; login.textContent = account.login || '未设置'; login.title = account.login || ''; loginRow.appendChild(login);
    if (account.login) {
      const copyLogin = document.createElement('button'); copyLogin.className = 'account-login-copy'; copyLogin.type = 'button'; copyLogin.textContent = '复制';
      copyLogin.setAttribute('aria-label', '复制 ' + (account.platform || '') + ' 登录账号');
      copyLogin.addEventListener('click', async () => { try { await copyText(account.login); copyLogin.textContent = '已复制'; clearTimeout(copyLogin.copiedTimer); copyLogin.copiedTimer = setTimeout(() => { if (copyLogin.isConnected) copyLogin.textContent = '复制'; }, 1600); } catch (error) { accountMessage(error.message, true); } });
      loginRow.appendChild(copyLogin);
    }
    details.appendChild(loginRow);
    if (account.username) {
      const usernameRow = document.createElement('div'); usernameRow.className = 'account-field';
      const usernameLabel = document.createElement('span'); usernameLabel.className = 'credential-label'; usernameLabel.textContent = '用户名';
      const username = document.createElement('span'); username.className = 'account-login-value'; username.textContent = account.username; username.title = account.username;
      usernameRow.append(usernameLabel, username); details.appendChild(usernameRow);
    }
    card.appendChild(details);
    const credential = document.createElement('div'); credential.className = 'account-credential';
    const label = document.createElement('span'); label.className = 'credential-label'; label.textContent = '密码'; credential.appendChild(label);
    const passwordValue = document.createElement('span'); passwordValue.className = 'credential-value';
    passwordValue.textContent = account.has_password ? '••••••••' : '未保存'; credential.appendChild(passwordValue);
    if (account.has_password) {
      const reveal = document.createElement('button'); reveal.className = 'credential-reveal'; reveal.type = 'button'; reveal.textContent = '显示';
      reveal.setAttribute('aria-label', '显示或隐藏 ' + account.platform + ' 密码');
      const copy = document.createElement('button'); copy.className = 'credential-reveal'; copy.type = 'button'; copy.textContent = '复制'; copy.disabled = true;
      copy.setAttribute('aria-label', '复制 ' + account.platform + ' 密码');
      const state = {value:passwordValue, reveal, copy, generation:0}; passwords.set(account.account_id, state);
      reveal.addEventListener('click', () => state.valueText ? hidePassword(state) : loadPassword(account.account_id));
      copy.addEventListener('click', () => copyPassword(account.account_id)); credential.append(reveal, copy);
    }
    card.appendChild(credential);
    const otp = document.createElement('div'); otp.className = 'account-otp';
    const otpLabel = document.createElement('span'); otpLabel.className = 'credential-label'; otpLabel.textContent = '2FA'; otp.appendChild(otpLabel);
    if (account.has_otp) {
      const value = document.createElement('button'); value.className = 'otp-code'; value.textContent = '······'; value.title = '点击复制验证码';
      value.setAttribute('aria-label', '复制 ' + account.platform + ' 2FA 验证码');
      const remaining = document.createElement('button'); remaining.className = 'otp-time'; remaining.textContent = '生成中…'; remaining.type = 'button';
      const state = {value, remaining, generation:0}; codes.set(account.account_id, state);
      remaining.addEventListener('click', () => loadCode(account.account_id)); value.addEventListener('click', () => copyCode(account.account_id));
      otp.append(value, remaining);
    } else { const note = document.createElement('span'); note.className = 'muted'; note.textContent = '未设置'; otp.appendChild(note); }
    card.appendChild(otp); list.appendChild(card);
  }
  updateAccountButtons(); filterAccounts(); refreshCodes();
}
function filterAccounts() {
  const term = $('account-search').value.trim().toLowerCase();
  let found = 0;
  for (const [index, node] of Array.from($('account-list').querySelectorAll('.account')).entries()) {
    const a = accounts[index];
    node.hidden = !!term && ![a.platform, a.login, a.label, a.username].some(v => v?.toLowerCase().includes(term));
    if (node.hidden) {
      const password = passwords.get(a.account_id);
      if (password) hidePassword(password);
    } else found++;
  }
  $('filter-empty').hidden = !accounts.length || found > 0;
}
async function loadAccounts() {
  if (accountLoading) return; accountLoading = true; $('accounts-refresh').disabled = true;
  clearCredentials();
  try { const row = await api('/accounts', {}); accounts = row.accounts; renderAccounts(); accountMessage(''); }
  catch (error) { accounts = []; renderAccounts(); $('account-list').replaceChildren(); accountMessage('账号载入失败，请刷新账号列表。' + error.message, true); }
  finally { accountLoading = false; $('accounts-refresh').disabled = false; }
}
async function openAccount(account) {
  if (opening || busy || !result?.unlocked) return;
  opening = account.account_id; updateAccountButtons(); accountMessage('');
  for (const state of passwords.values()) hidePassword(state);
  try { await api('/account', {action:'open', account_id:account.account_id}); accountMessage('已切换到 ' + account.platform + ' 账号网站。'); }
  catch (error) { accountMessage(error.message, true); }
  finally { opening = ''; updateAccountButtons(); }
}
async function loadCode(id) {
  const state = codes.get(id);
  if (!state || document.hidden || !state.value.isConnected) return;
  if (state.loading) return state.pending;
  if (codeRequests >= 4) return;
  codeRequests++; state.loading = true; const generation = state.generation;
  if (!state.deadline || state.deadline <= performance.now()) state.value.textContent = '······';
  state.pending = (async () => {
    try {
      const row = await api('/account', {action:'totp', account_id:id});
      if (codes.get(id) !== state || state.generation !== generation || document.hidden) return;
      state.code = row.code; state.deadline = performance.now() + Math.max(0, row.expires_at - row.server_time) * 1000;
      if (state.failed && $('account-message').textContent === state.lastError &&
          ![...codes.values()].some(other => other !== state && other.failed)) accountMessage('');
      state.value.textContent = row.code; state.failed = false; state.remaining.textContent = Math.max(0, Math.ceil((state.deadline-performance.now())/1000)) + ' 秒后更新';
    } catch (error) {
      if (codes.get(id) !== state || state.generation !== generation) return;
      state.failed = true; state.lastError = error.message; state.code = ''; state.value.textContent = '······'; state.remaining.textContent = '重试'; accountMessage(error.message, true);
    } finally { codeRequests--; if (state.generation === generation) { state.loading = false; state.pending = null; } }
  })();
  return state.pending;
}
async function refreshCodes() {
  const ids = [...codes.keys()]; let index = 0;
  await Promise.all(Array.from({length:Math.min(4,ids.length)}, async () => { while (index < ids.length && !document.hidden) await loadCode(ids[index++]); }));
}
async function copyText(value) {
  try { await navigator.clipboard.writeText(value); }
  catch {
    const field = document.createElement('textarea'); field.value = value; field.className = 'clipboard-field'; document.body.appendChild(field);
    try { field.select(); if (!document.execCommand('copy')) throw new Error('复制失败，请手动复制。'); }
    finally { field.value = ''; field.remove(); }
  }
}
async function copyCode(id) {
  const state = codes.get(id); if (!state) return;
  if (state.loading) await state.pending;
  if (codes.get(id) !== state) return;
  try {
    if (!state.code || state.deadline - performance.now() < 1000) await loadCode(id);
    if (codes.get(id) !== state || !state.code || state.deadline <= performance.now()) return;
    await copyText(state.code); state.remaining.textContent = '已复制'; state.copiedUntil = performance.now() + 1600;
  } catch (error) { accountMessage(error.message, true); }
}
async function loadPassword(id) {
  const state = passwords.get(id); if (!state || state.loading || document.hidden) return;
  state.loading = true; state.reveal.disabled = true; const generation = state.generation;
  try {
    const row = await api('/account', {action:'credential', field:'password', account_id:id});
    if (passwords.get(id) !== state || generation !== state.generation || document.hidden) return;
    state.valueText = row.value; state.deadline = performance.now() + Math.max(0, row.expires_at - row.server_time) * 1000;
    state.value.textContent = row.value; state.reveal.textContent = '隐藏'; state.copy.disabled = false;
    state.timer = setTimeout(() => hidePassword(state), Math.max(1, state.deadline-performance.now()));
  } catch (error) { if (generation === state.generation) { hidePassword(state); accountMessage(error.message, true); } }
  finally { if (generation === state.generation) { state.loading = false; state.reveal.disabled = false; } }
}
async function copyPassword(id) {
  const state = passwords.get(id); if (!state?.valueText || state.deadline <= performance.now()) { if (state) hidePassword(state); return; }
  try { await copyText(state.valueText); accountMessage('密码已复制。页面中的密码将在 15 秒内自动隐藏。'); }
  catch (error) { accountMessage(error.message, true); }
}
setInterval(() => {
  for (const state of passwords.values()) if (state.valueText && state.deadline <= performance.now()) hidePassword(state);
  if (document.hidden) return;
  for (const [id, state] of codes) {
    if (state.failed || !state.value?.isConnected) continue;
    const seconds = Math.max(0, Math.ceil(((state.deadline || 0) - performance.now()) / 1000));
    if (performance.now() >= (state.copiedUntil || 0)) state.remaining.textContent = seconds ? seconds + ' 秒后更新' : '正在更新…';
    if (!seconds) { state.value.textContent = '······'; loadCode(id); }
  }
}, 1000);
document.addEventListener('visibilitychange', () => { if (document.hidden) clearCredentials(); else refreshCodes(); });
window.addEventListener('pagehide', clearCredentials);
window.addEventListener('blur', () => { for (const state of passwords.values()) hidePassword(state); });
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function readStatus(row, token) {
  for (let attempt = 0; token === run; attempt++) {
    try { return await api('/status', {receipt:row?.receipt, revision:row?.revision}); }
    catch (error) {
      if (!error.retry || attempt >= 2) throw error;
      await sleep(350 * (attempt + 1));
    }
  }
}
async function follow(row, token) {
  const deadline = Date.now() + 60000;
  while (token === run) {
    busy = false;
    render(row);
    if (row.inherited && row.unlocked && row.auto_open_url) {
      const target = new URL(row.auto_open_url);
      if (['https:', 'http:'].includes(target.protocol) && !target.username && !target.password) {
        location.replace(target.href);
        return;
      }
    }
    if (!(row.checking_network || ['checking','restarting'].includes(row.status) || (row.allowed && !row.unlocked))) return;
    if (Date.now() >= deadline) throw new Error('检测超时，请重新检测。');
    await sleep(row.status === 'restarting' ? 650 : 75);
    row = await readStatus(row, token);
  }
}
function failed(token, error) {
  if (token !== run) return;
  busy = false;
  render({status:'error', error:error.message, display_name:result?.display_name || env});
}
async function start(force = false) {
  if (busy) return;
  const token = ++run;
  busy = true;
  render({status:'checking', display_name:result?.display_name || env, route:result?.route,
    ip_mode:result?.ip_mode, expected_exit_ip:result?.expected_exit_ip});
  try { await follow(await api('/check', {force}), token); }
  catch (error) { failed(token, error); }
}
async function decide(action) {
  if (busy) return;
  const token = ++run;
  busy = true;
  updateAccountButtons();
  for (const el of $('actions').querySelectorAll('button')) el.disabled = true;
  $('close').disabled = $('refresh').disabled = true;
  try {
    await api('/decision', {action, receipt:result?.receipt || ''});
    if (action === 'close') {
      clearCredentials();
      text('status', '环境已关闭。');
      return;
    }
    if (action === 'restart') {
      busy = false;
      await start(true);
      return;
    }
    await follow(await readStatus(null, token), token);
    if (token === run) $('account-list').querySelector('[data-open-account]:not(:disabled)')?.focus({preventScroll:true});
  } catch (error) { failed(token, error); }
}
$('refresh').addEventListener('click', () => start(true));
$('close').addEventListener('click', () => decide('close'));
$('accounts-refresh').addEventListener('click', loadAccounts);
$('account-search').addEventListener('input', filterAccounts);
$('copy-ip').addEventListener('click', async () => {
  if (!result?.exit_ip) return;
  try {
    await copyText(result.exit_ip);
    const button = $('copy-ip');
    button.dataset.done = 'true';
    clearTimeout(button.copiedTimer);
    button.copiedTimer = setTimeout(() => delete button.dataset.done, 1500);
  } catch { window.getSelection().selectAllChildren($('ipnum')); }
});
start();
loadAccounts();
