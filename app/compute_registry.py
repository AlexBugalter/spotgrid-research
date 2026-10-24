"""Private-LAN compute node registry. Browser-facing values never include secrets."""
import ipaddress
import json
import os
import queue
from pathlib import Path
import re
import socket
import threading
from urllib.parse import urlsplit
import uuid

_PRIVATE = tuple(ipaddress.ip_network(n) for n in
                 ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '127.0.0.0/8', '::1/128', 'fc00::/7'))
_LOCK = threading.RLock()


def allowed_address(address):
    address = ipaddress.ip_address(address)
    return any(address.version == network.version and address in network for network in _PRIVATE)


def endpoint(url, timeout=2):
    """Validate and resolve every connection; callers connect to this exact IP."""
    if not isinstance(url, str):
        raise ValueError('Node URL must be text')
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('Expected HTTP(S) node URL without credentials')
    if parsed.path not in ('', '/') or parsed.query or parsed.fragment:
        raise ValueError('Node URL must not contain a path, query or fragment')
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    try:
        addresses = [str(ipaddress.ip_address(parsed.hostname))]
    except ValueError:
        outcome = queue.Queue(maxsize=1)
        def resolve():
            try:
                outcome.put(socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM))
            except OSError as exc:
                outcome.put(exc)
        thread = threading.Thread(target=resolve, daemon=True)
        thread.start()
        try:
            result = outcome.get(timeout=max(.001, timeout))
        except queue.Empty:
            raise TimeoutError('Node DNS resolution exceeded deadline')
        if isinstance(result, OSError):
            raise result
        addresses = list(dict.fromkeys(info[4][0] for info in result))
    if not addresses or not all(allowed_address(a) for a in addresses):
        raise ValueError('Only private LAN and loopback node addresses are allowed')
    if parsed.scheme == 'http' and not all(ipaddress.ip_address(a).is_loopback for a in addresses):
        raise ValueError('HTTPS is mandatory outside loopback')
    return parsed, port, addresses[0]


def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('x', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class Registry:
    def __init__(self, root=None):
        self.root = Path(root) if root is not None else Path(__file__).resolve().parents[1]/'data'/'compute'
        self.path = self.root/'nodes.json'
        self.root.mkdir(parents=True, exist_ok=True)

    def _read(self):
        if not self.path.exists():
            return []
        with self.path.open(encoding='utf-8') as stream:
            return json.load(stream)

    @staticmethod
    def _safe(node):
        return {k:v for k,v in node.items() if k != 'token'}

    def list(self):
        with _LOCK:
            return [self._safe(n) for n in self._read()]

    def enabled_nodes(self):
        with _LOCK:
            return [dict(n) for n in self._read() if n['enabled']]

    @staticmethod
    def _validated(data, previous=None):
        node = dict(previous or {})
        for key in ('name', 'url', 'token', 'cert_sha256', 'enabled', 'slots'):
            if key in data:
                if key == 'token' and not data[key] and previous:
                    continue  # Blank edit preserves the stored connection secret.
                node[key] = data[key]
        node.setdefault('name', 'LAN node')
        node.setdefault('enabled', True)
        node.setdefault('slots', 1)
        node.setdefault('cert_sha256', '')
        if not isinstance(node['name'], str) or not 1 <= len(node['name'].strip()) <= 100:
            raise ValueError('Node name must contain 1..100 characters')
        try:
            endpoint(node.get('url'))
        except OSError as exc:
            raise ValueError('Node address resolution failed') from exc
        node['url'] = node['url'].rstrip('/')
        if not isinstance(node.get('token'), str) or not 16 <= len(node['token']) <= 512 or '\r' in node['token'] or '\n' in node['token']:
            raise ValueError('Connection secret must contain 16..512 characters')
        if type(node['slots']) is not int or not 1 <= node['slots'] <= 61:
            raise ValueError('Slots must be an integer from 1 to 61')
        if type(node['enabled']) is not bool:
            raise ValueError('Enabled must be boolean')
        pin = str(node['cert_sha256']).replace(':', '').lower()
        if pin and not re.fullmatch('[0-9a-f]{64}', pin):
            raise ValueError('Certificate SHA-256 must contain 64 hexadecimal digits')
        node['cert_sha256'] = pin
        return node

    def add(self, data):
        with _LOCK:
            nodes = self._read()
            if len(nodes) >= 64:
                raise ValueError('At most 64 remote nodes are supported')
            node = self._validated(data)
            node.update(id=uuid.uuid4().hex, status='unknown', connected=False)
            nodes.append(node)
            atomic_json(self.path, nodes)
            return self._safe(node)

    def update(self, node_id, data):
        with _LOCK:
            nodes = self._read()
            for i, previous in enumerate(nodes):
                if previous['id'] == node_id:
                    node = self._validated(data, previous)
                    if any(node.get(k) != previous.get(k) for k in ('url','token','cert_sha256')):
                        node.update(status='unknown', connected=False)
                    nodes[i] = node
                    atomic_json(self.path, nodes)
                    return self._safe(node)
            raise ValueError('Unknown compute node')

    def delete(self, node_id):
        with _LOCK:
            nodes = self._read()
            remaining = [n for n in nodes if n['id'] != node_id]
            if len(nodes) == len(remaining):
                raise ValueError('Unknown compute node')
            atomic_json(self.path, remaining)
            return {'deleted': node_id}

    def probe(self, node_id):
        import time
        from .remote_execution import Client
        from .compute_agent import engine_fingerprint, PROTOCOL
        with _LOCK:
            nodes = self._read()
            node = next((n for n in nodes if n['id'] == node_id), None)
            if node is None:
                raise ValueError('Unknown compute node')
            started = time.monotonic()
            try:
                status = Client(node).request('GET', '/v1/status')
                compatible = status.get('protocol') == PROTOCOL and status.get('engine') == engine_fingerprint()
                node.update(status=('busy' if status.get('active_attempt') else 'online') if compatible else 'incompatible', connected=True,
                            completed=status.get('completed', 0), active_attempt=status.get('active_attempt'),
                            capacity=status.get('capacity'), engine=status.get('engine'),
                            version=status.get('protocol'), latency_ms=round((time.monotonic()-started)*1000, 1),
                            workers=status.get('workers', []), error=None)
            except (OSError, ValueError, RuntimeError):
                # Do not persist exception bodies from an untrusted node or leak auth headers.
                node.update(status='offline', connected=False, error='Connection or protocol check failed')
            atomic_json(self.path, nodes)
            return self._safe(node)
