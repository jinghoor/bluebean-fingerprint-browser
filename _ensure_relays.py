"""Preflight: make sure every environment's relay is actually listening before launching.

Root cause of the operator's "You're offline": the three `fp_proxy.py serve` relays had died, so the
environments pointed at `socks5://127.0.0.1:<port>` where nothing listened. The browser then shows
"Connect to the internet" even though the machine is online.

`ensure_relays()` is called by the launcher and can also run standalone:

  python _ensure_relays.py
"""

from __future__ import annotations

import json
import pathlib
import socket
import subprocess
import sys
import time
from _nowindow import console_python, no_window

from bluebean_paths import APP_ROOT as HERE, DATA_ROOT, PROFILE_DIR

PROFILE = PROFILE_DIR / "Default"
STATE = PROFILE / "envs.json"


def port_of(proxy: str) -> int | None:
    """Local port from `socks5://127.0.0.1:PORT` (only localhost proxies have a relay)."""
    if "127.0.0.1:" not in proxy:
        return None
    tail = proxy.rsplit(":", 1)[-1].strip("/")
    return int(tail) if tail.isdigit() else None


def listening(port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _read_envs(profile: pathlib.Path) -> list[dict]:
    """Take one snapshot, allowing for a concurrent Windows file replacement."""
    state_file = profile / "Default" / "envs.json"
    delays = iter((.015, .035, .075, .15))
    while True:
        try:
            text = state_file.read_text(encoding="utf-8")
            break
        except FileNotFoundError:
            return []
        except PermissionError:
            delay = next(delays, None)
            if delay is None:
                raise
            time.sleep(delay)
    return json.loads(text).get("envs", [])


def dead_envs(profile: pathlib.Path = PROFILE.parent, exclude=()) -> list[str]:
    return _dead_envs(_read_envs(profile), exclude)


def _dead_envs(entries, exclude) -> list[str]:
    dead = []
    for entry in entries:
        proxy = entry.get("proxy", "")
        if proxy in exclude:
            continue
        port = port_of(proxy)
        if port is None:
            continue
        if not listening(port):
            dead.append(entry.get("env_id", ""))
    return [env for env in dead if env]


def ensure_relays(verbose: bool = True, profile: pathlib.Path = PROFILE.parent) -> dict:
    """Start relays for environments whose local proxy port stopped listening."""
    from env_management import ManagementError
    from environment_proxy import ProxySettings
    entries = _read_envs(profile)
    managed = set()
    failed = []
    if entries:
        settings = ProxySettings(profile / 'Default')
        managed = {record['proxy'] for record in settings.read().values()}
        for row in entries:
            proxy = row.get('proxy', '')
            if proxy in managed:
                try:
                    settings.restore([proxy])
                except ManagementError:
                    failed.append(row['env_id'])
    dead = _dead_envs(entries, managed)
    if not dead:
        if verbose:
            print("  relays: unavailable for " + ", ".join(failed) if failed else "  relays: all listening")
        return {"ok": not failed, "restarted": [], "failed": failed}
    if verbose:
        print(f"  relays: dead for {dead} -> starting them")
    result = subprocess.run(
        [console_python(), str(HERE / "bind_env_proxies.py"), "--accounts", ",".join(dead),
         "--profile", str(profile), "--restore-only", "--no-restart"],
        cwd=str(HERE), capture_output=True, text=True, timeout=90,
        creationflags=no_window())
    tail = (result.stdout or "").strip().splitlines()
    if verbose:
        for line in tail[-6:]:
            print("   ", line)
        if result.returncode != 0:
            print("   ", (result.stderr or "")[-300:])
    return {"ok": result.returncode == 0 and not failed, "restarted": dead, "failed": failed,
            "output": result.stdout or "", "rc": result.returncode}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("=== proxy preflight ===")
    result = ensure_relays()
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main())
