"""Bounded private-LAN transport and process-compatible remote evaluation backend."""
import hashlib
import http.client
import json
import math
from pathlib import Path
import socket
import ssl
import time
import threading
import uuid

from .compute_registry import endpoint
from .compute_agent import PROTOCOL, engine_fingerprint, MAX_JSON, MAX_TASKS
from .worker_monitor import remote_workers,remote_hardware


class RemoteError(RuntimeError):
    """Infrastructure/protocol failure, never a trading-invalid candidate."""
    def __init__(self, message, completed=None):
        super().__init__(message)
        self.completed = list(completed or [])


class Client:
    def __init__(self, node):
        self.node = dict(node)
        self.sent_bytes = 0
        self.received_bytes = 0

    def _connection(self, deadline):
        def remaining():
            seconds = deadline-time.monotonic()
            if seconds <= 0:
                raise TimeoutError('Connection deadline expired')
            return seconds
        parsed, port, address = endpoint(self.node['url'], timeout=remaining())
        # Resolve then connect to that exact validated numeric address, preventing
        # rebinding between the private-address check and network connection.
        connection = http.client.HTTPConnection(address, port, timeout=remaining())
        connection.sock = socket.socket(socket.AF_INET6 if ':' in address else socket.AF_INET, socket.SOCK_STREAM)
        try:
            connection.sock.settimeout(remaining())
            connection.sock.connect((address, port))
            if parsed.scheme == 'https':
                pin = self.node.get('cert_sha256', '').replace(':','').lower()
                context = ssl.create_default_context()
                if pin:
                    if len(pin) != 64 or any(c not in '0123456789abcdef' for c in pin):
                        raise RemoteError('Invalid certificate pin')
                    context.check_hostname = False
                    context.verify_mode = ssl.CERT_NONE
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                connection.sock.settimeout(remaining())
                connection.sock = context.wrap_socket(connection.sock, server_hostname=parsed.hostname)
                actual = hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest()
                if pin and actual != pin:
                    raise RemoteError('Server certificate SHA-256 does not match pin')
            return connection, parsed.netloc
        except BaseException:
            connection.close()
            raise

    def request(self, method, path, body=None, timeout=2, cancel=None):
        if not path.startswith('/v1/') or any(c in path for c in '\r\n'):
            raise RemoteError('Invalid protocol path')
        deadline = time.monotonic()+max(.05, min(300 if isinstance(body, Path) else 10, timeout))
        headers = {'Authorization':'Bearer '+self.node['token'], 'Content-Type':'application/json'}
        stream = None
        if isinstance(body, Path):
            stream = body.open('rb')
            headers['Content-Length'] = str(body.stat().st_size)
            content = stream
            headers['Content-Type'] = 'application/octet-stream'
        else:
            content = body if isinstance(body, bytes) else json.dumps(body, allow_nan=False,
                       separators=(',', ':')).encode() if body is not None else None
            headers['Content-Length'] = str(len(content or b''))
        connection = None
        timer = None
        watcher = None
        watcher_stop = threading.Event()
        try:
            # DNS, TCP and TLS share a short connection deadline even for a
            # multi-minute snapshot transfer. Cancellation during setup is
            # therefore bounded before the transfer watchdog can take over.
            connection, host = self._connection(min(deadline, time.monotonic()+2))
            connection.sock.settimeout(max(.001, deadline-time.monotonic()))
            # socket timeouts alone reset on every read and allow trickle peers
            # to overrun the global budget. A wall-clock timer shuts down I/O.
            sock = connection.sock
            close_lock = threading.Lock()
            def expire():
                with close_lock:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    # Windows timeout-mode recv waits in select; shutdown alone
                    # may not wake it until another byte arrives. Detach/close
                    # the actual handle even while HTTPResponse owns makefile.
                    try:
                        descriptor = sock.detach()
                        if descriptor != -1:
                            socket.close(descriptor)
                    except OSError:
                        pass
            timer = threading.Timer(max(.001, deadline-time.monotonic()), expire)
            timer.daemon = True
            timer.start()
            if cancel is not None:
                def watch_cancel():
                    while not watcher_stop.wait(.025):
                        if cancel():
                            expire()
                            return
                watcher = threading.Thread(target=watch_cancel, daemon=True)
                watcher.start()
            headers['Host'] = host
            connection.request(method, path, body=content, headers=headers)
            self.sent_bytes += int(headers['Content-Length'])
            response = connection.getresponse()
            size = response.getheader('Content-Length')
            if size is None or not 0 <= int(size) <= MAX_JSON:
                raise RemoteError('Invalid response size')
            raw = response.read(MAX_JSON+1)
            if len(raw) != int(size) or len(raw) > MAX_JSON:
                raise RemoteError('Response incomplete or exceeded size limit')
            self.received_bytes += len(raw)
            if response.status != 200:
                # Neither redirects nor untrusted error bodies are followed/exposed.
                raise RemoteError('Agent rejected request (HTTP '+str(response.status)+')')
            result = json.loads(raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
            if not isinstance(result, dict):
                raise RemoteError('Invalid protocol response')
            return result
        except (OSError, ValueError, http.client.HTTPException) as exc:
            raise RemoteError('Agent connection or response failed: '+type(exc).__name__) from exc
        finally:
            watcher_stop.set()
            if watcher is not None:
                watcher.join(.1)
            if timer is not None:
                timer.cancel()
            if connection is not None:
                connection.close()
            if stream is not None:
                stream.close()

    def upload(self, path, digest, timeout=300, cancel=None):
        return self.request('PUT', '/v1/snapshots/'+digest, Path(path), timeout=timeout, cancel=cancel)


class RemotePool:
    def __init__(self, node, snapshot_path, settings):
        self.node = dict(node)
        self.snapshot_path = str(snapshot_path)
        self.settings = dict(settings)
        self.capacity = int(node.get('slots', 1))
        if not 1 <= self.capacity <= 61:
            raise ValueError('Remote slots must be 1..61')
        self.client = Client(node)
        with open(snapshot_path, 'rb') as stream:
            self.digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        self.engine = engine_fingerprint()
        self._stats = dict(mode='remote',state='preparing',capacity=self.capacity,worker_pids=[],workers=[],
                           submitted=0,completed=0,uploaded_bytes=0,hardware={})
        self._workers_at=None;self._contact_at=None
        self._active = None
        self._closed = False
        self._ready = False

    def _prepare(self, deadline, cancel=lambda:False):
        if self._closed:
            raise RemoteError('RemotePool is closed')
        if self._ready:
            return
        def remaining():
            budget = deadline-time.monotonic()
            if budget <= 0 or cancel():
                raise RemoteError('Preparation cancelled or time budget expired')
            return budget
        status = self._request('GET', '/v1/status', timeout=min(2, remaining()))
        if status.get('protocol') != PROTOCOL or status.get('engine') != self.engine:
            raise RemoteError('Protocol or engine fingerprint mismatch')
        self.capacity = min(self.capacity, int(status['capacity']))
        self._stats['capacity'] = self.capacity
        self._stats['hardware']=remote_hardware(status.get('hardware',{}))
        cached = self._request('GET', '/v1/snapshots/'+self.digest, timeout=min(2, remaining()))
        if cached.get('snapshot') != self.digest:
            raise RemoteError('Snapshot identity mismatch')
        if not cached.get('present'):
            self._stats['state']='uploading'
            self.client.upload(self.snapshot_path, self.digest, timeout=min(300, remaining()), cancel=cancel)
            self._stats['uploaded_bytes'] += Path(self.snapshot_path).stat().st_size
        self._ready = True

    def __enter__(self):
        # Connection/upload happens in evaluate so it shares the run time budget.
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self._active:
            try:
                self.client.request('POST', '/v1/attempts/'+self._active+'/cancel', {}, timeout=.5)
            except RemoteError:
                pass
        self._active = None
        self._closed = True

    def stats(self):
        elapsed=max(0.,time.monotonic()-self._workers_at) if self._workers_at is not None else 0.
        workers=[{**w,'age_seconds':w['age_seconds']+elapsed if w.get('age_seconds') is not None else None}
                 for w in self._stats['workers']]
        return dict(self._stats,workers=workers,sent_bytes=self.client.sent_bytes,
                    received_bytes=self.client.received_bytes,
                    contact_age_seconds=max(0.,time.monotonic()-self._contact_at) if self._contact_at else None)

    def _request(self,*args,**kwargs):
        started=time.monotonic()
        reply=self.client.request(*args,**kwargs)
        self._contact_at=time.monotonic()
        self._stats['latency_ms']=(self._contact_at-started)*1000
        return reply

    def _validate_reply(self, reply, attempt, tasks):
        if reply.get('attempt') != attempt or reply.get('snapshot') != self.digest or reply.get('engine') != self.engine or reply.get('protocol') != PROTOCOL:
            raise RemoteError('Stale attempt or input/engine identity mismatch')
        expected = {task['id']:task for task in tasks}
        seen = set()
        rows = reply.get('rows')
        if not isinstance(rows, list):
            raise RemoteError('Malformed candidate rows')
        for row in rows:
            if not isinstance(row, dict) or type(row.get('id')) is not int or row['id'] not in expected or row['id'] in seen:
                raise RemoteError('Duplicate or unknown candidate result')
            task = expected[row['id']]
            if any(row.get(key) != value for key,value in task.items()) or type(row.get('valid')) is not bool:
                raise RemoteError('Candidate identity or result schema mismatch')
            if row['valid'] and not isinstance(row.get('metrics'), dict):
                raise RemoteError('Candidate metrics missing')
            if not row['valid'] and (row.get('metrics') is not None or not isinstance(row.get('error'), str)):
                raise RemoteError('Malformed invalid candidate result')
            seen.add(row['id'])
        if reply.get('status') not in ('queued','running','completed','cancelled','expired','interrupted','failed','archived'):
            raise RemoteError('Unknown attempt status')
        return rows

    def evaluate(self, tasks, cancel=lambda:False, remaining_seconds=120, on_result=None):
        seconds = float(remaining_seconds)
        if not math.isfinite(seconds):
            raise ValueError('Remaining time must be finite')
        if self._closed or self._active:
            raise RemoteError('RemotePool is closed or evaluating concurrently')
        tasks = list(tasks)
        if not tasks or cancel() or seconds <= 0:
            return []
        if len(tasks) > MAX_TASKS:
            raise ValueError('Remote batch exceeds '+str(MAX_TASKS)+' candidates')
        deadline = time.monotonic()+seconds
        accepted = {}
        attempt = uuid.uuid4().hex
        def remaining():
            return max(.05, deadline-time.monotonic())
        def receive(reply):
            rows = self._validate_reply(reply, attempt, tasks)
            stats=reply.get('stats',{})
            if not isinstance(stats,dict):raise RemoteError('Invalid worker statistics')
            try:workers=remote_workers(stats.get('workers',[]))
            except ValueError as exc:raise RemoteError('Invalid worker statistics') from exc
            self._stats['workers']=workers;self._workers_at=time.monotonic()
            self._stats['state']='idle' if reply['status']=='completed' else reply['status']
            for row in rows:
                previous = accepted.get(row['id'])
                if previous is not None and previous != row:
                    raise RemoteError('Agent changed an accepted candidate result')
                if previous is None:
                    accepted[row['id']] = row
                    self._stats['completed'] += 1
                    if on_result is not None:
                        on_result(row)
            pids=stats.get('worker_pids',[])
            if not isinstance(pids,list) or any(type(pid) is not int or pid<=0 for pid in pids):
                raise RemoteError('Invalid worker process identities')
            self._stats['worker_pids'] = list(pids)
        def ordered():
            return [accepted[t['id']] for t in tasks if t['id'] in accepted]
        try:
            self._prepare(deadline, cancel)
            if cancel() or time.monotonic() >= deadline:
                return []
            payload = dict(protocol=PROTOCOL, engine=self.engine, snapshot=self.digest,
                           tasks=tasks, settings=self.settings, slots=self.capacity, seconds=min(3600, remaining()))
            self._active = attempt
            self._stats['submitted'] += len(tasks)
            reply = self._request('POST', '/v1/attempts/'+attempt, payload, timeout=min(2, remaining()))
            while True:
                receive(reply)
                if reply['status'] not in ('queued', 'running'):
                    if reply['status'] in ('failed', 'interrupted', 'archived'):
                        raise RemoteError('Remote attempt failed', completed=ordered())
                    if reply['status'] == 'completed' and len(accepted) != len(tasks):
                        raise RemoteError('Completed attempt omitted candidates', completed=ordered())
                    return ordered()
                if cancel() or time.monotonic() >= deadline:
                    # Acknowledge completions already durable at cancellation; late
                    # replies never flow into a subsequent unique attempt.
                    try:
                        reply = self._request('POST', '/v1/attempts/'+attempt+'/cancel', {}, timeout=.5)
                        receive(reply)
                        grace = time.monotonic()+1.5
                        while reply['status'] in ('queued','running') and time.monotonic() < grace:
                            time.sleep(.025)
                            reply = self._request('GET', '/v1/attempts/'+attempt, timeout=.5)
                            receive(reply)
                    except RemoteError:
                        pass
                    return ordered()
                time.sleep(min(.05, remaining()))
                reply = self._request('GET', '/v1/attempts/'+attempt, timeout=min(2, remaining()))
        except BaseException as exc:
            self._stats['state']='cancelled' if cancel() else 'offline'
            if self._active:
                try:
                    self.client.request('POST', '/v1/attempts/'+attempt+'/cancel', {}, timeout=.5)
                except RemoteError:
                    pass
            if isinstance(exc, RemoteError):
                exc.completed = ordered()
                if cancel():
                    return ordered()
            raise
        finally:
            self._active = None
