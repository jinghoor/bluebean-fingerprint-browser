"""Read-only page/target readiness probes; never stop loading or send input."""
from __future__ import annotations

import json
import math
import time

from page_dom import CONTEXT_JS, GEOMETRY_JS, NAME_JS


def readiness(ready: str) -> dict:
    return {"dom_ready": ready in ("interactive", "complete"),
            "load_complete": ready == "complete",
            "background_loading": ready != "complete"}


# A target's own geometry is sampled; animations elsewhere never extend a wait.
# This runs on demand without installing observers, attributes or page globals.
PROBE_JS = r"""
(condition => {
""" + CONTEXT_JS + NAME_JS + GEOMETRY_JS + r"""
  const result = {url: location.href, document_token: String(performance.timeOrigin),
    ready: document.readyState, dom_ready: document.readyState !== 'loading',
    load_complete: document.readyState === 'complete', matched: false};
  if (condition.document_token && condition.document_token !== result.document_token)
    return {...result, stale_document: true, reason: 'document_changed'};
  if (condition.url && result.url !== condition.url) return {...result, reason: 'url_not_matched'};
  if (condition.url_contains && !result.url.includes(condition.url_contains))
    return {...result, reason: 'url_not_matched'};
  const state = condition.state;
  // DOM/URL/load waits do not need layout, hit-testing or the whole page's text.
  if (!condition.selector && !condition.text && !condition.text_absent && !condition.identity && !condition.editable) {
    const matched = state === 'complete' ? result.load_complete : result.dom_ready;
    return {...result, matched, reason: matched ? 'condition_met' : 'document_loading'};
  }
  let context, el = null;
  try {
    context = resolveContext(condition);
    if (!context.root) return {...result, ...context};
    if (condition.identity && condition.selector) {
      const matches = context.root.querySelectorAll(condition.selector);
      if (matches.length > 1) return {...result, stale_target:true, reason:'ambiguous_target'};
      el = matches[0];
    } else {
      el = context.root.querySelector(condition.selector || 'body');
    }
  } catch { return {...result, invalid_selector: true, reason:'invalid_selector'}; }
  if (!matchesIdentity(el, condition.identity)) {
    if (condition.identity && !el && state === 'hidden')
      return {...result, matched:true, reason:'target_removed'};
    return {...result, stale_target:true, missing:!el, reason:'target_changed'};
  }
  let visible = false, enabled = false, hit = false, box = null, point = null;
  if (el) {
    const ctx = layoutContext(context.parents);
    const r = targetBox(el, ctx);
    const cs = el.ownerDocument.defaultView.getComputedStyle(el);
    visible = el.isConnected && r.inView && cs.visibility === 'visible' &&
      cs.display !== 'none' && Number(cs.opacity) > 0 &&
      (!el.checkVisibility || el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}));
    enabled = !ctx.disabled && !disabledControl(el);
    if (condition.editable) enabled = enabled && !el.readOnly && el.getAttribute('aria-readonly') !== 'true' &&
      (el.matches('textarea') || el.isContentEditable || el.tagName === 'INPUT' &&
        ['text','search','url','tel','email','password','number'].includes(el.type));
    if (visible && cs.pointerEvents !== 'none') point = pickPoint(el, context.root, ctx, r, true);
    hit = !!point;
    box = [r.x,r.y,r.width,r.height].map(v => Math.round(v*2)/2);
  }
  if (hit && condition.check_motion) {
    for (const start of [el, ...context.parents.map(p => p.host)]) {
      for (let node = start; node; node = node.parentElement) {
        if (node.getAnimations().some(a => (a.pending || a.playState === 'running') &&
            a.effect?.getKeyframes().some(k => Object.keys(k).some(name =>
              /^(transform|translate|rotate|scale|left|top|right|bottom|width|height|inset|margin|padding|fontSize|offsetPath)/.test(name))))) {
          result.moving = true;
          break;
        }
      }
    }
  }
  const content = el && (condition.text || condition.text_absent) &&
    (!el.checkVisibility || el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}))
      ? el.innerText || '' : null;
  const textMatched = (!condition.text || content !== null && content.includes(condition.text)) &&
    (!condition.text_absent || content !== null && !content.includes(condition.text_absent));
  const valueMatched = condition.value === undefined || !!el && String(el.value ?? '') === String(condition.value);
  const checked = checkState(el);
  const checkedMatched = condition.checked === undefined || checked === condition.checked;
  const selectedMatched = condition.selected === undefined || !!el && el.tagName === 'SELECT' &&
    condition.selected.length === el.selectedOptions.length &&
    JSON.stringify(condition.selected.map(String).sort()) ===
    JSON.stringify(Array.from(el.selectedOptions, option => option.value).sort());
  const expandedMatched = condition.expanded === undefined || !!el &&
    el.getAttribute('aria-expanded') === String(condition.expanded);
  const matched = textMatched && valueMatched && checkedMatched && selectedMatched && expandedMatched && (state === 'hidden' || !condition.selector || !!el) && (state === 'hidden' ? !visible :
    state === 'actionable' ? visible && enabled && hit :
    state === 'visible' ? visible : state === 'complete' ? result.load_complete : result.dom_ready);
  return {...result, matched, visible, enabled, hit, box, point, checked,
    reason: matched ? 'condition_met' : !textMatched ? 'text_not_matched' : !valueMatched ? 'value_not_matched' : !checkedMatched ? 'checked_not_matched' : !selectedMatched ? 'selection_not_matched' : !expandedMatched ? 'expanded_not_matched' :
      !el ? 'target_missing' : !visible ? 'target_not_visible' : !enabled ? 'target_disabled' :
      !hit ? 'target_covered' : 'document_loading'};
})
"""


def wait_for(cdp, condition: dict, *, scroll_target=None, previous=None) -> dict:
    allowed = {'selector', 'text', 'text_absent', 'url', 'url_contains', 'state', 'timeout_ms', 'stable_ms',
               'document_token', 'identity', 'editable', 'frame_path', 'shadow_path', 'context_path',
               'value', 'checked', 'selected', 'expanded'}
    if not isinstance(condition, dict) or set(condition) - allowed:
        raise ValueError('unsupported page wait condition')
    condition = dict(condition)
    state = condition.setdefault('state', 'actionable' if condition.get('selector') else 'dom')
    if state not in ('dom', 'actionable', 'visible', 'hidden', 'complete'):
        raise ValueError('state must be dom, actionable, visible, hidden or complete')
    if state in ('actionable', 'visible', 'hidden') and not condition.get('selector'):
        raise ValueError('this wait state requires a selector')
    if not condition.get('selector') and any(k in condition for k in ('value', 'checked', 'expanded', 'selected')):
        raise ValueError('a field condition requires a selector or observed id')
    for key, limit in (('selector',2048), ('text',2000), ('text_absent',2000),
                       ('url',4096), ('url_contains',4096), ('document_token',100)):
        if key in condition and (not isinstance(condition[key], str) or not condition[key] or len(condition[key]) > limit):
            raise ValueError(f'invalid {key} in page wait')
    for key in ('frame_path', 'shadow_path'):
        if key in condition and (not isinstance(condition[key], list) or
                                 any(not isinstance(item, str) or not item or len(item) > 2048
                                     for item in condition[key])):
            raise ValueError(f'{key} must be an array of CSS selectors')
    if 'context_path' in condition:
        path = condition['context_path']
        if not isinstance(path, list) or len(path) > 64 or any(
                not isinstance(part, list) or len(part) not in (2, 3) or
                part[0] not in ('frame', 'shadow') or
                any(not isinstance(s, str) or not s or len(s) > 2048 for s in part[1:])
                for part in path):
            raise ValueError('invalid context_path in page wait')
    if 'checked' in condition and not isinstance(condition['checked'], bool):
        raise ValueError('checked must be boolean')
    if 'expanded' in condition and not isinstance(condition['expanded'], bool):
        raise ValueError('expanded must be boolean')
    if 'selected' in condition and (not isinstance(condition['selected'], list) or
                                    any(not isinstance(item, (str, int, float)) or isinstance(item, bool)
                                        for item in condition['selected'])):
        raise ValueError('selected must be an array of scalar option values')
    default_stability = 'stable_ms' not in condition
    for key, default, maximum in (('timeout_ms',10000,30000), ('stable_ms',100 if state == 'actionable' else 0,1000)):
        value = condition.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int,float)) or not math.isfinite(value) or not 0 <= value <= maximum:
            raise ValueError(f'{key} must be between 0 and {maximum}')
        condition[key] = value
    start = time.monotonic()
    deadline = start + condition['timeout_ms']/1000
    observed = default_stability and scroll_target is not None and bool(condition.get('identity'))
    if observed:
        condition['check_motion'] = True
    script = '(' + PROBE_JS + ')(' + json.dumps(condition,separators=(',',':')) + ')'
    stable_since, signature, last = None, None, {}
    # Two matching geometry samples. Only an internal, recent full observation
    # may supply the first. Explicit stability and final input checks are unchanged.
    if observed and previous and 0 <= start - previous[0] <= .65:
        stable_since, signature = previous
    settling = .018 if observed and condition['stable_ms'] == 100 else condition['stable_ms'] / 1000
    while True:
        try:
            last = cdp.evaluate(script,
                                timeout=max(.01,min(1,deadline-time.monotonic())))
            if not isinstance(last,dict):
                raise RuntimeError('page readiness probe returned no state')
            if last.get('invalid_selector'):
                raise ValueError('invalid CSS selector in page wait')
            # A framework can briefly unmount a field. Only a stable id may
            # reappear, and every probe must still pass the full identity check.
            if (observed and last.get('missing') and not last.get('stale_document') and
                    condition.get('selector', '').startswith('#') and
                    ' > ' not in condition['selector'] and time.monotonic() - start < .18 and
                    time.monotonic() < deadline):
                last['stale_target'] = False
            if last.get('stale_document') or last.get('stale_target'):
                return {'ok':False,'action_sent':False,'error_code':'STALE_OBSERVATION',
                        'error':'Page or target changed; observe again before acting.',
                        'next_action':'observe','state':last}
            if observed and last.get('moving'):
                last.update(matched=False, reason='target_moving')
            if last.get('matched'):
                current = (last.get('document_token'), last.get('url'), last.get('box'),
                           last.get('point'), last.get('checked'))
                if signature != current:
                    if observed and signature is not None:
                        settling = condition['stable_ms'] / 1000
                    signature, stable_since = current, time.monotonic()
                if time.monotonic()-stable_since >= settling:
                    return {'ok':True,'condition_met':True,'action_sent':False,
                            'waited_ms':round((time.monotonic()-start)*1000,2),
                            'state':last, 'readiness':readiness(last.get('ready','loading'))}
            else:
                signature, stable_since = None, None
                settling = condition['stable_ms'] / 1000
                if scroll_target and last.get('reason') in ('target_not_visible', 'target_covered'):
                    scroll_target()
                    scroll_target = None
        except RuntimeError as exc:
            # Navigation can destroy a JS context. Retry observation only, never an action.
            if not any(word in str(exc).lower() for word in ('context', 'navigat')):
                raise
            signature, stable_since, last = None, None, {'reason':'navigation_in_progress'}
            settling = condition['stable_ms'] / 1000
        remaining = deadline-time.monotonic()
        if remaining <= 0:
            return {'ok':False,'action_sent':False,'error_code':'PAGE_CONDITION_TIMEOUT',
                    'error':'Requested page condition was not met; no click, typing or navigation was sent.',
                    'waited_ms':round((time.monotonic()-start)*1000,2),'state':last,
                    'next_action':'observe'}
        interval = .05
        if (stable_since is None and state == 'dom' and not observed
                and ('text' in condition or 'checked' in condition or 'value' in condition
                     or 'text_absent' in condition)):
            # Fast first feedback for a local form commit. Back off on slower
            # sites instead of spending the entire timeout polling every frame.
            elapsed = time.monotonic() - start
            interval = .016 if elapsed < .12 else .04 if elapsed < .45 else .08
        if stable_since is not None:
            interval = min(interval, max(.001, settling - (time.monotonic() - stable_since)))
        time.sleep(min(interval, remaining))
