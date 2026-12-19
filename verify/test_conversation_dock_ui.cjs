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
let handle;
let previewVisible = false;
const dividers = [];
const observations = [];
const attributes = new Set();
const cssWidth = name => parseInt(styleProperties.get(name), 10);
const rightbar = { getBoundingClientRect: () => {
  const width = previewVisible ? cssWidth('--lan-file-preview-preferred') : 0;
  return { left: 1200 - width, width };
} };
Object.assign(element, {
  querySelector: () => rightbar, append: divider => dividers.push(divider),
  hasAttribute: key => attributes.has(key), removeAttribute: key => attributes.delete(key),
  toggleAttribute: (key, value) => value ? attributes.add(key) : attributes.delete(key),
});
const column = {
  append: divider => { handle = divider; }, closest: () => element,
  getBoundingClientRect: () => {
    const width = cssWidth('--lan-conversation-preferred');
    return { width, right: element.dataset.lanConversationDockMode === 'left' ? width + 280
      : rightbar.getBoundingClientRect().left };
  },
};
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
    createElement: () => ({ dataset: {}, setAttribute() {}, focus() {}, remove() {},
      setPointerCapture() {}, hasPointerCapture: () => false }),
  },
  localStorage: { getItem: name => saved.get(name), setItem: (name, value) => saved.set(name, value) },
  conversationLayoutWrite: Promise.resolve(),
  call: () => Promise.resolve({ ok: true }),
  ResizeObserver: class {
    constructor(callback) { observations.push(callback); }
    observe() {}
    disconnect() {}
  },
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

previewVisible = true;
observations.at(-1)();
assert.equal(attributes.has('data-lan-preview-linked'), true);
const [previewDivider, sharedDivider] = dividers.slice(-2);
const start = (divider, x) => divider.onpointerdown({ button: 0, pointerId: 3, clientX: x });
const move = (divider, x) => { divider.onpointermove({ pointerId: 3, clientX: x }); frame(); };
const end = (divider, x) => divider.onpointerup({ pointerId: 3, clientX: x });
start(sharedDivider, 780);
move(sharedDivider, 840);
assert.equal(cssWidth('--lan-conversation-preferred'), 548);
assert.equal(cssWidth('--lan-file-preview-preferred'), 360);
assert.equal(saved.get('lan-conversation-width-v1'), '488');
end(sharedDivider, 840);
assert.equal(saved.get('lan-conversation-width-v1'), '548');
assert.equal(saved.get('lan-file-preview-width-v1'), '360');
start(previewDivider, 840);
move(previewDivider, 820);
assert.equal(cssWidth('--lan-conversation-preferred'), 548);
assert.equal(cssWidth('--lan-file-preview-preferred'), 372); // clamped at the sidebar
previewDivider.onpointercancel({ pointerId: 3 });
assert.equal(cssWidth('--lan-file-preview-preferred'), 360);
start(previewDivider, 840);
end(previewDivider, 890);
assert.equal(saved.get('lan-file-preview-width-v1'), '310');
assert.equal(saved.get('lan-conversation-width-v1'), '548');
previewVisible = false;
observations.at(-1)();
assert.equal(attributes.has('data-lan-preview-linked'), false);

const regionsDefinition = client.match(
  /^    function watchConversationDockRegions\(\) \{[\s\S]*?^    \}/m)?.[0];
assert.ok(regionsDefinition);
const regions = [];
const observed = new Set();
let onMutations;
let geometryFrame;
const conversationRect = { left: 280, top: 0, right: 768, bottom: 760 };
const previewRect = { left: 1080, top: 0, right: 1500, bottom: 760 };
const box = rect => ({
  closest: () => null, getBoundingClientRect: () => rect, matches: () => true,
});
const panel = box(previewRect);
let open = false;
const fixtureRightbar = { querySelector: () => open ? panel : null };
const main = box(conversationRect);
const frameNode = { querySelector: selector => selector.startsWith('.') ? main : fixtureRightbar };
const root = { dataset: { lanConversationDocked: 'true' } };
const regionContext = {
  document: { documentElement: root, querySelector: () => frameNode },
  ResizeObserver: class {
    observe(node) { observed.add(node); }
    disconnect() { observed.clear(); }
  },
  MutationObserver: class {
    constructor(callback) { onMutations = callback; }
    observe() {}
    disconnect() {}
  },
  getComputedStyle: () => ({ visibility: 'visible' }),
  innerWidth: 1500, innerHeight: 760,
  addEventListener: () => {}, removeEventListener: () => {},
  requestAnimationFrame: callback => { geometryFrame = callback; return 1; },
  cancelAnimationFrame: () => { geometryFrame = null; },
  console: { info: message => regions.push(JSON.parse(message.slice('LAN_OVERLAY_UI:'.length))) },
};
const stopWatching = vm.runInNewContext(`(${regionsDefinition})()`, regionContext);
const updateRegions = () => {
  onMutations([{ type: 'attributes', target: panel }]);
  geometryFrame();
};
geometryFrame();
assert.equal(observed.size, 3);
assert.deepEqual(regions.at(-1), { action: 'dock-regions', viewport_width: 1500,
  viewport_height: 760, conversation: [280, 0, 768, 760], preview: null });
open = true;
updateRegions();
assert.deepEqual(regions.at(-1).conversation, [280, 0, 768, 760]);
assert.deepEqual(regions.at(-1).preview, [1080, 0, 1500, 760]);
Object.assign(conversationRect, { left: 592, right: 1080 });
updateRegions();
assert.deepEqual(regions.at(-1).conversation, [592, 0, 1080, 760]);
updateRegions();
assert.equal(regions.length, 3, 'identical geometry is not reported twice');
open = false;
updateRegions();
assert.equal(regions.at(-1).preview, null);
stopWatching();
assert.equal(observed.size, 0);
assert.deepEqual(regions.at(-1), { action: 'dock-regions' });

assert.match(native, /SetPageBackground\(bool transparent\)/);
assert.match(native, /DockedSidebarBounds\(\)/);
assert.match(native, /DockedConversationBounds\(\)/);
assert.match(native, /DockedFilePreviewBounds\(\)\.Intersects\(rect\)/);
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

console.log('PASS: both layouts, live resizing, committed width, cancellation and preview region updates.');
