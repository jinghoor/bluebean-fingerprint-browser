"""Reproducible local control benchmark with adversarial DOM fixtures.

Use --source to select an installed bridge or checkout. --classic measures the
pre-upgrade interface on the same content and keeps expected failures visible.
All operations run in a disposable profile without model or Internet access.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time

from bench_browser_tasks import ROOT, TEXT, render, sandbox


def cases(t):
    checks = {}

    def page(html, script=""):
        t.js("reset('empty'); root.onclick=null; root.innerHTML=" + json.dumps(html) + ";" + script + ";void 0")

    def blocked(key, html, change, index=0):
        page(html, "root.onclick=e=>{ e.preventDefault(); eventsSeen.push(e.target.id) }")
        items = t.observe()
        target = items[index]["id"]
        t.js(change + ";void 0")
        reply = t.run({"act": {"id": target}})
        checks[key] = not reply["ok"] and not t.js("eventsSeen") and bool(reply.get("results")) and (
            reply["results"][-1].get("error_code") == "STALE_OBSERVATION")

    blocked("long_href_changed", '<a id="btn" href="#' + "x" * 90 + 'A">详情</a>',
            "byId('btn').setAttribute('href',byId('btn').getAttribute('href')+'B')")
    blocked("long_label_changed", '<button id="btn">' + "译" * 75 + 'A</button>',
            "byId('btn').textContent += 'B'")
    blocked("duplicate_id_after_observe", '<button id="btn">确认</button>',
            "root.prepend(byId('btn').cloneNode(true))")
    blocked("row_tail_changed", '<table><tr><th>' + "x" * 175 + 'A</th><td><button>删除</button></td></tr></table>',
            "root.querySelector('th').textContent += 'B'")
    blocked("recycled_list_item", '<ul><li><span>甲公司</span><button>处理</button></li></ul>',
            "root.querySelector('span').textContent='乙公司'")
    blocked("recycled_record_key", '<article data-id="item-1"><button>处理</button></article>',
            "root.firstChild.dataset.id='item-2'")
    blocked("changed_form_action", '<form action="#save"><button>发送</button></form>',
            "root.firstChild.action='#publish'")
    blocked("link_base_changed", '<base href="https://one.invalid/"><a href="details">详情</a>',
            "root.querySelector('base').href='https://two.invalid/'")

    page('<div role="button" id="open" aria-label="打开" style="position:relative;width:300px;height:80px">'
         '<button style="position:absolute;left:110px;top:25px;width:80px;height:30px" id="delete">移除</button>'
         '</div>', "root.onclick=e=>eventsSeen.push([e.target.id,e.isTrusted])")
    r = t.run({"act": {"target": "打开"}})
    checks["nested_button_safe_hit"] = r["ok"] and t.js("eventsSeen") == [["open", True]]

    page('<ul><li><span>甲</span><button>处理</button></li><li><span>乙</span><button>处理</button></li></ul>',
         "root.onclick=e=>eventsSeen.push([e.target.previousSibling.textContent,e.isTrusted])")
    r = t.run({"act": {"target": {"name": "处理", "row": "乙", "timeout_ms": 0}}})
    checks["list_by_row"] = r["ok"] and t.js("eventsSeen") == [["乙", True]]

    page('<button aria-label="A">A</button><button aria-label="A">A</button>',
         "root.onclick=e=>eventsSeen.push(e.target.innerText)")
    r = t.run({"act": {"target": "A"}})
    checks["reject_ambiguous"] = not r["ok"] and not t.js("eventsSeen") and (
        r["results"][-1].get("error_code") == "TARGET_AMBIGUOUS")

    page('<select multiple id="items"><option selected>A</option><option selected>B</option></select>')
    r = t.run({"wait_for": {"selector": "#items", "selected": ["A"], "state": "dom", "timeout_ms": 50}})
    checks["no_extra_choices"] = not r["ok"] and r["results"][-1].get("error_code") == "PAGE_CONDITION_TIMEOUT"

    for name, change in (
        ("edit_reverted_on_blur", "byId('field').onblur=()=>byId('field').value=''"),
        # A stationary pointer can already overlap the new form on reset.
        # Trigger this particular mutation only after completing the edit.
        ("edit_changed_on_hover", "byId('submit').onmouseenter=()=>{if(byId('field').value===" +
         json.dumps(TEXT) + ")byId('field').value='other'}"),
        ("check_changed_on_hover", "byId('submit').onmouseenter=()=>byId('flag').checked=false"),
    ):
        t.reset("form")
        t.js(change + ";void 0")
        ids = {x["name"]: x["id"] for x in t.observe()}
        r = t.run({"type": {"id": ids["描述"], "text": TEXT, "replace": True}},
                  {"check": {"id": ids["启用"], "checked": True}},
                  {"act": {"id": ids["保存"]}})
        checks[name] = not r["ok"] and not t.js("eventsSeen") and bool(r.get("results")) and (
            r["results"][-1].get("error_code") == "FORM_STATE_CHANGED")

    t.reset("form")
    r = t.run({"type": {"target": "描述", "text": "old", "replace": True}},
              {"type": {"target": "描述", "text": TEXT, "replace": True}},
              {"check": {"target": "启用", "checked": True}},
              {"act": {"target": "保存"}})
    checks["intentional_rewrite"] = r["ok"] and t.js("eventsSeen") == [[TEXT, True, True]]
    return checks


def extra_cases(t):
    t.js("""reset('empty'); root.onclick=null;
        root.innerHTML='<article class="card"><b> A </b><span class="cost">3</span>' +
         '<span class="amb">x</span><span class="amb">y</span>'+
         '<input type="password" value="TEST-HIDDEN"><i hidden>hidden</i></article>' +
         '<article class="card" hidden><b>skip</b></article>' +
         '<article class="card"><b>Ｂ</b><span class="cost">8</span></article>' +
         '<article class="card"><b>'+('a'.repeat(399))+'🐝</b></article>' +
         '<input id="private" autocomplete="one-time-code" value="TEST-PRIVATE">' +
         '<p id="text">ok🐝again</p><button id="apply">提交</button>';
         byId('apply').onclick=e=>{eventsSeen.push(e.isTrusted);byId('text').textContent='changed'};
         void 0""")
    checks = {}
    fields = {"名称": "b", "价格": ".cost", "重复": ".amb", "隐私": "input", "隐藏": "i"}
    def cards(**args):
        return t.run({"read": {"selector": "article", "fields": fields, **args}})["results"][0]
    r = cards(limit=1)
    checks["fields_header_order"] = r["headers"] == list(fields)
    checks["fields_ambiguity_and_redaction"] = (r["rows"] == [["A", "3", None, None, None]]
        and r["issues"] == {"ambiguous":1, "redacted":1} and r["next_offset"] == 1
        and "TEST-HIDDEN" not in str(r))
    checks["fields_filter_unicode"] = cards(query="b")["rows"] == [["Ｂ","8",None,None,None]]
    r = cards(offset=1)
    checks["fields_offset_and_surrogate"] = (len(r["rows"]) == 2 and r["truncated_cells"]
        and r["rows"][1][0] == "a"*399 and "next_offset" not in r)
    checks["invalid_field_on_empty_list"] = cards(selector=".unknown",fields={"x":"["})[
        "error_code"] == "INVALID_SELECTOR"
    checks["field_invalid_record"] = cards(selector=":not(")["error_code"] == "INVALID_SELECTOR"
    checks["fields_no_matches"] = cards(selector=".unknown")["found"] is False
    reads = [{"read":{"selector":"#text","offset":1,"limit":2}}, {"read":{"selector":"#private"}},
             {"read":{"selector":"input[type=password]"}}, {"read":{"selector":"#missing"}},
             {"read":{"selector":"#text","query":"again"}}]
    flat = [t.run(step)["results"][0] for step in reads]
    batch = t.run(*reads)["results"]
    checks["identical_text_windows"] = flat == batch and "TEST-" not in str(batch)
    checks["ordered_windows"] = batch[0]["text"] == "k🐝" and batch[3]["found"] is False
    reply = t.run(*reads, {"read":{"selector":"["}}, {"read":{"selector":"b"}}, {"act":{"target":"提交"}})
    checks["bad_selector_stops_batch"] = (not reply["ok"] and len(reply["results"]) == len(reads)+1
        and reply["results"][-1]["error_code"] == "INVALID_SELECTOR" and not t.js("eventsSeen"))
    first = {"read":{"selector":"#text"}}
    reply = t.run(*([first]*130), {"act":{"target":"提交"}}, first, first)
    checks["batch_boundary_and_write"] = (reply["ok"] and len(reply["results"]) == 133
        and reply["results"][129]["text"] == "ok🐝again" and reply["results"][131]["text"] == "changed"
        and t.js("eventsSeen") == [True])
    t.js("""reset('empty');root.innerHTML='<article><b>'+('x'.repeat(399))+'</b></article>';
         root.innerHTML=root.innerHTML.repeat(50); void 0""")
    r = cards(fields={"x":"b"},limit=100)
    checks["fields_bounded_payload"] = r["next_offset"] == 20 and len(r["rows"]) == 20
    t.js("""reset('empty');root.innerHTML='<button id=slide>滑入</button>';
         byId('slide').onclick=e=>eventsSeen.push([e.isTrusted,performance.now()-startSlide]);
         window.startSlide = performance.now();
         byId('slide').animate([{transform:'translateX(0)'},{transform:'translateX(130px)'}],
             {duration:125,delay:35,fill:'forwards'});void 0""")
    result = t.run({"act":{"target":"滑入"}})
    events = t.js("eventsSeen")
    checks["await_delayed_motion"] = (result["ok"] and len(events) == 1 and events[0][0] and events[0][1] >= 150)
    t.js("""reset('form');byId('field').onblur=()=>byId('field').value='';void 0""")
    r = t.run({"type":{"target":"描述","text":TEXT}}, {"key":{"target":"保存","keys":["ENTER"]}})
    checks["protect_enter_after_blur"] = (not r["ok"] and not t.js("eventsSeen") and
        r["results"][-1]["error_code"] == "FORM_STATE_CHANGED")
    t.js("""reset('form');byId('field').onblur=()=>byId('field').value='';void 0""")
    r = t.run({"type":{"target":"描述","text":TEXT}}, {"act":{"target":"保存"}})
    checks["protect_immediate_submit_on_blur"] = (not r["ok"] and not t.js("eventsSeen") and
        r["results"][-1]["error_code"] == "FORM_STATE_CHANGED")
    t.js("""reset('empty');root.innerHTML='<input type=radio name=size value=s aria-label=小>'+
      '<input type=radio name=size value=l aria-label=大><button id=finish>确认</button>';
      byId('finish').onclick=e=>eventsSeen.push([document.querySelector(':checked').value,e.isTrusted]);
      void 0""")
    r = t.run({"check":{"target":"小","checked":True}}, {"check":{"target":"大","checked":True}},
              {"act":{"target":"确认"}})
    checks["radio_replacement"] = r["ok"] and t.js("eventsSeen") == [["l", True]]
    t.js("""reset('empty');root.innerHTML='<label for="opts">地区</label>'+
         '<select id="opts"><option>A</option><option>B</option></select>'+
         '<button id="final">保存</button>';
         byId('final').onmouseenter=()=>byId('opts').value='A';
         byId('final').onclick=e=>eventsSeen.push(e.isTrusted);void 0""")
    r = t.run({"select":{"target":"地区","value":"B"}}, {"act":{"target":"保存"}})
    checks["protect_changed_select"] = (not r["ok"] and not t.js("eventsSeen") and
        r["results"][-1]["error_code"] == "FORM_STATE_CHANGED")
    t.js("""reset('empty');root.innerHTML='<table><tbody>'+['甲','乙'].map(v=>
        '<tr><td><input type=checkbox></td><td>'+v+'</td><td><button>查看</button></td></tr>'
        ).join('')+'</tbody></table>';
        root.querySelector('table').onclick=e=>eventsSeen.push(e.target.closest('tr').cells[1].innerText);
        void 0""")
    r = t.run({"act":{"target":{"name":"查看","row":"乙","timeout_ms":0}}})
    checks["skip_selection_column"] = r["ok"] and t.js("eventsSeen") == ["乙"]
    t.js("""reset('empty'); root.innerHTML='<button data-action="open">操作</button>';
        root.firstChild.onclick=()=>eventsSeen.push('sent');void 0""")
    handle = t.observe()[0]["id"]
    t.js("root.firstChild.dataset.action='delete'; void 0")
    r = t.run({"act":{"id":handle}})
    checks["changed_action_binding"] = not r["ok"] and not t.js("eventsSeen") and (
        r["results"][-1]["error_code"] == "STALE_OBSERVATION")
    checks.update(route_and_edit_cases(t))
    checks.update(nested_read_cases(t))
    return checks


def nested_read_cases(t):
    t.reset("context")
    nested = "byId('shell').shadowRoot.querySelector('#frame').contentDocument.querySelector('#inner').shadowRoot"
    t.js(nested + """.querySelector('input').insertAdjacentHTML('afterend',
            '<article><b>内部</b><i>17</i></article><table><tr><td>子表</td></tr></table>');
        root.insertAdjacentHTML('beforeend','<article><b>外部</b><i>88</i></article>');void 0""")
    anchor = next(row["id"] for row in t.observe() if row["name"] == "备注")
    fields = {"selector": "article", "fields": {"名称":"b", "数量":"i"}}
    request = {"read": {**fields, "context_id": anchor}}
    result = t.run(request, {"read": {"selector":"article b", "context_id":anchor}},
                   {"read":{"selector":"table", "rows":True, "context_id":anchor}},
                   {"read": fields})
    rows = result["results"]
    checks = {
        "read_inside_frame_and_shadow": result["ok"] and rows[0].get("rows") == [["内部", "17"]],
        "text_inside_frame_and_shadow": result["ok"] and rows[1].get("text") == "内部",
        "table_inside_frame_and_shadow": result["ok"] and rows[2].get("rows") == [["子表"]],
        "isolated_outer_read": result["ok"] and rows[3].get("rows") == [["外部", "88"]],
    }
    t.js(nested + ".querySelector('input').setAttribute('aria-label','改名');void 0")
    changed = t.run(request, {"act":{"target":"外部"}})
    checks["do_not_read_outer_on_changed_context"] = (not changed["ok"] and
        changed["results"][0].get("error_code") == "STALE_OBSERVATION" and not t.js("eventsSeen"))
    t.observe()
    expired = t.run(request)
    checks["do_not_reuse_expired_context"] = (not expired["ok"] and
        expired["results"][0].get("error_code") == "STALE_OBSERVATION")
    return checks


def route_and_edit_cases(t):
    checks = {}

    def changed(key, html, mutation):
        t.js("reset('empty');root.innerHTML=" + json.dumps(html) + ";"
             "root.onclick=e=>{e.preventDefault();eventsSeen.push(e.target.id)};void 0")
        handle = t.observe()[0]["id"]
        t.js(mutation + ";void 0")
        r = t.run({"act": {"id": handle}})
        checks[key] = not r["ok"] and not t.js("eventsSeen") and (
            r["results"][-1].get("error_code") == "STALE_OBSERVATION")

    original = t.js("location.href")
    try:
        changed("same_dom_new_route", '<button id="confirm">确认</button>',
                "history.pushState({},'', '?order=second');root.prepend('第二单')")
        changed("same_dom_new_hash", '<button id="confirm">确认</button>',
                "history.replaceState({},'', '#/orders/third');root.prepend('第三单')")
    finally:
        t.js("history.replaceState(null,''," + json.dumps(original) + ")")
    changed("nested_recycled_list", '<ul><li><div><span>甲公司</span><button>处理</button></div></li></ul>',
            "root.querySelector('span').textContent='乙公司'")
    changed("secondary_data_key", '<button data-id="order" data-key="1">确认</button>',
            "root.firstChild.dataset.key='2'")
    changed("submit_validation_changed", '<form><button>确认</button></form>',
            "root.querySelector('button').formNoValidate=true")
    t.js("""reset('empty');root.onclick=null;root.innerHTML='<ul>'+['甲','乙'].map(v=>
           '<li><div><span>'+v+'</span><button>查看</button></div></li>').join('')+'</ul>';
           root.onclick=e=>eventsSeen.push(e.target.previousSibling.innerText);void 0""")
    r = t.run({"act":{"target":{"name":"查看","row":"乙","timeout_ms":0}}})
    checks["nested_row_by_name"] = r["ok"] and t.js("eventsSeen") == ["乙"]
    for key, edit in (
        ("changed_before_edit", "byId('field').value='new'"),
        ("changed_by_focus", "byId('field').onfocus=e=>e.target.value='new'"),
    ):
        t.js("""reset('empty');root.onclick=null;root.innerHTML='<input id=field aria-label=名称 value=old>';
                byId('field').oninput=e=>eventsSeen.push(e.isTrusted);void 0""")
        handle = t.observe()[0]["id"]
        t.js(edit + ";void 0")
        r = t.run({"type":{"id":handle,"text":"replace","replace":True}})
        checks[key] = not r["ok"] and not t.js("eventsSeen") and t.js("byId('field').value") == "new"
    t.js("""reset('empty');root.innerHTML='<article><div><span contenteditable autocomplete=one-time-code>'+
        'TEST-OTP</span></div><b>公开</b></article>';void 0""")
    r = t.run({"read":{"selector":"article","fields":{"内容":":scope","名称":"b"}}})
    checks["nested_sensitive_column"] = r["results"][0].get("rows") == [[None, "公开"]]
    t.js("reset('empty');root.onclick=null;void 0")
    return checks


FIELDS = {"product": ".name", "quantity": ".qty", "unit": ".unit"}
SIZE = 60


def measure(t, count, classic):
    raw = {"form": [], "named_form": [], "extract": [], "last_of_1200": []}
    expected = [[f"商品 {i}", str(100 + i), "件"] for i in range(SIZE)]
    legacy = [{"read": {"selector": f"#card{i} {s}"}} for i in range(SIZE) for s in FIELDS.values()]
    grouped = [{"read": {"selector": ".card", "fields": FIELDS, "limit": SIZE}}]
    steps = legacy if classic else grouped
    for i in range(count + 1):
        form = t.form()
        t.reset("form")
        start = time.perf_counter()
        result = t.run({"type": {"target": "描述", "text": TEXT, "replace": True}},
                       {"check": {"target": "启用", "checked": True}},
                       {"act": {"target": "保存"}},
                       {"wait_for": {"selector": "#status", "text": "已保存", "state": "dom"}},
                       record="named_form")
        named = 1000 * (time.perf_counter() - start)
        assert result["ok"] and t.js("eventsSeen") == [[TEXT, True, True]], result
        t.reset("large")
        t.js("void root.offsetHeight")
        start = time.perf_counter()
        result = t.run({"read": {"target": "记录 1199"}}, record="last_of_1200")
        last = 1000 * (time.perf_counter() - start)
        assert result["ok"] and result["results"][0].get("text") == "记录 1199", result
        t.js("root.innerHTML=Array.from({length:" + str(SIZE) + "},(_,i)=>"
             "'<article class=card id=card'+i+'><b class=name>商品 '+i+'</b><span class=qty>'+(100+i)+"
             "'</span><i class=unit>件</i><aside>other</aside></article>').join('');void root.offsetHeight")
        start = time.perf_counter()
        reply = t.run(*steps, record="extract")
        elapsed = 1000 * (time.perf_counter() - start)
        assert reply["ok"], str(reply)[:500]
        if classic:
            values = [r["text"] for r in reply["results"]]
            rows = [values[j:j+3] for j in range(0, len(values), 3)]
        else:
            answer = reply["results"][0]
            assert answer["headers"] == list(FIELDS)
            rows = answer["rows"]
        assert rows == expected, str(rows[:3])
        if i:
            for name, value in zip(raw, (form, named, elapsed, last)):
                raw[name].append(round(value, 3))
    return {key: {"median": round(statistics.median(vals), 3),
                  "p95": sorted(vals)[math.ceil(.95 * count)-1], "samples_ms": vals}
            for key, vals in raw.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=11)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--tokenizer", type=Path)
    parser.add_argument("--classic", action="store_true")
    args = parser.parse_args()
    source = args.source.resolve()
    sys.path[:0] = [str(source), str(ROOT)]
    chrome = os.environ["BLUEBEAN_TEST_CHROME"]
    with tempfile.TemporaryDirectory(prefix="bb-control-", ignore_cleanup_errors=True) as tmp:
        os.environ.update(BLUEBEAN_HOME=str(source), BLUEBEAN_DATA=tmp,
                          BLUEBEAN_PROFILE_ROOT=tmp, BLUEBEAN_PROFILE=tmp, DSH_HOME=tmp)
        with sandbox(chrome, Path(tmp)) as t:
            trials = [{**cases(t), **({} if args.classic else extra_cases(t))} for _ in range(args.rounds)]
            timings = measure(t, args.samples, args.classic) if args.samples else {}
        sizes, _ = render(source / "lan_plugin/index.js", t.responses, args.tokenizer, [])
    counts = {k: sum(int(row[k]) for row in trials) for k in trials[0]}
    result = {"timings": timings, "checks": counts, "rounds": args.rounds, "sizes": sizes}
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    print("accuracy", sum(counts.values()), "/", len(counts) * args.rounds,
          "failed", [k for k in counts if counts[k] != args.rounds])
    print("median ms", {k: v["median"] for k, v in timings.items()})
    print("rendered", sizes)
    return 0 if args.classic or min(counts.values()) == args.rounds else 1


if __name__ == "__main__":
    sys.exit(main())
