"""Initialize product helpers after the browser starts, without owning its UI."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import time
import traceback

from _runtime_state import atomic_json, startup_lock
from bluebean_paths import DATA_ROOT


def attach_workbench(profile: Path, url: str, timeout: float = 35.0) -> dict:
    """Attach once, including when the listener wins the race with Chrome."""
    import env_cli

    native = env_cli.resolve_profile_dir(profile)
    command = {"command": "overlay", "mode": "attach", "url": url}
    deadline = time.monotonic() + timeout
    while (remaining := deadline - time.monotonic()) > 0:
        reply = env_cli.send(native, command, remaining)
        if reply.get("ok") or reply.get("error") != "no window":
            return reply
        # Chrome can already own the profile before it has a BrowserView.
        time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
    return {"ok": False, "error": "browser window unavailable"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True, type=Path)
    args = parser.parse_args()
    profile = args.profile.resolve()
    os.environ["BLUEBEAN_PROFILE"] = str(profile)
    os.environ["BLUEBEAN_PROFILE_ROOT"] = str(profile.parent)
    import bluebean_paths
    bluebean_paths.PROFILE_DIR = profile
    bluebean_paths.PROFILE_ROOT = profile.parent
    started = time.monotonic()
    state = {"pid": os.getpid(), "status": "starting", "started_at": time.time()}
    acquired = False
    def report(status, **fields):
        state.update(status=status, seconds=round(time.monotonic() - started, 3), **fields)
        atomic_json(DATA_ROOT / ".startup-services.json", state)
        print(json.dumps(state, ensure_ascii=False), flush=True)
    try:
        with startup_lock(DATA_ROOT / ".product-startup.lock", timeout=2):
            acquired = True
            report("starting")
            import _ensure_bridge
            import _ensure_relays
            import _dsh_web
            with ThreadPoolExecutor(max_workers=2) as pool:
                relay = pool.submit(_ensure_relays.ensure_relays, False, args.profile)
                bridge = _ensure_bridge.ensure_bridge()
                if not bridge.get("ok"):
                    report("bridge-unavailable", error=bridge.get("detail"))
                    return 2
                if bridge.get('reload_pending'):
                    report('bridge-reload-pending',bridge_port=bridge['port'],error=bridge.get('detail'))
                    return 2
                report("bridge-ready", bridge_port=bridge["port"])
                workbench = _dsh_web.ensure(attach=False)
                for delay in (2, 5, 10):
                    if not workbench.get("deferred"):
                        break
                    time.sleep(delay)
                    workbench = _dsh_web.ensure(attach=False)
                if not workbench.get("ok"):
                    report("workbench-unavailable", error=workbench.get("error"))
                    return 3
                report("workbench-listening", reused=bool(workbench.get("reused")))
                reply = attach_workbench(profile, workbench["url"])
                if not reply.get("ok"):
                    report("attachment-unavailable", error=reply.get("error"))
                    return 4
                report("ready", relay_pending=not relay.done())
                marker = DATA_ROOT / ".first-run-runtime-ready-v1.json"
                if not marker.is_file():
                    atomic_json(marker, {"completed_at": time.time(), "runtime_version": 1})
                # Proxy recovery can finish independently of the first-use notice.
                relay.result()
                return 0
    except TimeoutError:
        if acquired:
            report("failed", error="Timed out while initializing background services")
            return 1
        print("Service initialization already in progress.", flush=True)
        return 0
    except Exception as exc:
        traceback.print_exc()
        report("failed", error=f"{type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
