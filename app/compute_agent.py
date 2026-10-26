"""Authenticated fixed-function LAN evaluator, deliberately separate from the UI server."""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import math
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import socket
import ssl
import threading
import time

from .compute_registry import allowed_address, atomic_json
from .execution import LocalPool, MappedBars

PROTOCOL = 1
MAX_JSON = 2 * 1024 * 1024
MAX_SNAPSHOT = 512 * 1024 * 1024
MAX_CACHE = 2 * 1024 * 1024 * 1024
MAX_TASKS = 256
_DIGEST = re.compile(r'^[0-9a-f]{64}$')
_ATTEMPT = re.compile(r'^[a-zA-Z0-9_-]{1,80}$')


def engine_fingerprint():
    """Bind simulation and serialization semantics to exact installed source bytes."""
    digest = hashlib.sha256()
    for filename in ('simulation.py', 'execution.py'):
        digest.update(filename.encode())
        digest.update((Path(__file__).parent/filename).read_bytes())
    return digest.hexdigest()


class ProtocolError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class AgentService:
    def __init__(self, root, token, workers=1):
        if not isinstance(token, str) or not 16 <= len(token) <= 512 or any(c in token for c in '\r\n'):
            raise ValueError('Connection secret must contain 16..512 characters')
        if type(workers) is not int or not 1 <= workers <= 61:
            raise ValueError('Workers must be 1..61')
        self.root = Path(root)
        self.token = token
        self.capacity = workers
        self.engine = engine_fingerprint()
        self.lock = threading.RLock()
        self.upload_lock = threading.Lock()
        self.attempts = {}
        self.events = {}
        self.threads = {}
        self.active = None
        self.closed = False
        self._pool = None
        self._pool_key = None
        self._live_attempt=None
        for folder in ('snapshots', 'attempts'):
            (self.root/folder).mkdir(parents=True, exist_ok=True)
        for path in (self.root/'attempts').glob('*.json'):
            record = json.loads(path.read_text(encoding='utf-8'))
            if record['status'] in ('queued', 'running'):
                record.update(status='interrupted', error='Agent restarted before attempt completed')
                atomic_json(path, record)
            self.attempts[record['attempt']] = record

    def snapshot_path(self, digest):
        if not _DIGEST.fullmatch(digest):
            raise ProtocolError('Invalid snapshot digest')
        return self.root/'snapshots'/(digest+'.bin')

    @contextmanager
    def _upload_guard(self, deadline):
        if deadline is None:
            acquired = self.upload_lock.acquire()
        else:
            acquired = self.upload_lock.acquire(timeout=deadline.remaining())
        if not acquired:
            raise ProtocolError('Upload deadline expired while waiting for cache', 408)
        try:
            if deadline is not None:
                deadline.check()
            yield
        finally:
            self.upload_lock.release()

    def put_snapshot(self, digest, stream, size, deadline=None):
        path = self.snapshot_path(digest)
        if not 0 < size <= MAX_SNAPSHOT:
            raise ProtocolError('Snapshot exceeds allowed size', 413)
        with self._upload_guard(deadline):
            cached = sum(p.stat().st_size for p in (self.root/'snapshots').glob('*.bin'))
            if cached + size > MAX_CACHE:
                raise ProtocolError('Snapshot cache full; remove unused snapshots while agent stopped', 507)
            temporary = path.with_suffix('.'+secrets.token_hex(8)+'.tmp')
            try:
                digestor = hashlib.sha256()
                remaining = size
                with temporary.open('xb') as output:
                    while remaining:
                        if deadline is not None:
                            deadline.check()
                        block = stream.read(min(1024*1024, remaining))
                        if not block:
                            raise ProtocolError('Incomplete snapshot upload')
                        output.write(block)
                        digestor.update(block)
                        remaining -= len(block)
                if digestor.hexdigest() != digest:
                    raise ProtocolError('Snapshot checksum mismatch')
                with MappedBars(temporary) as mapped:
                    # Validate every record flag before accepting immutable shared data.
                    for i, _ in enumerate(mapped):
                        if deadline is not None and i % 4096 == 0:
                            deadline.check()
                with self.lock:
                    if not path.exists():
                        temporary.replace(path)
                return {'snapshot': digest, 'present': True}
            finally:
                temporary.unlink(missing_ok=True)

    def status(self):
        from .worker_monitor import hardware_info
        with self.lock:
            active = self.attempts.get(self.active, {})
            stats = self._pool.stats() if self._pool is not None else active.get('stats', {})
            return dict(protocol=PROTOCOL, engine=self.engine, capacity=self.capacity,
                        hardware=hardware_info(),
                        active_attempt=self.active,
                        completed=sum(a.get('completed_count',len(a['rows'])) for a in self.attempts.values()),
                        workers=stats.get('workers',[]))

    def _persist(self, record):
        atomic_json(self.root/'attempts'/(record['attempt']+'.json'), record)

    def _reply(self, record):
        return {k:v for k,v in record.items() if k not in ('payload_hash',)}

    def submit(self, attempt, payload):
        if not _ATTEMPT.fullmatch(attempt):
            raise ProtocolError('Invalid attempt ID')
        if payload.get('protocol') != PROTOCOL or payload.get('engine') != self.engine:
            raise ProtocolError('Protocol or engine fingerprint mismatch', 409)
        path = self.snapshot_path(payload.get('snapshot', ''))
        if not path.exists():
            raise ProtocolError('Snapshot not cached', 409)
        tasks = payload.get('tasks')
        if not isinstance(tasks, list) or not 1 <= len(tasks) <= MAX_TASKS:
            raise ProtocolError('Expected a bounded nonempty task list')
        ids = set()
        for task in tasks:
            if not isinstance(task, dict) or type(task.get('id')) is not int or not isinstance(task.get('parameters'), dict):
                raise ProtocolError('Invalid candidate task')
            if set(task)-{'id','parameters','stage','generation'} or len(json.dumps(task, allow_nan=False).encode()) > 2048:
                raise ProtocolError('Unsupported task fields or task exceeds 2 KiB')
            if 'stage' in task and (not isinstance(task['stage'], str) or len(task['stage']) > 64):
                raise ProtocolError('Task stage must be a string of at most 64 characters')
            if 'generation' in task and (type(task['generation']) is not int or task['generation'] < 0):
                raise ProtocolError('Task generation must be a nonnegative integer')
            if task['id'] in ids:
                raise ProtocolError('Duplicate candidate ID')
            ids.add(task['id'])
        if not isinstance(payload.get('settings'), dict):
            raise ProtocolError('Expected settings object')
        slots = payload.get('slots', self.capacity)
        if type(slots) is not int or not 1 <= slots <= self.capacity:
            raise ProtocolError('Requested slots exceed node capacity')
        seconds = payload.get('seconds')
        if isinstance(seconds, bool) or not isinstance(seconds, (int,float)) or not math.isfinite(seconds) or not 0 < seconds <= 3600:
            raise ProtocolError('Attempt budget must be 0..3600 seconds')
        fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False,
            separators=(',', ':')).encode()).hexdigest()
        with self.lock:
            previous = self.attempts.get(attempt)
            if previous:
                if previous['payload_hash'] != fingerprint:
                    raise ProtocolError('Attempt ID already bound to different input', 409)
                return self._reply(previous)
            if self.closed or self.active:
                raise ProtocolError('Node is busy', 409)
            # Retain exact results for the most recent 256 terminal attempts.
            # Older IDs retain durable tombstones, preventing silent reexecution.
            retained = [a for a in self.attempts.values() if a['status'] not in ('running','queued','archived')]
            for old in retained[:-255]:
                old.update(status='archived', completed_count=len(old['rows']), rows=[], stats={}, error=None)
                self._persist(old)
            if len(self.attempts) >= 100000:
                raise ProtocolError('Attempt tombstone capacity reached; archive root while agent stopped', 507)
            record = dict(attempt=attempt, snapshot=payload['snapshot'], engine=self.engine,
                          protocol=PROTOCOL, status='queued', rows=[], stats={}, error=None,
                          payload_hash=fingerprint)
            self.attempts[attempt] = record
            self.events[attempt] = threading.Event()
            self.active = attempt
            self._persist(record)
            thread = threading.Thread(target=self._run, args=(attempt, payload, path), daemon=True)
            self.threads[attempt] = thread
            thread.start()
            return self._reply(record)

    def _run(self, attempt, payload, path):
        event = self.events[attempt]
        record = self.attempts[attempt]
        terminal = 'failed'
        try:
            with self.lock:
                record['status'] = 'running'
                self._persist(record)
            key=(payload['snapshot'],json.dumps(payload['settings'],sort_keys=True,allow_nan=False),
                 payload.get('slots',self.capacity))
            if self._pool is None or self._pool_key!=key:
                if self._pool is not None:self._pool.close()
                self._pool=LocalPool(path,payload['settings'],key[2])
                self._pool_key=key
            pool=self._pool
            self._live_attempt=attempt
            def receive(row):
                with self.lock:
                    record['rows'].append(row)
                    record['stats'] = pool.stats()
                    self._persist(record)
            rows = pool.evaluate(payload['tasks'], cancel=event.is_set,
                                 remaining_seconds=payload['seconds'], on_result=receive)
            with self.lock:
                record['rows'] = rows
                record['stats'] = pool.stats()
            terminal = ('cancelled' if event.is_set() else
                        'completed' if len(rows) == len(payload['tasks']) else 'expired')
            # evaluate has drained the batch before releasing its assignment.
            # Keep the read-only mapping/processes warm for the next packet.
        except Exception as exc:
            terminal = 'failed'
            with self.lock:
                record['error'] = type(exc).__name__+': '+str(exc)[:500]
        finally:
            with self.lock:
                record['status'] = terminal
                self._persist(record)
                self.active = None
                self._live_attempt=None
                self.events.pop(attempt,None)
                self.threads.pop(attempt,None)

    def poll(self, attempt):
        with self.lock:
            if attempt not in self.attempts:
                raise ProtocolError('Unknown attempt', 404)
            # JSON roundtrip returns an independent snapshot while worker appends.
            reply=self._reply(self.attempts[attempt])
            if self._pool is not None and self._live_attempt==attempt:
                reply={**reply,'stats':self._pool.stats()}
            return json.loads(json.dumps(reply, allow_nan=False))

    def cancel(self, attempt):
        with self.lock:
            if attempt not in self.attempts:
                raise ProtocolError('Unknown attempt', 404)
            event = self.events.get(attempt)
            if event:
                event.set()
            return self.poll(attempt)

    def close(self):
        with self.lock:
            self.closed = True
            for event in self.events.values():
                event.set()
            threads = list(self.threads.values())
        deadline = time.monotonic()+3
        for thread in threads:
            thread.join(max(0, deadline-time.monotonic()))
        if any(thread.is_alive() for thread in threads):
            raise RuntimeError('Agent attempts did not stop within shutdown budget')
        if self._pool is not None:
            self._pool.close();self._pool=None;self._pool_key=None


class _IngressDeadline:
    """Absolute socket deadline, independent of continued trickling reads."""
    def __init__(self, connection, seconds):
        self.connection = connection
        self.lock = threading.RLock()
        self.timer = None
        self.generation = 0
        self.expired = False
        self.arm(seconds)

    def arm(self, seconds):
        with self.lock:
            self.check()
            if self.timer is not None:
                self.timer.cancel()
            self.generation += 1
            generation = self.generation
            self.until = time.monotonic()+seconds
            def expire():
                with self.lock:
                    if generation != self.generation:
                        return
                    self.expired = True
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    try:
                        descriptor = self.connection.detach()
                        if descriptor != -1:
                            socket.close(descriptor)
                    except OSError:
                        pass
            self.timer = threading.Timer(seconds, expire)
            self.timer.daemon = True
            self.timer.start()

    def remaining(self):
        with self.lock:
            return max(0, self.until-time.monotonic())

    def check(self):
        if self.expired or time.monotonic() >= getattr(self, 'until', math.inf):
            raise ProtocolError('Ingress deadline expired', 408)

    def close(self):
        with self.lock:
            self.generation += 1
            if self.timer is not None:
                self.timer.cancel()


class _AgentServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16
    block_on_close = False

    def __init__(self, address, handler):
        self._request_slots = threading.BoundedSemaphore(16)
        self._request_context = threading.local()
        self.header_timeout = 5
        self.body_timeout = 300
        super().__init__(address, handler)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(5)
        return connection, address

    def process_request(self, request, client_address):
        if not self._request_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._request_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        deadline = _IngressDeadline(request, self.header_timeout)
        self._request_context.deadline = deadline
        try:
            if getattr(self, 'tls_context', None):
                try:
                    request = self.tls_context.wrap_socket(request, server_side=True, do_handshake_on_connect=False)
                    with deadline.lock:
                        deadline.connection = request
                        deadline.check()
                    request.do_handshake()
                except (ssl.SSLError, OSError, ProtocolError):
                    self.shutdown_request(request)
                    return
            super().process_request_thread(request, client_address)
        finally:
            deadline.close()
            self._request_slots.release()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'

    def log_message(self, *_):
        pass

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (OSError, ProtocolError):
            # An absolute ingress timer may intentionally interrupt parsing.
            self.close_connection = True

    def _send(self, status, value):
        content = json.dumps(value, allow_nan=False, separators=(',', ':')).encode()
        if len(content) > MAX_JSON:
            status = 413
            content = b'{"error":"Protocol response exceeds size limit"}'
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _dispatch(self):
        service = self.server.service
        expected = ('Bearer '+service.token).encode()
        supplied = self.headers.get('Authorization', '').encode()
        if not hmac.compare_digest(expected, supplied):
            raise ProtocolError('Authentication required', 401)
        deadline = self.server._request_context.deadline
        deadline.arm(self.server.body_timeout)
        if self.headers.get('Transfer-Encoding'):
            raise ProtocolError('Chunked requests are unsupported')
        parts = self.path.split('/')
        method = self.command
        if parts == ['', 'v1', 'status'] and method == 'GET':
            return service.status()
        if len(parts) == 4 and parts[1:3] == ['v1', 'snapshots']:
            if method == 'GET':
                return dict(snapshot=parts[3], present=service.snapshot_path(parts[3]).exists())
            if method == 'PUT':
                try:
                    size = int(self.headers.get('Content-Length', '-1'))
                except ValueError:
                    raise ProtocolError('Invalid Content-Length')
                return service.put_snapshot(parts[3], self.rfile, size, deadline=deadline)
        if len(parts) in (4,5) and parts[1:3] == ['v1','attempts'] and _ATTEMPT.fullmatch(parts[3]):
            if len(parts) == 4 and method == 'GET':
                return service.poll(parts[3])
            if method == 'POST':
                try:
                    size = int(self.headers.get('Content-Length', '-1'))
                except ValueError:
                    raise ProtocolError('Invalid Content-Length')
                if not 0 <= size <= MAX_JSON:
                    raise ProtocolError('Request too large', 413)
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ProtocolError('Incomplete request')
                payload = json.loads(raw or b'{}', parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
                if not isinstance(payload, dict):
                    raise ProtocolError('Expected JSON object')
                if len(parts) == 5 and parts[4] == 'cancel':
                    return service.cancel(parts[3])
                if len(parts) == 4:
                    return service.submit(parts[3], payload)
        raise ProtocolError('Unknown protocol endpoint', 404)

    def _handle(self):
        try:
            try:
                status, value = 200, self._dispatch()
            except ProtocolError as exc:
                status, value = exc.status, {'error': str(exc)}
            except (ValueError, TypeError, KeyError):
                status, value = 400, {'error': 'Malformed protocol request'}
            except (BrokenPipeError, ConnectionError, TimeoutError):
                return
            except Exception:
                status, value = 500, {'error': 'Agent infrastructure failure'}
            self._send(status, value)
        except (OSError, ConnectionError, TimeoutError):
            # Deadline expiry deliberately closes the socket; sending an error
            # on that closed transport must not produce an unhandled traceback.
            pass

    do_GET = do_POST = do_PUT = _handle


def create_server(host, port, service, cert=None, key=None, header_timeout=5, body_timeout=300):
    addresses = [i[4][0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    if not addresses or not all(allowed_address(a) or ipaddress.ip_address(a).is_unspecified for a in addresses):
        raise ValueError('Bind address must belong to the private LAN')
    if not all(ipaddress.ip_address(a).is_loopback for a in addresses) and not (cert and key):
        raise ValueError('HTTPS certificate and key are required outside loopback')
    server_type = _AgentServer
    if ':' in host:
        class IPv6AgentServer(_AgentServer):
            address_family = socket.AF_INET6
        server_type = IPv6AgentServer
    server = server_type((host, port), _Handler)
    if not 0 < header_timeout <= 30 or not 0 < body_timeout <= 300:
        server.server_close()
        raise ValueError('Header deadline must be 0..30s; body deadline 0..300s')
    server.header_timeout = header_timeout
    server.body_timeout = body_timeout
    server.service = service
    try:
        if cert or key:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(cert, key)
            server.tls_context = context
        return server
    except BaseException:
        server.server_close()
        raise



def initialize_tls(root):
    """Create a user-owned RSA certificate using Windows .NET; no OpenSSL install."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    cert_path, key_path = root/'agent-cert.pem', root/'agent-key.pem'
    if cert_path.exists() or key_path.exists():
        if cert_path.exists() and key_path.exists():
            return str(cert_path), str(key_path)
        raise ValueError('Incomplete TLS files: restore the matching certificate/key pair')
    powershell = shutil.which('pwsh') or shutil.which('powershell')
    if not powershell:
        raise ValueError('TLS setup requires Windows PowerShell; supply --cert and --key on other systems')
    script = r"""
$ErrorActionPreference = 'Stop'
$rsa = [System.Security.Cryptography.RSA]::Create()
$rsa.KeySize = 2048
$req = New-Object System.Security.Cryptography.X509Certificates.CertificateRequest('CN=SpotGrid Agent', $rsa, [System.Security.Cryptography.HashAlgorithmName]::SHA256, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
$cert = $req.CreateSelfSigned([DateTimeOffset]::UtcNow.AddDays(-1), [DateTimeOffset]::UtcNow.AddYears(2))
$p = $rsa.ExportParameters($true)
$result = @{cert=[Convert]::ToBase64String($cert.Export([System.Security.Cryptography.X509Certificates.X509ContentType]::Cert))}
foreach ($name in @('Modulus','Exponent','D','P','Q','DP','DQ','InverseQ')) { $result[$name]=[Convert]::ToBase64String($p.$name) }
$result | ConvertTo-Json -Compress
$rsa.Dispose()
$cert.Dispose()
"""
    result = subprocess.run([powershell, '-NoProfile', '-NonInteractive', '-Command', script],
                            capture_output=True, text=True, timeout=45, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise ValueError('Windows .NET certificate setup failed; provide your own PEM certificate and key')
    values = json.loads(result.stdout)
    def length(size):
        data = size.to_bytes(max(1, (size.bit_length()+7)//8), 'big')
        return bytes([size]) if size < 128 else bytes([0x80+len(data)])+data
    def integer(data):
        data = data.lstrip(b'\0') or b'\0'
        if data[0] & 0x80:
            data = b'\0'+data
        return b'\x02'+length(len(data))+data
    content = integer(b'\0')+b''.join(integer(base64.b64decode(values[n])) for n in
                                      ('Modulus','Exponent','D','P','Q','DP','DQ','InverseQ'))
    private = b'\x30'+length(len(content))+content
    def pem(label, data):
        encoded = base64.b64encode(data).decode()
        return '-----BEGIN '+label+'-----\n'+'\n'.join(encoded[i:i+64] for i in range(0,len(encoded),64))+'\n-----END '+label+'-----\n'
    # Exclusive creation avoids overwriting an existing identity/secret.
    with key_path.open('x', encoding='ascii') as output:
        output.write(pem('RSA PRIVATE KEY', private))
    try:
        with cert_path.open('x', encoding='ascii') as output:
            output.write(pem('CERTIFICATE', base64.b64decode(values['cert'])))
    except BaseException:
        key_path.unlink(missing_ok=True)
        raise
    return str(cert_path), str(key_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8770)
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--header-timeout', type=float, default=5)
    parser.add_argument('--body-timeout', type=float, default=300)
    parser.add_argument('--root', default='data/compute-agent')
    parser.add_argument('--token-file')
    parser.add_argument('--init-tls', action='store_true', help='Create a self-signed certificate under --root and use it')
    parser.add_argument('--cert')
    parser.add_argument('--key')
    args = parser.parse_args()
    root = Path(args.root)
    root.mkdir(parents=True, exist_ok=True)
    if args.init_tls:
        args.cert, args.key = initialize_tls(root)
    token_path = Path(args.token_file) if args.token_file else root/'token.txt'
    if not token_path.exists():
        token_path.parent.mkdir(parents=True, exist_ok=True)
        with token_path.open('x', encoding='utf-8') as output:
            output.write(secrets.token_urlsafe(32))
    service = AgentService(root, token_path.read_text(encoding='utf-8').strip(), args.workers)
    server = create_server(args.host, args.port, service, args.cert, args.key, args.header_timeout, args.body_timeout)
    print('SpotGrid Agent:', ('https' if args.cert else 'http')+'://'+args.host+':'+str(args.port), flush=True)
    print('Connection secret file:', token_path.resolve(), flush=True)
    if args.cert:
        pem = Path(args.cert).read_text()
        print('Certificate SHA-256:', hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest(), flush=True)
    print('Engine SHA-256:', service.engine, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        service.close()


if __name__ == '__main__':
    main()
