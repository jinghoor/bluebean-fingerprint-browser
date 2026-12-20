"""Shared in-page primitives. Executed inside an IIFE, never installed on the page."""

import json

# Keep the order of boundaries: a frame can live inside a shadow root or vice versa.
# Legacy observations only recorded frames followed by shadows.
CONTEXT_JS = r"""
function contextSteps(item) {
  return item.context_path || [
    ...(item.frame_path || []).map(s => ['frame',s]),
    ...(item.shadow_path || []).map(s => ['shadow',s])
  ];
}
function resolveContext(item) {
  let root = document;
  const parents = [];
  for (const [kind, selector, token] of contextSteps(item)) {
    const hosts = root.querySelectorAll(selector);
    if (hosts.length > 1) return {reason:'ambiguous_context', stale_target:true};
    const host = hosts[0];
    if (!host) return {reason:'context_missing'};
    parents.push({root, host, kind});
    root = kind === 'frame' ? host.contentDocument : host.shadowRoot;
    if (!root) return {reason:kind === 'frame' ? 'frame_unavailable' : 'shadow_root_unavailable'};
    if (kind === 'frame' && (!root.defaultView || (token && String(root.defaultView.performance.timeOrigin) !== token)))
      return {reason:'frame_document_changed', stale_document:true};
  }
  return {root, parents};
}
"""

SENSITIVE_JS = r"""
function sensitiveControl(el) {
  return el.matches('input[type=password],input[type=file]') ||
    /(?:^|\s)(?:one-time-code|current-password|new-password|cc-number|cc-csc)(?:\s|$)/i
      .test(el.getAttribute('autocomplete') || '');
}
// A grouped card may include an editable OTP element whose text is visible
// in its parent's innerText. Never include it via a wider selector.
function sensitiveText(el) {
  if (sensitiveControl(el)) return true;
  const parent = el.parentElement?.closest('[autocomplete]');
  if (parent && sensitiveControl(parent)) return true;
  if (el.childElementCount) {
    for (const item of el.querySelectorAll('[autocomplete]:not(input)'))
      if (sensitiveControl(item)) return true;
  }
  return false;
}
"""

NAME_JS = SENSITIVE_JS + r"""
function clean(value) { return String(value || '').trim().replace(/\s+/g,' '); }
function labelControl(el) {
  const field = el.localName === 'label' ? el.control : null;
  return field && field.matches('input[type=radio],input[type=checkbox]') ? field : null;
}
function controlIdentity(el) {
  const field = labelControl(el);
  return field && JSON.stringify([field.id,field.name,field.type,field.value]);
}
function disabledControl(el) {
  const field = labelControl(el) || el;
  return field.matches(':disabled') || !!field.closest('[inert],[aria-disabled=true]') ||
    (field !== el && !!el.closest('[inert],[aria-disabled=true]'));
}
function accessibleName(el) {
  const refs = el.getAttribute('aria-labelledby');
  if (refs) {
    const root = el.getRootNode();
    const text = clean(refs.trim().split(/\s+/).slice(0,16).map(id => {
      const node = root.getElementById(id);
      return node && node !== el ? node.textContent : '';
    }).join(' '));
    if (text) return text;
  }
  const aria = clean(el.getAttribute('aria-label'));
  if (aria) return aria;
  if (el.labels?.length) {
    const labels = clean(Array.from(el.labels, label => {
      // Exclude option lists and editable text from a wrapping label.
      if (!label.contains(el)) return label.innerText || label.textContent;
      const parts = [];
      const collect = node => {
        if (node.nodeType === 3) parts.push(node.nodeValue);
        else if (node !== el && node.nodeType === 1 &&
                 !node.matches('input,select,textarea,script,style,[hidden],[aria-hidden=true]'))
          node.childNodes.forEach(collect);
      };
      collect(label);
      return parts.join(' ');
    }).join(' '));
    if (labels) return labels;
  }
  if (el.matches('input[type=button],input[type=submit],input[type=reset]') && el.value)
    return clean(el.value);
  const hint = el.getAttribute('placeholder') || el.getAttribute('alt');
  if (hint) return clean(hint);
  if (!el.matches('input,select,textarea') && !el.isContentEditable) {
    const text = clean(el.innerText || el.textContent);
    if (text) return text;
    const icon = el.querySelector('img[alt],svg[aria-label],svg title');
    if (icon) return clean(icon.getAttribute('alt') || icon.getAttribute('aria-label') || icon.textContent);
  }
  return clean(el.getAttribute('title') || el.getAttribute('name') || el.id);
}
function actionIdentity(el) {
  // Display strings in tool output are abbreviated. Compare the complete
  // destination (including <base> changes) and the actual submit operation.
  const href = el.getAttribute('href');
  const submit = !!el.form && el.matches('button,input') && ['submit','image'].includes(el.type);
  const id = el.getAttribute('data-id'), key = el.getAttribute('data-key');
  const test = el.getAttribute('data-testid'), action = el.getAttribute('data-action');
  if (href === null && !submit && id === null && key === null && test === null && action === null) return '';
  const form = submit && el.form;
  return JSON.stringify([id,key,test,action,href,href !== null && (typeof el.href === 'string' ? el.href : el.baseURI),
    href !== null && el.getAttribute('target'), href !== null && el.getAttribute('download'),form && form.getAttribute('id'),
    submit && (el.formNoValidate || form.hasAttribute('novalidate')),
    ...['action','method','target','enctype'].map(attr=>submit &&
      (el.getAttribute('form'+attr) ?? (form && form.getAttribute(attr)))),
    submit && el.baseURI,submit && el.value]);
}
function matchesIdentity(el, identity) {
  if (!identity) return true;
  if (!el || el.localName !== identity.tag || identity.oversize) return false;
  if (identity.page_url && location.href !== identity.page_url) return false;
  if (identity.frame_url && el.ownerDocument.URL !== identity.frame_url) return false;
  if ('original_value' in identity && el.value !== identity.original_value) return false;
  const label = accessibleName(labelControl(el) || el);
  if ('destination' in identity) {
    if (label !== (identity.full_name ?? identity.name) ||
        actionIdentity(el) !== identity.destination) return false;
  } else if (label.slice(0,60) !== identity.name ||
             (el.getAttribute('href') || '').slice(0,80) !== identity.href) return false;
  if ('input_type' in identity && el.getAttribute('type') !== identity.input_type) return false;
  if ('field_name' in identity && el.getAttribute('name') !== identity.field_name) return false;
  if ('aria_role' in identity && el.getAttribute('role') !== identity.aria_role) return false;
  if ('choice_value' in identity && el.value !== identity.choice_value) return false;
  if ('label_control' in identity && controlIdentity(el) !== identity.label_control) return false;
  if (identity.pointer && el.ownerDocument.defaultView.getComputedStyle(el).cursor !== 'pointer') return false;
  if ('row_key' in identity && rowInfo(el).key !== identity.row_key) return false;
  return true;
}
function rowInfo(el) {
  // Repeated action names in tables/lists need both a human-readable hint and
  // a guard against virtualizers recycling the same DOM slot for a new record.
  const row = el.closest('tr,[role=row],[data-row-key],[data-row-id],li,[role=listitem],'+
    'article[data-id],[role=article][data-id],[data-record-id],[data-item-id]') ||
    el.parentElement?.closest('[data-id],[data-key],article');
  if (!row) return {key:null, hint:''};
  // A leading checkbox or actions column is not the record label.
  let cell = row.querySelector('[role=rowheader],th[scope=row]');
  if (!cell) {
    for (const candidate of row.querySelectorAll('th,td,[role=gridcell],[role=cell],h2,h3,h4')) {
      if (!candidate.contains(el) && candidate.getClientRects().length && clean(candidate.innerText)) {
        cell = candidate;
        break;
      }
    }
  }
  const hint = clean(row.getAttribute('aria-label') || cell?.innerText ||
    Array.from(row.childNodes).find(n => n.nodeType === 3 && clean(n.nodeValue))?.nodeValue ||
    Array.from(row.querySelectorAll('span,strong,b,p,h1,h5,h6,[data-title],[role=heading]')).find(n =>
      !n.contains(el) && !el.contains(n) &&
      !n.closest('button,[role=button],[role=link],[aria-hidden=true],[hidden],[contenteditable=true]') &&
      n.getClientRects().length && clean(n.innerText))?.innerText);
  const key = row.getAttribute('data-row-key') || row.getAttribute('data-row-id') ||
    row.getAttribute('data-record-id') || row.getAttribute('data-item-id') ||
    row.getAttribute('data-id') || row.getAttribute('data-key') ||
    row.getAttribute('aria-rowindex') || row.id || '';
  return {key:JSON.stringify([key,hint]),hint:(hint || key).slice(0,80)};
}
function checkState(el) {
  if (!el) return null;
  el = labelControl(el) || el;
  if (el.matches('input[type=checkbox],input[type=radio]'))
    return el.indeterminate ? 'mixed' : el.checked;
  const value = el.getAttribute('aria-checked') ??
    (el.matches('button,[role=button]') ? el.getAttribute('aria-pressed') : null);
  return value === 'true' ? true : value === 'false' ? false : value === 'mixed' ? value : null;
}
"""

# Geometry starts in the top-level viewport. Each nested frame supplies a local
# transform; all hit tests must pass, including the parent at every boundary.
GEOMETRY_JS = r"""
function layoutContext(parents) {
  let x = 0, y = 0, sx = 1, sy = 1;
  let left = 0, top = 0, right = innerWidth, bottom = innerHeight;
  const layers = [];
  let disabled = false, visible = true;
  for (const {root,host,kind} of parents) {
    layers.push({root,host,x,y,sx,sy});
    if (host.closest('[inert],[aria-disabled=true]')) disabled = true;
    if (host.checkVisibility && host.ownerDocument.defaultView.getComputedStyle(host).display !== 'contents' &&
        !host.checkVisibility({checkOpacity:true, checkVisibilityCSS:true})) visible = false;
    if (kind !== 'frame') continue;
    const r = host.getBoundingClientRect();
    x += r.left * sx;
    y += r.top * sy;
    sx *= r.width / (host.offsetWidth || 1);
    sy *= r.height / (host.offsetHeight || 1);
    x += host.clientLeft * sx;
    y += host.clientTop * sy;
    left = Math.max(left, x); top = Math.max(top, y);
    right = Math.min(right, x + host.clientWidth * sx);
    bottom = Math.min(bottom, y + host.clientHeight * sy);
  }
  return {x,y,sx,sy,left,top,right,bottom,layers,disabled,visible};
}
function targetBox(el, ctx) {
  const rect = el.getBoundingClientRect();
  const x = ctx.x + rect.left * ctx.sx, y = ctx.y + rect.top * ctx.sy;
  const width = rect.width * ctx.sx, height = rect.height * ctx.sy;
  const left = Math.max(x, ctx.left), top = Math.max(y, ctx.top);
  const right = Math.min(x + width, ctx.right), bottom = Math.min(y + height, ctx.bottom);
  return {x,y,width,height,left,top,right,bottom, inView:right > left && bottom > top && ctx.visible};
}
function pickPoint(el, root, ctx, rect, alternatives) {
  const {left,top,right,bottom} = rect;
  const cx = (left + right) / 2, cy = (top + bottom) / 2;
  function accepts(container, target, x, y) {
    const hit = container.elementFromPoint(x,y);
    if (hit === target) return true;
    if (!hit || !target.contains(hit)) return false;
    // A clickable card can contain a different button or link. Try another
    // point on the card. A label's own checkbox/radio is the same action.
    if (target.localName === 'label' && hit === target.control) return true;
    for (let n = hit; n && n !== target; n = n.parentElement) {
      if (n.matches('a[href],button,input,select,textarea,summary,[role=button],[role=link],'+
          '[role=checkbox],[role=radio],[role=switch],[role=menuitem],[role=option],'+
          '[contenteditable=true],[contenteditable=""],[onclick],label[for]')) return false;
    }
    return true;
  }
  function hits(x, y) {
    return ctx.layers.every(layer => accepts(layer.root, layer.host,
      (x-layer.x)/layer.sx, (y-layer.y)/layer.sy)) &&
      accepts(root, el, (x-ctx.x)/ctx.sx, (y-ctx.y)/ctx.sy);
  }
  if (!rect.inView) return null;
  if (hits(cx,cy)) return [cx,cy];
  if (!alternatives) return null;
  // A sticky banner, tooltip or a multi-line link can cover the centre only.
  for (const [u,v] of [[.2,.5],[.8,.5],[.5,.2],[.5,.8],[.15,.15],[.85,.15],[.15,.85],[.85,.85]]) {
    const x = left + u * (right-left), y = top + v * (bottom-top);
    if (hits(x,y)) return [x,y];
  }
  return null;
}
"""


def element_expression(selector: str, item: dict, body: str) -> str:
    scope = {key: item[key] for key in ('context_path', 'frame_path', 'shadow_path') if item.get(key)}
    lookup = ("const bbLocatorMatches=root.querySelectorAll(" + json.dumps(selector) + ");"
              "if(bbLocatorMatches.length!==1) return null; const el=bbLocatorMatches[0];"
              if item.get('selector') else "const el=root.querySelector(" + json.dumps(selector) + ");")
    return ("(() => {" + CONTEXT_JS +
            "const {root, parents} = resolveContext(" + json.dumps(scope) + ");"
            "if(!root) return null; " + lookup +
            "if(!el) return null; " + body + " })()")
