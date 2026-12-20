"""Compare the same local fixtures under two bridge revisions. No account or model required.

Set BLUEBEAN_TEST_CHROME and BLUEBEAN_TEST_NODE, then run with --output .work/bench.
Optional --source points at a second checkout. --tokenizer reads a local tokenizer.json
(requires tokenizers); counts rendered tool text only, without chat templates or images.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
ENV = "fixture"
SESSION = "test-conversation"
TEXT = "BlueBean 综合测试 2026"
RENDER = """
const {pathToFileURL} = require('node:url')
const input = JSON.parse(require('node:fs').readFileSync(0,'utf8'))
import(pathToFileURL(process.argv[1])).then(({apply}) => {
  const tools = new Map()
  apply({ tools:{register(t){ tools.set(t.name,t) }}, inject(){} })
  const task = tools.get('browser_task')
  const out = {tool:JSON.stringify({description:task.description,parameters:task.parameters})}
  for (const [name, value] of Object.entries(input)) out[name] = task.output.render({},value)[0].text
  process.stdout.write(JSON.stringify(out))
})
"""


def render(plugin, responses, tokenizer, samples):
    inputs = dict(responses)
    for index, batch in enumerate(samples):
        for name, value in batch.items():
            inputs[f"{index}.{name}"] = value
    proc = subprocess.run([os.environ.get("BLUEBEAN_TEST_NODE", "node"), "-e", RENDER,
                           str(plugin)], input=json.dumps(inputs).encode(),
                          capture_output=True, timeout=25)
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode(errors="replace"))
    text = json.loads(proc.stdout)
    result = {k: {"chars": len(v), "bytes": len(v.encode())} for k, v in text.items()
              if k == "tool" or k in responses}
    stats = {}
    if tokenizer:
        from tokenizers import Tokenizer
        encoder = Tokenizer.from_file(str(tokenizer))

        def count(name):
            return len(encoder.encode(text[name], add_special_tokens=False).ids)

        for name in result:
            result[name]["tokens"] = count(name)
        values = {}
        for index, batch in enumerate(samples):
            totals = {name: count(f"{index}.{name}") for name in batch}
            totals["form_total"] = totals["form_observe"] + totals["form_actions"]
            for name, value in totals.items():
                values.setdefault(name, []).append(value)
        stats = {k: dict(median=statistics.median(v), minimum=min(v), maximum=max(v), samples=len(v))
                 for k, v in values.items()}
    return result, stats


@contextmanager
def sandbox(chrome, profile):
    from browser_backend import BrowserBackend, BrowserCdp
    from lan_bridge import Bridge, BrowserExecutionLock
    from session_browser_scope import SessionBrowserScopes
    import lan_bridge
    page = Path(__file__).with_name("browser_tasks_fixture.html").as_uri()
    process = subprocess.Popen([chrome, f"--user-data-dir={profile}", "--remote-debugging-port=0",
                                "--headless=new", "--disable-gpu", "--disable-background-networking",
                                "--no-first-run", "--no-default-browser-check", "--window-size=1024,768",
                                page], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    bridge, control = None, None
    try:
        deadline = time.monotonic() + 20
        port_file = profile / "DevToolsActivePort"
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("isolated browser exited")
            try:
                backend = BrowserBackend(port=int(port_file.read_text().splitlines()[0]))
                target = next(t for t in backend.targets() if t["url"].endswith('/browser_tasks_fixture.html'))
                break
            except (StopIteration, OSError, IndexError, ValueError):
                time.sleep(.05)
        else:
            raise TimeoutError("fixture target never opened")
        control = BrowserCdp(target["webSocketDebuggerUrl"])
        while not control.evaluate("typeof reset === 'function'"):
            if time.monotonic() > deadline:
                raise TimeoutError("fixture did not load")
            time.sleep(.03)
        bridge = Bridge.__new__(Bridge)
        bridge.backend = backend
        bridge.udd = profile
        bridge.permissions = {"preset": "full"}
        bridge.execution_lock = BrowserExecutionLock()
        bridge._page_activity_lock = threading.Lock()
        bridge._page_activity = {}
        bridge._page_waiting = set()
        bridge.snapshots = {}
        bridge.browser_scopes = SessionBrowserScopes(profile / "grants.json")
        bridge.browser_scopes.set(SESSION, [ENV], {ENV})
        bridge._publish_page_activity = lambda: None
        lan_bridge.audit = lambda record: None
        tab = {"target_id": target["id"], "url": page, "title": "local", "selected": False}
        backend.live_state = lambda **kw: {"active": ENV, "envs": [{"env_id": ENV, "tabs": [tab]}]}
        backend.env_state = backend.live_state
        backend.cursor_event = lambda *a, **kw: False
        yield Tasks(bridge, control, tab["target_id"])
    finally:
        if bridge:
            bridge.backend.close_sessions()
        if control:
            try:
                control.send("Browser.close", timeout=2)
            except Exception:
                pass
            control.close()
        try:
            process.wait(4)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(5)


class Tasks:
    def __init__(self, bridge, control, tab):
        self.bridge, self.js, self.tab = bridge, control.evaluate, tab
        self.responses = {}
        self.samples = []

    def reset(self, kind):
        self.js("reset(" + json.dumps(kind) + ")")

    def run(self, *steps, record=None, compact=True):
        task = {"pages": [{"env": ENV, "tab_id": self.tab}], "steps": list(steps)}
        if compact:
            task["response_format"] = "compact"
        reply = self.bridge.run_task(task, session_id=SESSION)
        if "per_page" not in reply:
            raise RuntimeError(reply)
        if record:
            self.responses[record] = reply
        return reply["per_page"][self.tab]

    def observe(self, **args):
        return self.run({"observe": args})["results"][0]["elements"]

    def form(self):
        self.reset("form")
        start = time.perf_counter()
        rows = self.run({"observe": {}}, record="form_observe")["results"][0]["elements"]
        ids = {item["name"]: item["id"] for item in rows}
        reply = self.run({"type": {"id": ids["描述"], "text": TEXT, "replace": True}},
                         {"check": {"id": ids["启用"], "checked": True}},
                         {"act": {"id": ids["保存"]}},
                         {"wait_for": {"selector": "#status", "text": "已保存", "state": "dom"}},
                         record="form_actions")
        elapsed = (time.perf_counter() - start) * 1000
        if not reply["ok"] or self.js("eventsSeen") != [[TEXT, True, True]]:
            raise AssertionError(reply)
        return elapsed

    def timings(self, runs, record_tokens=False):
        readings = {"form": [], "observe_160": [], "observe_8": []}
        for trial in range(runs + 1):
            elapsed = self.form()
            if trial:
                readings["form"].append(elapsed)
            self.reset("large")
            # A 1,200-row layout/paint otherwise lands in one of the two
            # measurements depending on timing. Compare the same settled DOM
            # and alternate order so neither window always runs first.
            self.js("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))",
                    await_promise=True, timeout=5)
            for limit in ((160, 8) if trial % 2 else (8, 160)):
                name = "observe_" + str(limit)
                start = time.perf_counter()
                reply = self.run({"observe": {"limit": limit}}, record=name)
                elapsed = (time.perf_counter() - start) * 1000
                rows = reply["results"][0]["elements"]
                if len(rows) != limit or rows[-1].get("name") != f"记录 {limit-1}":
                    raise AssertionError("observation limit or order changed")
                if trial:
                    readings[name].append(elapsed)
            # Random observation IDs recur for every element. Measure multiple
            # actual plugin renderings, keeping memory bounded on long runs.
            if trial and record_tokens and len(self.samples) < 31:
                self.samples.append(dict(self.responses))
        return {k: {"median_ms": round(statistics.median(v), 2),
                    "p95_ms": round(sorted(v)[(95*len(v)-1)//100], 2),
                    "samples_ms": [round(t, 2) for t in v]} for k, v in readings.items()}

    def matrix(self):
        checks = {}

        def case(name, fn):
            try:
                checks[name] = bool(fn())
            except Exception as exc:
                checks[name] = False
                print(f"{name}: {type(exc).__name__} {str(exc)[:160]}", file=sys.stderr)

        self.reset("semantic")
        items = self.observe()
        names = {item["name"]: item["id"] for item in items}
        for name in ("收货地址", "配送 方式", "图库", "展开更多", "笔记", "动态"):
            case("label/" + name, lambda: name in names)
        case("switch", lambda: self.run(*[{"check": {"id": names["通知"], "checked": True}}] * 2)["ok"]
             and self.js("eventsSeen") == [True])
        case("tab", lambda: self.run({"act": {"id": names["动态"]}})["ok"]
             and self.js("byId('news').ariaSelected") == "true")
        case("plaintext", lambda: self.run({"type": {"id": names["笔记"], "text": TEXT, "replace": True}})["ok"]
             and self.js("byId('notes').innerText") == TEXT)
        self.reset("large")
        case("late_label", lambda: [e["name"] for e in self.observe(query="项目编号", limit=2)] == ["项目编号"])
        case("pagination", lambda: [e["name"] for e in self.observe(offset=1005, limit=3)] ==
             ["记录 1005", "记录 1006", "记录 1007"])
        self.js("byId('last').scrollIntoView()")
        case("viewport", lambda: any(e["name"] == "项目编号" for e in self.observe(viewport_only=True)))
        self.reset("article")
        case("read_offset", lambda: self.run({"read": {"selector": "article", "offset": 2000}})["results"][0]["text"] == "最后一段")
        self.reset("context")
        names = {item["name"]: item["id"] for item in self.observe()}
        case("shadow_frame_shadow", lambda: self.run({"act": {"id": names["乙"]}})["ok"] and self.js("eventsSeen") == ["乙"])
        case("nested_type", lambda: self.run({"type": {"id": names["备注"], "text": TEXT, "replace": True}})["results"][0]["verified"])
        self.reset("partial")
        case("partial_cover", lambda: self.run({"act": {"id": self.observe()[0]["id"]}})["ok"]
             and self.js("eventsSeen") == ["wide"])
        self.reset("stale")
        target = self.observe()[0]["id"]
        self.js("byId('changed').textContent='不同操作'")
        case("reject_stale", lambda: not self.run({"act": {"id": target}})["ok"] and self.js("eventsSeen") == [])
        self.reset("check")
        target = self.observe()[0]["id"]
        case("idempotent_check", lambda: self.run(*[{"check": {"id": target, "checked": True}}] * 2)["ok"]
             and self.js("eventsSeen") == [True])
        self.reset("reject")
        names = {item["name"]: item["id"] for item in self.observe()}
        case("no_submit_on_mismatch", lambda: not self.run({"type": {"id": names["描述"], "text": TEXT}},
             {"act": {"id": names["保存"]}})["ok"] and self.js("eventsSeen") == [])
        self.reset("wait")
        case("late_enable", lambda: self.run({"wait_for": {"selector": "#late", "timeout_ms": 1500}})["ok"])
        self.reset("grid")
        case("table_query", lambda: self.run({"read": {"rows": True, "query": "项目31"}})["results"][0]["rows"]
             == [["项目31", "编辑"]])
        case("table_page", lambda: self.run({"read": {"rows": True, "offset": 20, "limit": 2}})["results"][0]["next_offset"] == 22)
        case("container", lambda: len(self.observe(within="tbody", role="button", limit=100)) == 60)
        case("row_identity", lambda: [e["row"] for e in self.observe(query="项目31")] == ["项目31"])
        target = self.observe()[0]["id"]
        self.js("document.querySelector('tbody td').textContent='项目X'")
        case("recycled_row", lambda: not self.run({"act": {"id": target}})["ok"] and self.js("eventsSeen") == [])
        self.reset("ariaGrid")
        case("aria_grid", lambda: self.run({"read": {"rows": True}})["results"][0]["rows"] == [["工具"]])
        self.reset("modal")
        case("late_dialog", lambda: self.observe(limit=1)[0]["name"] == "确认")
        self.reset("options")
        target = self.observe()[0]["id"]
        case("option_query", lambda: self.run({"read": {"id": target, "options": True, "query": "城市 411"}})
             ["results"][0]["options"][0]["value"] == "city411")
        case("large_select", lambda: self.run({"select": {"id": target, "values": ["城市 411"]}})["ok"]
             and self.js("eventsSeen") == ["city411"])
        case("ambiguous_option", lambda: not self.run({"select": {"id": target, "value": "同名"}})["ok"]
             and self.js("eventsSeen") == ["city411"])
        case("disabled_group", lambda: not self.run({"select": {"id": target, "value": "blocked"}})["ok"]
             and self.js("eventsSeen") == ["city411"])
        self.reset("hover")
        case("hover_change", lambda: not self.run({"act": {"id": self.observe()[0]["id"]}})["ok"] and self.js("eventsSeen") == [])
        self.reset("focus")
        case("focus_redirection", lambda: not self.run({"type": {"id": self.observe()[0]["id"], "text": TEXT}})["ok"]
             and self.js("byId('wrong').value") == "")
        self.reset("hidden")
        case("sensitive_values", lambda: "TEST_ONLY_IGNORE" not in str(self.observe()) and
             "TEST_ONLY_IGNORE" not in str(self.run({"read": {"selector": "#private"}})))
        self.reset("append")
        target = self.observe()[0]["id"]
        case("append_unicode", lambda: self.run({"type": {"id": target, "text": "新增☺"}})["ok"]
             and self.js("byId('box').value") == "起始汉字 long initial text新增☺")
        case("clear", lambda: self.run({"clear": {"id": target}})["ok"] and self.js("byId('box').value") == "")
        self.reset("duplicate")
        case("duplicate_id", lambda: self.run({"act": {"id": self.observe()[1]["id"]}})["ok"] and self.js("eventsSeen") == ["右"])
        self.reset("keyboard")
        case("one_enter_one_submit", lambda: self.run({"key": {"id": self.observe()[0]["id"], "keys": ["ENTER"]}})["ok"]
             and self.js("eventsSeen") == [True])
        self.reset("menus")
        target = self.observe()[1]["id"]
        case("related_menu", lambda: self.run({"menu_select": {"id": target, "path": ["选择"], "timeout_ms": 500}})["ok"]
             and self.js("eventsSeen") == ["选择"])
        case("ambiguous_menu", lambda: not self.run({"menu_select": {"id": target, "path": ["同名"], "timeout_ms": 500}})["ok"]
             and self.js("eventsSeen") == ["选择"])
        self.reset("wait")
        case("observe_wait", lambda: self.observe(query="继续", timeout_ms=1000)[0]["name"] == "继续")
        self.reset("rerender")
        target = self.observe()[0]["id"]
        self.js("remount()")
        case("late_remount", lambda: self.run({"act": {"id": target}})["ok"] and self.js("eventsSeen") == ["mounted"])
        self.reset("coveredFrame")
        case("frame_parent_cover", lambda: self.observe()[0].get('occluded') and
             not self.run({"wait_for": {"id": self.observe()[0]["id"], "state": "actionable", "timeout_ms": 100}})["ok"]
             and self.js("eventsSeen") == [])
        self.reset("form")
        case("named_form", lambda: self.run(
            {"type":{"target":"描述","text":TEXT,"replace":True}},
            {"check":{"target":{"role":"checkbox","name":"启用"},"checked":True}},
            {"act":{"target":{"role":"button","name":"保存"}}},
            {"wait_for":{"selector":"#status","text":"已保存","state":"dom"}},
            record="named_form")["ok"] and self.js("eventsSeen") == [[TEXT,True,True]])
        self.reset("grid")
        saved = self.observe(limit=1)[0]["id"]
        case("reject_ambiguous_name", lambda: self.run({"act":{"target":"编辑"}})["results"][0]["error_code"]
             == "TARGET_AMBIGUOUS" and self.js("eventsSeen") == [])
        case("exact_row_and_retained_id", lambda: self.run(
            {"act":{"target":{"name":"编辑","within":"tbody","row":"项目31"}}},
            {"act":{"id":saved}})["ok"] and self.js("eventsSeen") == ["项目31","项目0"])
        case("reject_partial_name", lambda: self.run({"act":{"target":{"name":"编","timeout_ms":0}}})
             ["results"][0]["error_code"] == "TARGET_NOT_FOUND" and self.js("eventsSeen.length") == 2)
        case("reject_id_target_conflict", lambda: not self.run({"act":{"target":"编辑","id":saved}})
             ["ok"] and self.js("eventsSeen.length") == 2)
        self.reset("context")
        case("nested_by_name", lambda: self.run({"act":{"target":"乙"}})["ok"] and self.js("eventsSeen") == ["乙"])
        self.reset("wait")
        case("late_named_control", lambda: self.run({"act":{"target":{"name":"继续","timeout_ms":1500}}})["ok"])
        self.reset("rollback")
        case("controlled_restore", lambda: not self.run({"type":{"target":"描述","text":TEXT}},
             {"act":{"target":"保存"}})["ok"] and self.js("eventsSeen") == [])
        self.reset("switchFocus")
        case("key_focus_loss", lambda: not self.run({"type":{"target":"起点","text":"xyz","typing":"keys"}})
             ["ok"] and self.js("[byId('start').value,byId('other').value]") == ["x",""])
        self.reset("replaceField")
        case("editor_replaced", lambda: not self.run({"type":{"target":"描述","text":TEXT}})["ok"])
        self.reset("replaceCheck")
        case("check_replaced", lambda: not self.run({"check":{"target":"原始选项","checked":True}})["ok"])
        self.reset("changePrefix")
        case("prefix_changed", lambda: not self.run({"type":{"target":"前缀","text":TEXT}})["ok"])
        self.reset("customChecks")
        checks_list = self.observe()
        case("label_no_duplicates", lambda: [e["name"] for e in checks_list].count("普通复选") == 1)
        case("styled_checkbox", lambda: self.run(*[{"check":{"target":"允许提醒","checked":True}}]*2)["ok"]
             and self.js("eventsSeen") == [True])
        case("styled_radio", lambda: self.run({"check":{"target":"按月","checked":True}})["ok"]
             and self.js("byId('styledRadio').checked"))
        case("disabled_label", lambda: any(e["name"] == "锁定" and e.get("disabled") for e in checks_list))
        case("pressed_once", lambda: self.run(*[{"check":{"target":"置顶","checked":True}}]*2)["ok"]
             and self.js("eventsSeen") == [True,"toggle"])
        self.reset("pointer")
        case("pointer_region", lambda: len(self.observe()) == 2 and
             self.run({"act":{"target":"展开商品"}})["ok"] and self.js("eventsSeen") == [True])
        case("invalid_scope", lambda: self.run({"act":{"target":{"name":"展开商品","within":"["}}})
             ["results"][0]["error_code"] == "INVALID_SELECTOR" and self.js("eventsSeen") == [True])
        self.reset("links")
        case("link_page", lambda: self.run({"read":{"links":True,"limit":1}})["results"][0]["next_offset"] == 1)
        case("link_query", lambda: self.run({"read":{"selector":"article","links":True,"query":"文档","offset":1}})
             ["results"][0]["links"] == [{"name":"文档二","url":"https://example.test/two"}])
        self.reset("focus")
        case("focus_without_click", lambda: self.run({"act":{"id":self.observe()[0]["id"],"action":"focus"}})
             ["ok"] and self.js("document.activeElement.id") == "first")
        self.reset("focus")
        self.js("byId('first').onfocus = () => byId('wrong').focus()")
        case("verify_focus", lambda: not self.run({"act":{"id":self.observe()[0]["id"],"action":"focus"}})["ok"]
             and self.js("document.activeElement.id") == "wrong")
        self.reset("spa")
        case("spa_result", lambda: self.run({"wait_for":{"url_contains":"#orders?item=", "text_absent":"正在加载",
             "selector":"#result","state":"dom","timeout_ms":1000}})["ok"] and self.js("byId('result').innerText")=="已完成")
        return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--samples", type=int, default=7)
    parser.add_argument("--tokenizer", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", action="store_true", help="Report unsupported fixtures without failing")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    args.output.mkdir(parents=True, exist_ok=True)
    source = args.source.resolve()
    sys.path[:0] = [str(source), str(ROOT)]
    chrome = os.getenv("BLUEBEAN_TEST_CHROME") or shutil.which("chromium") or shutil.which("chrome")
    if not chrome:
        parser.error("set BLUEBEAN_TEST_CHROME to a Chromium executable")
    with tempfile.TemporaryDirectory(prefix="bb-bench-", ignore_cleanup_errors=True) as tmp:
        os.environ.update(BLUEBEAN_HOME=str(source), BLUEBEAN_DATA=tmp,
                          BLUEBEAN_PROFILE_ROOT=tmp, BLUEBEAN_PROFILE=tmp, DSH_HOME=tmp)
        with sandbox(chrome, Path(tmp)) as tasks:
            timings = tasks.timings(args.samples, record_tokens=bool(args.tokenizer))
            checks = tasks.matrix()
        sizes, token_stats = render(source / "lan_plugin" / "index.js", tasks.responses, args.tokenizer,
                                    tasks.samples)
    result = {"timings": timings, "checks": checks, "sizes": sizes}
    if token_stats:
        result["token_stats"] = token_stats
    (args.output / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if args.baseline or all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
