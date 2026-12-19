"""Start BlueBean's private TCP proxy worker for one environment route."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

from _nowindow import no_window


def core_path():
    from bluebean_paths import APP_ROOT

    packaged = APP_ROOT / 'tools' / 'BlueBeanProxy.exe'
    if packaged.is_file():
        return packaged
    return Path(__file__).resolve().parent / 'build' / 'BlueBeanProxy.exe'


def core_config(record):
    config = {
        'port': urlsplit(record['proxy']).port,
        'transit': {**record['node'], 'name': 'transit'},
    }
    if landing := record.get('landing'):
        scheme = landing['scheme']
        outbound = {
            'name': 'landing', 'type': 'http' if scheme == 'https' else scheme,
            'server': landing['host'], 'port': int(landing['port']),
        }
        if scheme == 'https':
            outbound['tls'] = True
        if landing.get('username'):
            outbound.update(username=landing['username'], password=landing['password'])
        config['landing'] = outbound
    return config


def start_core(record):
    data = json.dumps(core_config(record), ensure_ascii=False).encode('utf-8') + b'\n'
    child = subprocess.Popen([str(core_path().resolve(strict=True))], stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=no_window())
    try:
        child.stdin.write(data)
        child.stdin.flush()
    except BaseException:
        child.stdin.close()
        child.kill()
        child.wait()
        raise
    return child
