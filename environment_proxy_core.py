"""Generate and start one local Mihomo listener for an environment route."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

from _nowindow import no_window


def core_path():
    from bluebean_paths import APP_ROOT
    configured = os.environ.get('BLUEBEAN_MIHOMO')
    return Path(configured) if configured else APP_ROOT / 'tools' / 'mihomo.exe'


def core_config(record):
    upstream = {**record['node'], 'name': 'transit', 'udp': False}
    outbounds = [upstream]
    landing = record.get('landing')
    if landing:
        scheme = landing['scheme']
        outbound = {
            'name': 'landing', 'type': 'http' if scheme == 'https' else scheme,
            'server': landing['host'], 'port': int(landing['port']), 'udp': False,
            'dialer-proxy': 'transit',
        }
        if scheme == 'https':
            outbound['tls'] = True
        if landing.get('username'):
            outbound.update(username=landing['username'], password=landing['password'])
        outbounds.append(outbound)
    return {
        'log-level': 'silent', 'allow-lan': False, 'ipv6': True, 'mode': 'rule',
        'bind-address': '127.0.0.1', 'geo-auto-update': False,
        'tun': {'enable': False}, 'dns': {'enable': False}, 'sniffer': {'enable': False},
        'profile': {'store-selected': False, 'store-fake-ip': False},
        'listeners': [{'name': 'bluebean', 'type': 'socks', 'listen': '127.0.0.1',
                       'port': urlsplit(record['proxy']).port, 'udp': False}],
        'proxies': outbounds,
        'rules': ['MATCH,' + outbounds[-1]['name']],
    }


def start_core(record, directory):
    binary = core_path().resolve(strict=True)
    directory.mkdir(parents=True, exist_ok=True)
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith('CLASH_')}
    config = json.dumps(core_config(record), ensure_ascii=False).encode('utf-8')
    child = subprocess.Popen([str(binary), '-d', str(directory), '-f', '-'],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, env=env, creationflags=no_window())
    try:
        with child.stdin:
            child.stdin.write(config)
    except BaseException:
        child.kill()
        child.wait()
        raise
    return child
