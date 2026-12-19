"""Import proxy nodes without running subscription-provided configuration."""
from __future__ import annotations

import base64
import binascii
from collections import Counter
import gzip
import hashlib
import http.client
import io
import ipaddress
import json
import re
import secrets
import socket
import ssl
import time
import zlib
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

from _runtime_state import atomic_json, startup_lock
from local_account_vault import _dpapi

MAX_BYTES = 2 * 1024 * 1024
MAX_NODES = 1500
MAX_PROVIDERS = 8
PROTOCOLS = {'ss', 'ssr', 'vmess', 'vless', 'trojan', 'socks5', 'http', 'https'}
SHARE_TYPES = {'ss', 'ssr', 'vmess', 'vless', 'trojan'}
COMMON = {'server', 'port', 'tls', 'servername', 'sni', 'alpn', 'client-fingerprint',
          'network', 'ws-opts', 'grpc-opts', 'h2-opts', 'http-opts', 'xhttp-opts',
          'reality-opts', 'skip-cert-verify'}
PROTOCOL_FIELDS = {
    'ss': {'cipher', 'password'},
    'ssr': {'cipher', 'password', 'protocol', 'protocol-param', 'obfs', 'obfs-param'},
    'vmess': {'uuid', 'alterId', 'cipher', 'packet-encoding', 'global-padding', 'authenticated-length'},
    'vless': {'uuid', 'flow', 'encryption', 'packet-encoding'},
    'trojan': {'password'},
    'socks5': {'username', 'password'},
    'http': {'username', 'password'},
}
OPTION_FIELDS = {
    'ws-opts': {'path', 'headers', 'max-early-data', 'early-data-header-name', 'v2ray-http-upgrade'},
    'grpc-opts': {'grpc-service-name'},
    'h2-opts': {'host', 'path'},
    'http-opts': {'host', 'path', 'method', 'headers'},
    'xhttp-opts': {'path', 'host', 'mode'},
    'reality-opts': {'public-key', 'short-id'},
}


class NodeImportError(ValueError):
    pass


def bounded_text(value, limit=2048):
    if not isinstance(value, str) or not value or len(value) > limit or any(c in value for c in '\r\n\x00'):
        raise NodeImportError('节点字段为空或格式无效')
    return value


def hostname(value):
    value = bounded_text(value, 253).strip('[]')
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        host = value.encode('idna').decode('ascii').lower().rstrip('.')
        if not host or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                           for label in host.split('.')):
            raise NodeImportError('节点主机名无效')
        return host


def base64_bytes(value):
    text = ''.join(value.split())
    return base64.b64decode(text + '=' * (-len(text) % 4), altchars=b'-_', validate=True)


def canonical_node(raw):
    protocol = raw.get('type')
    if not isinstance(protocol, str) or protocol not in PROTOCOLS:
        raise NodeImportError('节点协议暂不支持')
    kind = 'http' if protocol == 'https' else protocol
    if any(raw.get(key) for key in ('dialer-proxy', 'plugin', 'plugin-opts', 'ech-opts',
                                    'shadow-tls', 'smux', 'multiplex', 'certificate', 'private-key',
                                    'ip-version', 'headers')):
        raise NodeImportError('节点依赖暂不支持的扩展参数')
    node = {k: value for k, value in raw.items() if k in COMMON | PROTOCOL_FIELDS[kind]}
    node.update(type=kind, server=hostname(raw.get('server')), port=int(raw.get('port', 0)))
    if isinstance(raw.get('port'), bool) or not 1 <= node['port'] <= 65535:
        raise NodeImportError('节点端口无效')
    if protocol == 'https':
        node['tls'] = True
    if node.get('skip-cert-verify') is True:
        raise NodeImportError('该节点要求跳过证书验证')
    node.pop('skip-cert-verify', None)
    for field in ('tls', 'global-padding', 'authenticated-length'):
        if field in node and not isinstance(node[field], bool):
            raise NodeImportError('节点开关参数无效')
    for field in ('sni', 'servername', 'client-fingerprint', 'flow', 'encryption', 'packet-encoding'):
        if field in node and node[field] not in ('', None):
            bounded_text(node[field], 512)
    if node.get('network') not in (None, '', 'tcp', 'ws', 'grpc', 'http', 'h2', 'xhttp'):
        raise NodeImportError('节点传输方式暂不支持')
    for key, allowed in OPTION_FIELDS.items():
        if key in node and (not isinstance(node[key], dict) or set(node[key]) - allowed):
            raise NodeImportError('节点传输扩展暂不支持')
    if kind in ('vmess', 'vless'):
        from uuid import UUID
        node['uuid'] = str(UUID(str(raw.get('uuid'))))
    if kind == 'vmess':
        node['alterId'] = int(raw.get('alterId', 0))
        node['cipher'] = bounded_text(raw.get('cipher', 'auto'), 80)
    if kind in ('ss', 'ssr', 'trojan'):
        node['password'] = bounded_text(raw.get('password'))
    if kind in ('ss', 'ssr'):
        node['cipher'] = bounded_text(raw.get('cipher'), 80)
    if kind == 'ssr':
        node['protocol'] = bounded_text(raw.get('protocol'), 80)
        node['obfs'] = bounded_text(raw.get('obfs'), 80)
        for field in ('protocol-param', 'obfs-param'):
            if field in node and node[field] != '':
                bounded_text(node[field])
    if kind in ('socks5', 'http'):
        for field in ('username', 'password'):
            if field in node and node[field]:
                bounded_text(node[field])
    # Validate the data-only shape of nested transport options before serialization.
    def check(value, depth=0):
        if depth > 5:
            raise NodeImportError('节点参数嵌套过深')
        if isinstance(value, dict):
            for key, item in value.items():
                bounded_text(key, 120)
                check(item, depth + 1)
        elif isinstance(value, list):
            for item in value:
                check(item, depth + 1)
        elif isinstance(value, str):
            if value:
                bounded_text(value, 4096)
        elif value is not None and not isinstance(value, (bool, int)):
            raise NodeImportError('节点参数格式无效')
    check(node)
    if len(json.dumps(node, ensure_ascii=False)) > 16384:
        raise NodeImportError('节点参数过长')
    name = raw.get('name') or '%s %s' % (protocol, node['server'])
    return bounded_text(name, 150), node


def share_node(line):
    protocol, value = line.split('://', 1)
    if protocol not in SHARE_TYPES:
        raise NodeImportError('分享链接协议暂不支持')
    if protocol == 'ssr':
        target, _, options = base64_bytes(value).decode('utf-8').partition('/?')
        server, port, auth, cipher, obfs, password = target.rsplit(':', 5)
        fields = parse_qs(options, keep_blank_values=True, max_num_fields=12)
        if set(fields) - {'remarks', 'group', 'obfsparam', 'protoparam'} or any(len(v) != 1 for v in fields.values()):
            raise NodeImportError('ShadowsocksR 分享链接包含不支持的参数')
        raw = {'type': 'ssr', 'server': server, 'port': port, 'protocol': auth, 'cipher': cipher,
               'obfs': obfs, 'password': base64_bytes(password).decode('utf-8')}
        for key, field in (('remarks', 'name'), ('obfsparam', 'obfs-param'), ('protoparam', 'protocol-param')):
            if key in fields:
                raw[field] = base64_bytes(fields[key][0]).decode('utf-8')
        return canonical_node(raw)
    if protocol == 'vmess':
        doc = json.loads(base64_bytes(value))
        if not isinstance(doc, dict):
            raise NodeImportError('VMess 分享链接内容无效')
        if doc.get('type') not in (None, '', 'none'):
            raise NodeImportError('VMess 传输变体暂不支持')
        raw = {'type': protocol, 'name': doc.get('ps'), 'server': doc.get('add'), 'port': doc.get('port'),
               'uuid': doc.get('id'), 'alterId': doc.get('aid') or 0, 'cipher': doc.get('scy') or 'auto'}
        security = doc.get('tls')
        if security not in (None, '', 'none', 'tls'):
            raise NodeImportError('VMess 安全参数暂不支持')
        query = {'type': doc.get('net'), 'security': security, 'sni': doc.get('sni'),
                 'fp': doc.get('fp'), 'alpn': doc.get('alpn'), 'host': doc.get('host'),
                 'path': doc.get('path'), 'serviceName': doc.get('path')}
    else:
        if protocol == 'ss':
            target, marker, label = value.partition('#')
            if '?' in target:
                target, options = target.split('?', 1)
                if options:
                    raise NodeImportError('Shadowsocks 插件暂不支持')
            if '@' not in target:
                target = base64_bytes(target).decode('utf-8')
            auth, endpoint = target.rsplit('@', 1)
            auth = unquote(auth)
            if ':' not in auth:
                auth = base64_bytes(auth).decode('utf-8')
            cipher, password = auth.split(':', 1)
            address = urlsplit('ss://' + endpoint)
            return canonical_node({'type': 'ss', 'server': address.hostname, 'port': address.port,
                                   'cipher': cipher, 'password': password, 'name': unquote(label)})
        address = urlsplit(line)
        fields = parse_qs(address.query, keep_blank_values=True, max_num_fields=40)
        if any(len(values) != 1 for values in fields.values()):
            raise NodeImportError('分享链接参数重复')
        query = {key: values[0] for key, values in fields.items()}
        allowed = {'type', 'security', 'sni', 'fp', 'alpn', 'host', 'path', 'serviceName',
                   'pbk', 'sid', 'spx', 'flow', 'encryption', 'headerType', 'mode', 'packetEncoding',
                   'allowInsecure', 'insecure'}
        if set(query) - allowed or query.get('headerType') not in (None, '', 'none'):
            raise NodeImportError('分享链接含暂不支持的扩展参数')
        if query.get('allowInsecure') in ('1', 'true') or query.get('insecure') in ('1', 'true'):
            raise NodeImportError('该节点要求跳过证书验证')
        if address.password is not None or address.path not in ('', '/'):
            raise NodeImportError('分享链接地址格式无效')
        secret = unquote(address.username or '')
        raw = {'type': protocol, 'server': address.hostname, 'port': address.port,
               'name': unquote(address.fragment), 'uuid' if protocol == 'vless' else 'password': secret}
        for key, target in (('flow', 'flow'), ('encryption', 'encryption'), ('packetEncoding', 'packet-encoding')):
            if query.get(key) and protocol == 'vless':
                raw[target] = query[key]
    transport = query.get('type') or 'tcp'
    raw['network'] = 'tcp' if transport == 'raw' else transport
    security = query.get('security') or ('tls' if protocol == 'trojan' else 'none')
    if security not in ('none', 'tls', 'reality') or (protocol == 'trojan' and security == 'none'):
        raise NodeImportError('节点安全参数暂不支持')
    if security in ('tls', 'reality'):
        raw['tls'] = True
        if query.get('sni'):
            raw['sni' if protocol == 'trojan' else 'servername'] = query['sni']
        if query.get('fp'):
            raw['client-fingerprint'] = query['fp']
        if query.get('alpn'):
            raw['alpn'] = query['alpn'].split(',')
    if security == 'reality':
        if query.get('spx') not in (None, '', '/'):
            raise NodeImportError('该 Reality 节点需要暂不支持的参数')
        raw['reality-opts'] = {'public-key': bounded_text(query.get('pbk')), 'short-id': query.get('sid', '')}
    if transport == 'ws':
        raw['ws-opts'] = {'path': query.get('path') or '/'}
        if query.get('host'):
            raw['ws-opts']['headers'] = {'Host': query['host']}
    elif transport == 'grpc':
        if query.get('mode') not in (None, '', 'gun'):
            raise NodeImportError('gRPC 传输模式暂不支持')
        if query.get('serviceName'):
            raw['grpc-opts'] = {'grpc-service-name': query['serviceName'].lstrip('/')}
    elif transport in ('h2', 'http', 'xhttp'):
        options = {key: query[key] for key in ('host', 'path') if query.get(key)}
        if transport in ('h2', 'http') and options.get('host'):
            options['host'] = options['host'].split(',')
        if transport == 'http' and options.get('path'):
            options['path'] = [options['path']]
        if transport == 'xhttp' and query.get('mode'):
            options['mode'] = query['mode']
        raw[transport + '-opts'] = options
    return canonical_node(raw)


def parse_document(text):
    if not isinstance(text, str) or len(text.encode('utf-8')) > MAX_BYTES:
        raise NodeImportError('订阅或文件超过 2 MB')
    text = text.lstrip('\ufeff').strip()
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith('#')]
    if not lines:
        raise NodeImportError('订阅或文件为空')
    if not any(re.match(r'^[a-z][\w+.-]*://', line, re.I) for line in lines):
        try:
            decoded = base64_bytes(text).decode('utf-8-sig')
        except (UnicodeError, ValueError):
            decoded = ''
        if any(re.match(r'^[a-z][\w+.-]*://', line, re.I) for line in decoded.splitlines()):
            lines = [line.strip() for line in decoded.splitlines() if line.strip()]
    providers = {}
    if any(re.match(r'^[a-z][\w+.-]*://', line, re.I) for line in lines):
        entries, parser = lines, share_node
    else:
        try:
            import yaml
        except ImportError:
            raise NodeImportError('缺少 YAML 解析组件 PyYAML') from None
        try:
            # Subscription documents are data. Reject aliases to bound parsing and traversal.
            if any(isinstance(token, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken,
                                      yaml.tokens.TagToken)) for token in yaml.scan(text)):
                raise NodeImportError('订阅包含暂不支持的 YAML 锚点、别名或标签')
            doc = yaml.safe_load(text)
        except (yaml.YAMLError, RecursionError):
            raise NodeImportError('无法读取 Clash YAML 或分享链接列表') from None
        if isinstance(doc, list):
            entries = doc
        elif isinstance(doc, dict):
            entries = doc.get('proxies', [])
            providers = doc.get('proxy-providers', {})
        else:
            raise NodeImportError('无法识别节点列表')
        if not isinstance(entries, list) or not isinstance(providers, dict):
            raise NodeImportError('Clash 节点或 Provider 格式无效')
        parser = canonical_node

    nodes = []
    rejected = Counter()
    for index, candidate in enumerate(entries[:MAX_NODES], 1):
        try:
            if parser is canonical_node and not isinstance(candidate, dict):
                raise NodeImportError('节点记录格式无效')
            nodes.append(parser(candidate))
        except NodeImportError as exc:
            rejected[str(exc)] += 1
        except (ValueError, TypeError, OverflowError, UnicodeError, binascii.Error):
            rejected['节点字段或分享链接无效'] += 1
    if len(entries) > MAX_NODES:
        rejected['超过单次导入节点数量限制'] += len(entries) - MAX_NODES
    remote = []
    for provider in list(providers.values())[:MAX_PROVIDERS]:
        if not isinstance(provider, dict):
            rejected['Provider 格式无效'] += 1
        elif provider.get('type') == 'inline' and isinstance(provider.get('payload'), list):
            for item in provider['payload'][:MAX_NODES]:
                if len(nodes) >= MAX_NODES:
                    break
                try:
                    nodes.append(canonical_node(item))
                except (AttributeError, ValueError, TypeError, OverflowError):
                    rejected['内置 Provider 存在不兼容节点'] += 1
        elif provider.get('type') == 'http' and isinstance(provider.get('url'), str):
            try:
                remote.append(subscription_url(provider['url']))
            except NodeImportError:
                rejected['远程 Provider 地址无效'] += 1
        else:
            rejected['Provider 类型暂不支持'] += 1
    if len(providers) > MAX_PROVIDERS:
        rejected['超过单次导入 Provider 数量限制'] += len(providers) - MAX_PROVIDERS
    return nodes, remote, rejected


def subscription_url(value):
    value = bounded_text(value.strip() if isinstance(value, str) else value, 4096)
    try:
        url = urlsplit(value)
        if url.scheme not in ('http', 'https') or url.username is not None or url.fragment:
            raise ValueError()
        hostname(url.hostname)
        if url.port is not None and not 1 <= url.port <= 65535:
            raise ValueError()
    except (TypeError, ValueError, UnicodeError):
        raise NodeImportError('订阅须使用公开 HTTP 或 HTTPS 地址') from None
    return value


def read_subscription_body(response, deadline):
    encoding = response.getheader('Content-Encoding', 'identity').strip().lower()
    if encoding not in ('identity', 'gzip'):
        raise NodeImportError('订阅服务器返回了暂不支持的压缩格式')
    chunks = bytearray()
    while len(chunks) <= MAX_BYTES and time.monotonic() < deadline:
        piece = response.read1(min(65536, MAX_BYTES + 1 - len(chunks)))
        if not piece:
            if encoding == 'gzip':
                try:
                    with gzip.GzipFile(fileobj=io.BytesIO(chunks)) as stream:
                        chunks = stream.read(MAX_BYTES + 1)
                except (OSError, EOFError, zlib.error):
                    raise NodeImportError('无法解压订阅内容') from None
                if len(chunks) > MAX_BYTES:
                    raise NodeImportError('解压后的订阅超过 2 MB')
            return chunks.decode('utf-8-sig')
        chunks.extend(piece)
    raise NodeImportError('订阅读取超时或超过 2 MB')


def fetch_subscription(value):
    """Fetch with DNS pinning and per-hop validation. Imported YAML cannot access local services."""
    value = subscription_url(value)
    for _ in range(4):
        url = urlsplit(value)
        host = hostname(url.hostname)
        port = url.port or (443 if url.scheme == 'https' else 80)
        try:
            addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            ips = [ipaddress.ip_address(item[4][0]) for item in addresses]
            if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in ips):
                raise NodeImportError('订阅来源禁止访问本机或私有网络')
            connection = (http.client.HTTPSConnection(host, port, timeout=6, context=ssl.create_default_context())
                          if url.scheme == 'https' else http.client.HTTPConnection(host, port, timeout=6))
            def connect(_address, timeout, source_address):
                remaining = sorted(set(ips), key=lambda ip: ip.version)[:4]
                for index, ip in enumerate(remaining):
                    try:
                        return socket.create_connection((str(ip), port), timeout=timeout,
                                                        source_address=source_address)
                    except OSError:
                        if index + 1 == len(remaining):
                            raise
            connection._create_connection = connect
            deadline = time.monotonic() + 12
            try:
                path = url.path or '/'
                if url.query:
                    path += '?' + url.query
                connection.request('GET', path, headers={'User-Agent': 'Mihomo/1.19 (BlueBean)',
                                                         'Accept-Encoding': 'gzip, identity'})
                with connection.getresponse() as response:
                    if response.status in (301, 302, 303, 307, 308) and response.getheader('Location'):
                        target = subscription_url(urljoin(value, response.getheader('Location')))
                        if url.scheme == 'https' and urlsplit(target).scheme != 'https':
                            raise NodeImportError('订阅重定向降级为 HTTP')
                        value = target
                        continue
                    if response.status != 200:
                        raise NodeImportError('订阅服务器返回 HTTP %d' % response.status)
                    return read_subscription_body(response, deadline)
            finally:
                connection.close()
        except (OSError, http.client.HTTPException, UnicodeError):
            raise NodeImportError('无法读取订阅，请检查网络、证书和订阅地址') from None
    raise NodeImportError('订阅重定向次数过多')


def fingerprint(node):
    return hashlib.sha256(json.dumps(node, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


class ProxyNodeLibrary:
    def __init__(self, profile, fetch=fetch_subscription):
        self.path = profile / 'proxy-node-library.dpapi.json'
        self.lock = profile / '.proxy-node-library.lock'
        self.fetch = fetch

    def read(self):
        try:
            if not self.path.exists():
                return {'sources': {}, 'nodes': {}}
            wrapped = json.loads(self.path.read_text(encoding='utf-8'))
            if wrapped['version'] != 1:
                raise NodeImportError('节点库版本不兼容')
            data = json.loads(_dpapi(base64.b64decode(wrapped['ciphertext'], validate=True), protect=False))
            if not all(isinstance(data[key], dict) for key in ('sources', 'nodes')):
                raise ValueError('Invalid node catalogue')
            return data
        except NodeImportError:
            raise
        except (OSError, ValueError, KeyError, TypeError):
            raise NodeImportError('本机节点库暂时不可读') from None

    def write(self, data):
        raw = json.dumps(data, ensure_ascii=False).encode()
        atomic_json(self.path, {'version': 1, 'ciphertext': base64.b64encode(_dpapi(raw, protect=True)).decode()})

    @staticmethod
    def public_node(nid, record):
        return {'id': nid, 'name': record['name'], 'protocol': record['config']['type'],
                'source_id': record['source_id'], 'available': record['available']}

    def catalogue(self, data=None):
        data = self.read() if data is None else data
        return {'sources': [{'id': sid, 'name': src['name'], 'refreshable': bool(src.get('url')),
                             'updated_at': src['updated_at']} for sid, src in data['sources'].items()],
                'nodes': [self.public_node(nid, row) for nid, row in data['nodes'].items() if row['available']]}

    def node(self, nid, allow_unavailable=False):
        record = self.read()['nodes'].get(nid)
        if not record or (not record['available'] and not allow_unavailable):
            raise NodeImportError('所选节点已不可用，请选择可用节点')
        return record

    def import_nodes(self, payload):
        sid = payload.get('source_id')
        if sid:
            source = self.read()['sources'].get(sid)
            if not source or not source.get('url'):
                raise NodeImportError('该来源没有可刷新的订阅地址')
            name, url = source['name'], source['url']
        else:
            name = bounded_text(payload.get('name') or '导入节点', 120)
            url = subscription_url(payload['url']) if payload.get('url') else ''
        text = self.fetch(url) if url else payload.get('text', '')
        rows, providers, rejected = parse_document(text)
        # Compare exact provider URLs internally. The API only exposes origin hostnames.
        providers = list(dict.fromkeys(providers))
        approval = hashlib.sha256(json.dumps(providers).encode()).hexdigest() if providers else ''
        if providers and payload.get('provider_approval') != approval:
            return {'confirm_providers': sorted({urlsplit(item).hostname for item in providers}),
                    'provider_approval': approval, 'local_count': len(rows), 'rejected': dict(rejected)}
        for provider_url in providers:
            try:
                child, nested, failures = parse_document(self.fetch(provider_url))
                rows.extend(child)
                rejected.update(failures)
                if nested:
                    rejected['跳过嵌套远程 Provider'] += len(nested)
            except NodeImportError:
                rejected['远程 Provider 获取失败'] += 1
        if sid and rejected.get('远程 Provider 获取失败'):
            raise NodeImportError('有远程 Provider 刷新失败，已保留上一次结果')
        if not rows:
            reason = next(iter(rejected), '订阅内没有节点')
            raise NodeImportError('没有可用节点。' + reason)
        with startup_lock(self.lock):
            data = self.read()
            if sid and data['sources'].get(sid) != source:
                raise NodeImportError('订阅已在其他窗口更新，请重新刷新')
            sid = sid or secrets.token_hex(16)
            previous = {fingerprint(row['config']): nid for nid, row in data['nodes'].items()
                        if row['source_id'] == sid}
            previous_active = {nid for nid, row in data['nodes'].items()
                               if row['source_id'] == sid and row['available']}
            seen = set()
            imported = []
            for name_of_node, config in rows[:MAX_NODES]:
                digest = fingerprint(config)
                if digest in seen:
                    continue
                seen.add(digest)
                nid = previous.get(digest) or secrets.token_hex(16)
                record = {'name': name_of_node, 'source_id': sid, 'available': True, 'config': config}
                data['nodes'][nid] = record
                imported.append(self.public_node(nid, record))
            removed = previous_active - {item['id'] for item in imported}
            for nid in removed:
                data['nodes'][nid]['available'] = False
            data['sources'][sid] = {'name': name, 'url': url, 'updated_at': time.time()}
            self.write(data)
            return {'source_id': sid, 'imported': imported, 'removed_count': len(removed),
                    'rejected': dict(rejected), **self.catalogue(data)}
