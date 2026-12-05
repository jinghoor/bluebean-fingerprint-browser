// Regression checks for the product-owned conversation layout and divider.
// This test only parses the plugin/native contract. It never starts DSH or a
// browser window, so it is safe to run while the user's browser is open.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const client = fs.readFileSync(
  path.join(__dirname, '../lan_seats/lib/client.js'), 'utf8');
const native = fs.readFileSync(
  path.join(__dirname, '../patches/new-files/chrome/browser/env/env_overlay.cc'),
  'utf8');

assert.match(client, /function ConversationDockToggle\(\{ sessionId \}\)/);
assert.match(client, /data-lan-conversation-docked=true/);
assert.match(client, /data-lan-conversation-dock-mode=left/);
assert.doesNotMatch(client, /切换为悬浮/);

// Exercise the component's initial notification in a tiny DOM/React fixture.
// This catches regressions where the button is rendered but the native host is
// never told which layout to use.
const definition = client.match(
  /^    function ConversationDockToggle\(\{ sessionId \}\) \{[\s\S]*?^    \}/m)?.[0];
assert.ok(definition, 'conversation dock component must remain extractable');
const actions = [];
const styleProperties = new Map();
const saved = new Map([['lan-conversation-dock-mode-v1', 'floating']]);
const element = {
  dataset: {},
  style: {
    setProperty: (name, value) => styleProperties.set(name, value),
    getPropertyValue: name => styleProperties.get(name) || '',
  },
};
const sidebar = { getBoundingClientRect: () => ({ width: 280 }) };
const handle = {
  dataset: {}, setAttribute: () => {}, focus: () => {}, remove: () => {},
  setPointerCapture: () => {}, hasPointerCapture: () => false,
};
const column = { append: () => {}, style: element.style };
const effects = [];
let refs;
let state;
let frame;
let queuedFrames = 0;
let cleanup;
const context = {
  React: {
    useState: initial => [state ??= initial(), value => { state = value; }],
    useRef: initial => {
      const index = refs.index++;
      return refs.values[index] ??= { current: index === 1 ? { closest: () => column } : initial };
    },
    useEffect: () => {},
    useLayoutEffect: effect => effects.push(effect),
  },
  document: {
    documentElement: element,
    querySelector: () => sidebar,
    createElement: () => handle,
  },
  localStorage: { getItem: name => saved.get(name), setItem: (name, value) => saved.set(name, value) },
  conversationLayoutWrite: Promise.resolve(),
  call: () => Promise.resolve({ ok: true }),
  ResizeObserver: class { observe() {} disconnect() {} },
  addEventListener: () => {},
  removeEventListener: () => {},
  innerWidth: 1200,
  requestAnimationFrame: callback => { queuedFrames++; frame = callback; return 1; },
  cancelAnimationFrame: () => { frame = null; },
  console: { info: message => actions.push(JSON.parse(message.slice('LAN_OVERLAY_UI:'.length))) },
  h: (type, props, ...children) => ({ type, props, children }),
};
const component = vm.runInNewContext(`(${definition})`, context);
function render() {
  refs ??= { values: [] };
  refs.index = 0;
  if (cleanup) cleanup();
  const output = component({ sessionId: 'fixture-session' });
  cleanup = effects.shift()();
  return output.children;
}
const buttons = render();
assert.equal(element.dataset.lanConversationDockMode, 'left');
assert.equal(styleProperties.get('--lan-sidebar-width'), '280px');
assert.equal(actions.at(-1).docked_left, true);
assert.equal(actions.at(-1).conversation_width, 408);
handle.onpointerdown({ button: 0, pointerId: 1, clientX: 688 });
handle.onpointermove({ pointerId: 1, clientX: 715 });
handle.onpointermove({ pointerId: 1, clientX: 768 });
assert.equal(queuedFrames, 1);
frame();
assert.equal(actions.at(-1).action, 'dock-resize');
assert.equal(actions.at(-1).conversation_width, 488);
assert.equal(saved.has('lan-conversation-width-v1'), false);
handle.onpointerup({ pointerId: 1, clientX: 768 });
assert.equal(actions.at(-1).action, 'dock-resize-end');
assert.equal(saved.get('lan-conversation-width-v1'), '488');
buttons[1].props.onClick();
render();
assert.equal(actions.at(-1).fixed_right, true);
assert.equal(actions.at(-1).conversation_width, 488);
handle.onpointerdown({ button: 0, pointerId: 2, clientX: 712 });
handle.onpointermove({ pointerId: 2, clientX: 650 });
frame();
assert.equal(actions.at(-1).conversation_width, 550);
handle.onpointercancel({ pointerId: 2 });
assert.equal(actions.at(-1).conversation_width, 488);
const actionCountAfterFirstMount = actions.length;
render();
assert.equal(actions.length, actionCountAfterFirstMount,
  'remounting the header must not trigger a second native relayout');

assert.match(native, /SetPageBackground\(bool transparent\)/);
assert.match(native, /DockedSidebarBounds\(\)/);
assert.match(native, /DockedConversationBounds\(\)/);
assert.match(native, /return IsInteractivePoint\(point\)/);
assert.match(native, /\*action != "dock"/);
assert.match(native, /\*action != "undock"/);
assert.match(native, /\*action != "dock-mode"/);
assert.match(native, /fixed_right_/);
assert.match(native, /right_reserved/);
assert.match(native, /EffectiveConversationWidth/);
assert.match(native, /docked_left_ \?/);
assert.match(native, /resizing_conversation_/);
assert.match(native, /canvas->DrawRect\(gfx::RectF\(DockedSidebarBounds\(\)\)/);
assert.match(native, /canvas->DrawRect\(gfx::RectF\(DockedConversationBounds\(\)\)/);

console.log('PASS: both layouts, live resizing, committed width, cancellation and native hit regions.');
