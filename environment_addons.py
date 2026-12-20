"""BlueBean's local addon broker. Only the installed DSH server calls this endpoint.

The DSH plugin owns live MCP changes and the authenticated UI. This broker never
parses DSH credentials or Chromium Preferences. Browser state comes from the
running registry. Skill moves stay within this installation's private data root.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import threading
import time
import uuid

from _runtime_state import atomic_json

ID = re.compile(r'[a-p]{32}')
NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
PAIR_KEY = re.compile(r'(?:skill|mcp|browser):[a-zA-Z0-9._:-]{1,180}')
MAX_SKILL = 2 * 1024 * 1024
ERRORS = {
    'stale': '扩展状态已在其他页面更改，请刷新后重新确认。',
    'missing': '此扩展已移除，请刷新列表。',
    'protected': '浏览器策略或扩展权限不允许此操作，请在扩展管理页查看详情。',
    'developer_mode_required': '请先开启开发者模式，并确认浏览器策略允许加载本机扩展。',
    'already_installed': '该目录或扩展编号已安装，请在浏览器扩展页更新原扩展。',
    'invalid_manifest': '扩展清单无效。',
    'invalid_directory': '请选择本机已解压的扩展目录。',
    'install_failed': '浏览器未能安装扩展，请检查清单、文件、版本和策略。',
    'no_window': '请先打开蓝豆浏览器窗口。',
    'active_environment_required': '请先切到已授权且允许使用此扩展的环境，并打开普通网页。',
    'popup_unavailable': '此扩展在当前页面没有可用弹窗，或弹窗已打开。',
    'not_ready': '扩展服务正在启动，请稍后重试。',
    'enable_failed': '扩展未能启用，请在扩展管理页检查权限或加载错误。',
    'disable_failed': '扩展未能停用，请刷新后核对状态。',
    'remove_failed': '扩展未能卸载，请刷新后核对状态。',
}


class AddonError(Exception):
    def __init__(self, message, code='INVALID', *, uncertain=False):
        super().__init__(message)
        self.code = code
        self.uncertain = uncertain


def require(condition, message='请求参数不正确。', code='INVALID'):
    if not condition:
        raise AddonError(message, code)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def clean(value, length=420):
    if not isinstance(value, (str, float, int)) or isinstance(value, bool):
        return ''
    return ' '.join(re.sub(r'[\x00-\x1f\u202a-\u202e\u2066-\u2069]', ' ', str(value)).split())[:length]


def normal_path(path):
    return (not path.is_symlink() and not getattr(path, 'is_junction', lambda: False)() and
            not getattr(path.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def inside(folder, parent):
    require(folder.parent == parent and folder.resolve().parent == parent and normal_path(folder),
            '无法管理指向其他位置的链接。')


def local_package(value):
    require(isinstance(value, str) and 1 < len(value) <= 4096 and '\x00' not in value)
    path = Path(value.strip().strip('"'))
    require(path.is_absolute() and len(path.parts) >= 2 and not path.drive.startswith('\\')
            and '..' not in path.parts and all(':' not in part for part in path.parts[1:]),
            '请选择本机的完整文件夹路径。')
    try:
        for p in [*reversed(path.parents), path]:
            require(normal_path(p), '安装目录不能使用符号链接或重解析点。')
        require(path.is_dir() and path.resolve() == path, '请选择本机的文件夹。')
    except OSError:
        raise AddonError('找不到该文件夹或没有读取权限。') from None
    return path


def file_digest(path):
    require(normal_path(path) and path.is_file(), '插件包含链接或无法读取的文件。')
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def package_revision(folder, *, extension=False):
    # The approval must refer to the same files as the subsequent load.
    files, total = {}, 0
    queue = [folder]
    entries = 0
    while queue:
        directory = queue.pop()
        for child in directory.iterdir():
            entries += 1
            require(entries <= 12000, '文件数量过多，请仅选择插件自身的目录。')
            require(normal_path(child), '安装目录中含有符号链接或重解析点。')
            if child.is_dir():
                if extension and child.parent == folder and child.name == '_metadata':
                    # Chrome maintains this directory when reloading an unpacked package.
                    continue
                queue.append(child)
                continue
            total += child.stat().st_size
            require(total <= 256 * 1024 * 1024, '插件超过 256 MB，请使用原生安装入口。')
            files[child.relative_to(folder).as_posix()] = file_digest(child)
    return digest(files)


def strings(value):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [item for item in value[:40] if isinstance(item, str)
            and re.fullmatch(r'[A-Za-z0-9_:-]{1,96}', item)]


def skill_info(file):
    import yaml
    if not file.is_file() or not normal_path(file) or file.stat().st_size > MAX_SKILL:
        return None
    raw = file.read_bytes()
    text = raw.decode('utf-8-sig').replace('\r\n', '\n')
    if not text.startswith('---\n'):
        return None
    end = re.search(r'^---$', text[4:65540], re.M)
    if not end:
        return None
    try:
        info = yaml.load(text[4:4 + end.start()], Loader=yaml.BaseLoader)
    except (yaml.YAMLError, RecursionError, ValueError):
        return None
    if not isinstance(info, dict):
        return None
    # Reject invocation keys that the DSH filesystem provider would reject.
    if any(field in info for field in ('disableModelInvocation', 'modelInvocable', 'userInvocable')):
        return None
    for field in ('user-invocable', 'disable-model-invocation'):
        if field in info and str(info[field]).lower() not in ('true', 'false', '1', '0', 'yes', 'no', 'on', 'off'):
            return None
    name = info.get('name')
    description = info.get('description')
    if not (isinstance(name, str) and NAME.fullmatch(name) and
            isinstance(description, str) and description.strip()):
        return None
    meta = info.get('metadata')
    meta = meta if isinstance(meta, dict) else {}
    refs = meta.get('bluebean')
    refs = refs if isinstance(refs, dict) else {}
    hints = {'mcp': strings(refs.get('mcp')) + strings(meta.get('mcp_servers')),
             'browser': strings(refs.get('extensions')) + strings(meta.get('extension_ids')),
             'skill': strings(refs.get('skills'))}
    # Index only conventional identifiers, never return the skill body.
    hints['browser'] += re.findall(r'chrome-extension://([a-p]{32})/', text)[:32]
    hints['mcp'] += re.findall(r'\bmcp__([A-Za-z0-9_-]{1,32}?)__[\w-]+', text)[:32]
    return dict(name=clean(name, 128), description=clean(description),
                version=clean(info.get('version') or meta.get('version'), 60),
                hints=hints, content_sha=hashlib.sha256(raw).hexdigest())


class AddonBroker:
    def __init__(self, bridge, data=None):
        from bluebean_paths import DATA_ROOT
        self.data = Path(data or DATA_ROOT).resolve()
        self.base = self.data / 'Addons'
        self.live = self.data / 'DSH' / 'skills'
        self.disabled = self.base / 'DisabledSkills'
        self.trash = self.base / 'RemovedSkills'
        self.bridge = bridge
        self.lock = threading.RLock()
        self.icons = {}
        self.skill_cache = {}

    def _folder(self, folder, create=False):
        require(folder.is_relative_to(self.data))
        parent = self.data
        for name in folder.relative_to(self.data).parts:
            path = parent / name
            if not path.exists() and not path.is_symlink():
                if not create:
                    return False
                path.mkdir(exist_ok=True)
            inside(path, parent)
            require(path.is_dir())
            parent = path
        return True

    def _skill_rows(self, fresh=False):
        rows, targets, cache = [], {}, {}
        unreadable = 0
        for folder in (self.live, self.disabled):
            if not self._folder(folder):
                continue
            for child in sorted(folder.iterdir(), key=lambda item: item.name.casefold()):
                if child.name == '.system':
                    continue
                try:
                    if not normal_path(child):
                        unreadable += 1
                        continue
                    file = child / 'SKILL.md' if child.is_dir() else child
                    if file.suffix != '.md' or not file.is_file():
                        continue
                    inside(child, folder)
                    if not normal_path(file):
                        unreadable += 1
                        continue
                    info = file.stat()
                    stat_key = (file, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino)
                    item = self.skill_cache.get(stat_key) if not fresh else None
                    if item is None:
                        item = skill_info(file)
                    if not item:
                        unreadable += 1
                        continue
                    cache[stat_key] = item
                    key = 'skill:local:' + digest(child.name.casefold())[:32]
                    if key in targets:
                        # Same name was installed externally while a copy was disabled.
                        key += ':conflict'
                    revision = digest([key, folder.name, child.name, item['content_sha'], info.st_mtime_ns])
                    enabled = folder == self.live
                    targets[key] = child
                    rows.append({k: v for k, v in item.items() if k != 'content_sha'} | dict(
                        key=key, kind='skill', source='local', revision=revision,
                        enabled=enabled, can_enable=not enabled, can_disable=enabled,
                        can_uninstall=True, status='enabled' if enabled else 'disabled'))
                except (OSError, ValueError, RecursionError, AddonError):
                    unreadable += 1
        self.skill_cache = cache
        duplicates = set()
        for row in rows:
            if row['enabled']:
                duplicates.add(row['name'])
        for row in rows:
            if not row['enabled'] and (row['name'] in duplicates or row['key'].endswith(':conflict')):
                row.update(can_enable=False, reason='有同名技能正在使用，请先处理同名项。')
        return rows, targets, unreadable

    def _move_skill(self, payload):
        rows, targets, _ = self._skill_rows(True)
        key, op = payload.get('key'), payload.get('op')
        row = next((item for item in rows if item['key'] == key), None)
        require(row and row['revision'] == payload.get('revision'), '技能内容已变化，请刷新后重新确认。', 'STALE')
        require(op in ('enable', 'disable', 'uninstall') and row.get('can_' + op), '当前状态无法完成此操作。')
        source = targets[key]
        if op == 'uninstall':
            self._folder(self.trash, True)
            target = self.trash / (time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:12])
            target.mkdir()
            inside(target, self.trash)
        else:
            target = self.live if op == 'enable' else self.disabled
            self._folder(target, True)
        dest = target / source.name
        require(not dest.exists() and not dest.is_symlink(), '目标位置已有同名文件，原文件未更改。', 'STALE')
        inside(source, source.parent)
        source.rename(dest)  # Windows refuses an existing destination.
        self.skill_cache.clear()
        if not dest.exists() or source.exists():
            raise AddonError('移动结果需要核实，请刷新列表。', 'CHECK_STATE', uncertain=True)
        return {'ok': True}

    def _removed(self, lookup=None):
        # Use opaque keys, never accept a file name from the browser.
        rows, targets = [], {}
        if not self._folder(self.trash):
            return rows, targets
        for batch in sorted(self.trash.iterdir(), reverse=True):
            if not re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{12}', batch.name):
                continue
            try:
                inside(batch, self.trash)
                if not batch.is_dir():
                    continue
                children = list(batch.iterdir())
                if len(children) != 1:
                    continue
                child = children[0]
                inside(child, batch)
                file = child / 'SKILL.md' if child.is_dir() else child
                if file.suffix != '.md':
                    continue
                key = 'removed:' + digest([batch.name, child.name])[:32]
                if lookup and key != lookup:
                    continue
                skill = skill_info(file)
                if not skill:
                    continue
                revision = digest([key, skill['content_sha'], file.stat().st_mtime_ns])
                rows.append(dict(key=key, revision=revision, name=skill['name'], version=skill['version'],
                                 removed=time.strftime('%Y-%m-%d %H:%M', time.strptime(batch.name[:15], '%Y%m%d-%H%M%S'))))
                targets[key] = child
            except (OSError, ValueError, RecursionError, AddonError):
                continue
        return rows, targets

    def _restore(self, payload):
        key = payload.get('key')
        require(isinstance(key, str) and re.fullmatch('removed:[a-f0-9]{32}', key))
        rows, targets = self._removed(key)
        require(rows and rows[0]['revision'] == payload.get('revision'), '此技能副本已变化或已恢复。', 'STALE')
        child = targets[key]
        require(not any(item['name'] == rows[0]['name'] for item in self._skill_rows(True)[0]),
                '已有同名技能，已保留原副本。')
        self._folder(self.disabled, True)
        dest = self.disabled / child.name
        live = self.live / child.name
        require(not any(path.exists() or path.is_symlink() for path in (dest, live)), '目标已存在，未覆盖原文件。')
        inside(child, child.parent)
        child.rename(dest)
        try:
            child.parent.rmdir()  # Only the empty, single-item removal folder.
        except OSError:
            pass
        self.skill_cache.clear()
        return {'ok': True}

    def _prepare(self, payload):
        path = local_package(payload.get('path'))
        kind = payload.get('kind')
        if kind == 'skill':
            info = skill_info(path / 'SKILL.md')
            require(info and info['name'] == path.name, '请选取以技能名称命名、含有效 SKILL.md 的文件夹。')
            require(not path.is_relative_to(self.data) and not self.data.is_relative_to(path),
                    '不能从当前蓝豆资料目录内重复导入。')
            require(not any(row['name'] == info['name'] for row in self._skill_rows()[0]),
                    '技能已存在，请在列表中管理原技能。')
            preview = {k: info[k] for k in ('name', 'version', 'description')}
        elif kind == 'browser':
            manifest = path / 'manifest.json'
            require(manifest.is_file() and normal_path(manifest) and manifest.stat().st_size <= 2**20,
                    '请选择包含 manifest.json 的已解压扩展目录。')
            try:
                info = json.loads(manifest.read_text(encoding='utf-8-sig'))
            except (ValueError, RecursionError):
                raise AddonError('无法解析扩展的 manifest.json。') from None
            require(isinstance(info, dict) and info.get('manifest_version') == 3 and not
                    any(k in info for k in ('app', 'theme', 'shared_module')) and
                    all(isinstance(info.get(k), str) and info[k].strip() for k in ('name', 'version')),
                    '请选择具有名称和版本号的 Manifest V3 浏览器扩展。')
            scopes = []
            for k in ('permissions', 'host_permissions', 'optional_permissions', 'optional_host_permissions'):
                require(isinstance(info.get(k, []), list), '扩展权限清单格式有误。')
                scopes.extend(info.get(k, []))
            scripts = info.get('content_scripts', [])
            require(isinstance(scripts, list))
            for script in scripts:
                require(isinstance(script, dict) and isinstance(script.get('matches', []), list))
                scopes.extend(script.get('matches', []))
            require(all(isinstance(value, str) for value in scopes), '扩展权限清单格式有误。')
            permissions = sorted(set(clean(value, 250) for value in scopes))
            preview = dict(name=clean(info['name'], 128), version=clean(info['version'], 60),
                           description=clean(info.get('description')),
                           permissions=permissions[:40], permission_count=len(permissions))
            require('key' not in info or (isinstance(info['key'], str) and 0 < len(info['key']) < 16384),
                    '扩展清单的公钥格式不正确。')
        else:
            raise AddonError('不支持的安装类型。')
        revision = digest([str(path), kind, preview, package_revision(path, extension=kind == 'browser')])
        return path, info, preview, revision


    def _install(self, payload):
        path, info, preview, revision = self._prepare(payload)
        require(revision == payload.get('revision'), '安装文件已改变，请重新检查再确认。', 'STALE')
        if payload['kind'] == 'browser':
            return self._native({'action': 'install', 'path': str(path), 'manifest_key': info.get('key', '')})
        self._folder(self.live, True)
        self._folder(self.base, True)
        dest = self.live / info['name']
        require(not dest.exists() and not dest.is_symlink(), '该目录已存在，未覆盖原文件。')
        temporary = self.base / ('Import-' + uuid.uuid4().hex)
        try:
            shutil.copytree(path, temporary, symlinks=True)
            inside(temporary, self.base)
            require(digest([str(path), 'skill', preview, package_revision(temporary)]) == revision, '安装文件已改变，请重新检查再确认。', 'STALE')
            temporary.rename(dest)
        finally:
            if temporary.exists() and normal_path(temporary):
                shutil.rmtree(temporary, ignore_errors=True)
        self.skill_cache.clear()
        return {'ok': True, 'name': preview['name']}

    @staticmethod
    def _pairs(values):
        require(isinstance(values, list) and len(values) <= 2048)
        pairs = set()
        for pair in values:
            require(isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1] and
                    all(isinstance(item, str) and PAIR_KEY.fullmatch(item) for item in pair))
            pairs.add(tuple(sorted(pair)))
        return [list(pair) for pair in sorted(pairs)]

    def _links(self, update=None):
        path = self.base / 'links.json'
        pairs = []
        if self._folder(self.base) and (path.exists() or path.is_symlink()):
            inside(path, self.base)
            require(path.is_file() and path.stat().st_size <= 1024 * 1024)
            state = json.loads(path.read_text(encoding='utf-8'))
            require(isinstance(state, dict) and state.get('format') == 1)
            pairs = self._pairs(state.get('pairs'))
        if update is not None:
            require(update.get('revision') == digest(pairs), '关联关系已经改变，请刷新后重试。', 'STALE')
            pairs = self._pairs(update.get('pairs'))
            self._folder(self.base, True)
            atomic_json(path, {'format': 1, 'pairs': pairs})
        return {'pairs': pairs, 'links_revision': digest(pairs)}

    def _native(self, control):
        action = control['action']
        reading = action in ('list', 'icon')
        try:
            reply = self.bridge.backend._kernel_request(
                {'extensions': control}, timeout=35 if action == 'install' else 6 if reading else 12)
        except (OSError, ValueError, RuntimeError):
            raise AddonError('暂时无法联系浏览器，请检查浏览器是否正在运行。' if reading else
                             '未收到浏览器的完整回执，操作可能已生效，请先刷新核实。',
                             'DISCONNECTED', uncertain=not reading) from None
        require(isinstance(reply, dict) and reply.get('extensions_version') == 1,
                '浏览器内核尚未就绪或版本不匹配。', 'UNAVAILABLE')
        if not reply.get('ok'):
            error = reply.get('error')
            raise AddonError(ERRORS.get(error, '应用范围或扩展状态已变化，请刷新后检查。'),
                             error if error in ERRORS else 'BROWSER')
        return {k: v for k, v in reply.items() if k in (
            'ok', 'id', 'name', 'version', 'icon', 'developer', 'can_developer',
            'can_install', 'items', 'envs', 'active_env')}

    def _access(self, control, payload):
        # Use the same account binding as the session's ordinary page tools.
        # Do not retarget the request to whichever account another chat opened.
        env_id, session = payload.get('env_id'), payload.get('session_id')
        require(isinstance(env_id, str) and env_id and isinstance(session, str) and session)
        lock = getattr(self.bridge, 'execution_lock', None)
        require(lock is None or lock.acquire(False), '浏览器正在执行其他任务，请稍后重试。', 'BUSY')
        try:
            try:
                scopes = self.bridge.browser_scopes
                if env_id not in scopes.get(session)['env_ids']:
                    raise PermissionError
                effective = self.bridge._session_environment(session, env_id)
            except Exception:
                raise AddonError('当前会话未获授权或所选账号已变化，请重新选择环境和账号。', 'DENIED') from None
            if control['action'] == 'popup':
                return self._native({**control, 'env_id': effective})
            # No arbitrary navigation and no automated acceptance of a store prompt.
            suffix = 'detail/' + control['id'] if control.get('id') else 'category/extensions'
            address = 'https://chromewebstore.google.com/' + suffix
            try:
                manager = self.bridge.env_management
                with manager.lock:
                    if self.bridge._session_environment(session, env_id) != effective:
                        raise PermissionError
                    result = manager._send({'command': 'newtab', 'env_id': effective, 'url': address})
            except Exception:
                raise AddonError('没有收到商店页面的打开结果，请先核对标签页。', 'CHECK_STATE', uncertain=True) from None
            require(result.get('ok'), '创建商店标签页失败，请检查授权环境是否已经通过启动检测。')
            return {'ok': True, 'message': '已打开官方商店，请在商店页面核对并确认安装。'}
        finally:
            if lock is not None:
                lock.release()

    def _browser(self, payload):
        action, item_id = payload.get('action'), payload.get('id')
        require(action in ('list', 'icon', 'manager', 'details', 'options', 'popup', 'store', 'scope',
                           'developer', 'enable', 'disable', 'uninstall'))
        control = {'action': action}
        if action == 'developer':
            for key in ('enabled', 'previous'):
                require(isinstance(payload.get(key), bool))
                control[key] = payload[key]
        elif action not in ('list', 'manager') and not (action == 'store' and item_id is None):
            require(isinstance(item_id, str) and ID.fullmatch(item_id))
            control['id'] = item_id
        if action in ('enable', 'disable', 'uninstall', 'scope'):
            previous = payload.get('previous')
            require(isinstance(previous, dict) and previous.get('id') == item_id)
            control['previous'] = previous
        if action == 'scope':
            require('env_ids' in payload)
            ids = payload['env_ids']
            require(ids is None or (isinstance(ids, list) and 0 < len(ids) <= 4096 and
                    all(isinstance(i, str) and 0 < len(i) <= 512 for i in ids) and len(ids) == len(set(ids))))
            control['env_ids'] = ids
        if action in ('popup', 'store'):
            return self._access(control, payload)
        if action == 'icon':
            with self.lock:
                cached = self.icons.get(item_id)
                if cached and cached[0] == payload.get('updated') and time.monotonic() < cached[1]:
                    return {'ok': True, 'icon': cached[2]}
        result = self._native(control)
        with self.lock:
            if action == 'icon':
                if len(self.icons) >= 256:
                    self.icons.pop(next(iter(self.icons)))
                self.icons[item_id] = (payload.get('updated'), time.monotonic() + 60, result.get('icon', ''))
            elif action == 'uninstall':
                self.icons.pop(item_id, None)
        return result

    def dispatch(self, payload):
        writing = False
        try:
            require(isinstance(payload, dict))
            op = payload.get('op')
            if op == 'browser':
                writing = payload.get('action') not in ('list', 'icon')
                return self._browser(payload)
            with self.lock:
                if op == 'inventory':
                    rows, _, unreadable = self._skill_rows()
                    try:
                        links = self._links()
                    except (ValueError, OSError, AddonError):
                        links = {'pairs': [], 'links_revision': None,
                                 'links_error': '本机关联记录无法读取，已保留原文件。'}
                    return {'ok': True, 'items': rows, 'unreadable': unreadable, **links}
                if op == 'removed':
                    return {'ok': True, 'items': self._removed()[0]}
                if op == 'prepare-install':
                    _, _, preview, revision = self._prepare(payload)
                    return {'ok': True, 'preview': preview, 'revision': revision}
                writing = True
                if op == 'restore':
                    return self._restore(payload)
                if op == 'install':
                    return self._install(payload)
                if op == 'links':
                    return {'ok': True, **self._links(payload)}
                if op == 'skill':
                    return self._move_skill({**payload, 'op': payload.get('action')})
                raise AddonError('未知的插件操作。')
        except AddonError as exc:
            return {'ok': False, 'error': str(exc), 'error_code': exc.code, 'outcome_unknown': exc.uncertain}
        except (OSError, ValueError, TypeError, RecursionError):
            return {'ok': False, 'error_code': 'LOCAL_IO', 'outcome_unknown': writing,
                    'error': '无法读取或更新本机插件文件，请检查文件格式、占用和权限后刷新核实。'}
