"""Compact browser_task payloads for DSH. Full observations stay in the backend."""

from __future__ import annotations

COMPACT_LIMIT = 48
OPTION_PREVIEW = 12


def compact_defaults(payload: dict) -> dict:
    """Supply smaller windows only for model calls. Never rewrite a malformed step."""
    def steps(items):
        if not isinstance(items, list):
            return items
        out = []
        for step in items:
            if isinstance(step, dict) and len(step) == 1:
                name, args = next(iter(step.items()))
                if name in ('observe', 'scroll') and (args is None or isinstance(args, dict)):
                    window = {'limit': COMPACT_LIMIT}
                    if name == 'scroll':
                        window['viewport_only'] = True
                    step = {name: {**window, **(args or {})}}
            out.append(step)
        return out

    def defaults(task):
        if isinstance(task, dict) and 'steps' in task:
            return {**task, 'steps': steps(task['steps'])}
        return task

    task = defaults(payload)
    if isinstance(task.get('pages'), list):
        task = {**task, 'pages': [defaults(page) for page in task['pages']]}
    return task


def _accessibility(nodes):
    """Keep names and semantic states without CDP backend ids or source traces."""
    result = []
    for node in nodes:
        if node.get('ignored'):
            continue
        role = (node.get('role') or {}).get('value')
        name = (node.get('name') or {}).get('value')
        if not name and role in ('none', 'generic', 'InlineTextBox', 'StaticText'):
            continue
        row = {'role': role, 'name': str(name or '')[:240]}
        for prop in node.get('properties', ()):
            if prop.get('name') in ('checked', 'expanded', 'pressed', 'selected', 'focused', 'disabled',
                                    'required', 'readonly', 'level'):
                row[prop['name']] = (prop.get('value') or {}).get('value')
        result.append(row)
    return result


def _element(item, visual):
    row = {k: item[k] for k in ('id', 'tag', 'name')}
    role = item.get('role')
    if role and role != item['tag']:
        row['role'] = role
    for field in ('input_type', 'control_kind', 'placeholder', 'href', 'aria_haspopup',
                  'aria_expanded', 'aria_selected', 'aria_current', 'aria_level', 'aria_pressed',
                  'menu_role', 'disabled', 'readonly', 'required', 'editable', 'contenteditable',
                  'file_accept', 'multiple', 'occluded', 'selected_values', 'context_path', 'row'):
        if item.get(field):
            row[field] = item[field]
    for field in ('checked', 'max_length'):
        if field in item:
            row[field] = item[field]
    for field in ('in_viewport', 'clickable'):
        if item.get(field) is False:
            row[field] = False
    # Only short reusable selectors help the model. Long nth-child paths are
    # resolved internally from the opaque id, including frame/shadow ancestry.
    selector = item.get('selector', '')
    if selector.startswith('#') and len(selector) <= 48 and ' > ' not in selector:
        row['selector'] = selector
    value = item.get('value')
    if value and item['tag'] != 'select' and item.get('input_type') not in ('password', 'file'):
        row['value'] = value[:160]
        if len(value) > 160:
            row['value_length'] = len(value)
    if visual:
        row['bbox'] = item.get('bbox')
    if 'options' in item:
        options = item['options']
        row['options'] = [{k: v for k, v in opt.items() if k in ('value', 'label') or v}
                          for opt in options[:OPTION_PREVIEW]]
        count = item.get('option_count', len(options))
        if count > OPTION_PREVIEW:
            row['option_count'] = count
            row['next_option_offset'] = OPTION_PREVIEW
    return row


def _observation(result):
    visual = 'visual' in result
    drop = {'epoch', 'document_token', 'elements', 'ms'}
    if not visual:
        drop.update(('viewport', 'dpr'))
    summary = {k: v for k, v in result.items() if k not in drop}
    summary['elements'] = [_element(item, visual) for item in result['elements']]
    if isinstance(summary.get('accessibility'), list):
        summary['accessibility'] = _accessibility(summary['accessibility'])
    return summary


def _step(result):
    if 'elements' in result:
        return _observation(result)
    out = dict(result)
    if 'typed' in out:
        out['typed_length'] = len(out.pop('typed'))
    if out.get('step') == 'accessibility' and isinstance(out.get('nodes'), list):
        out['nodes'] = _accessibility(out['nodes'])
    if isinstance(out.get('observation'), dict) and 'elements' in out['observation']:
        out['observation'] = _observation(out['observation'])
    if out.get('ok') is False or out.get('error') or out.get('outcome_unknown'):
        return out  # Preserve failure evidence and retry/stop instructions.
    out.pop('ms', None)
    if out.get('step') == 'wait_for' and out.get('condition_met'):
        out['state'] = {k: v for k, v in out.get('state', {}).items()
                        if k in ('url', 'ready', 'checked') and v is not None}
    if isinstance(out.get('changed'), dict):
        delta = out['changed']
        out['changed'] = {k: v for k, v in delta.items() if v and k not in ('url', 'readiness')}
        if delta.get('first') or delta.get('url_changed'):
            out['changed']['url'] = delta.get('url')
            out['changed']['readiness'] = delta.get('readiness')
        if not out['changed']:
            del out['changed']
    return out


def compact_result(response: dict) -> dict:
    out = dict(response)
    for group in ('per_env', 'per_page'):
        if group in response:
            out[group] = {key: {**entry, 'results': [_step(r) for r in entry.get('results', [])]}
                          for key, entry in response[group].items()}
    return out
