"""Real loopback protocol checks; no physical LAN claim."""
import hashlib
import importlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest

from app.execution import Snapshot
from app.simulation import simulate
from test_simulation import bars, config


class ComputeAgentTests(unittest.TestCase):
    def modules(self):
        for name in ('compute_agent', 'compute_registry', 'remote_execution'):
            self.assertIsNotNone(importlib.util.find_spec('app.'+name), name+' is not implemented')
        return tuple(importlib.import_module('app.'+name) for name in
                     ('compute_agent', 'compute_registry', 'remote_execution'))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def start(self):
        agent, registry, remote = self.modules()
        service = agent.AgentService(self.root/'agent', 'test-secret-1234567890', workers=2)
        server = agent.create_server('127.0.0.1', 0, service)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.server = server
        def shutdown():
            server.shutdown()
            server.server_close()
            service.close()
            thread.join(3)
        self.addCleanup(shutdown)
        node = dict(url='http://127.0.0.1:'+str(server.server_port),
                    token='test-secret-1234567890', slots=2, cert_sha256='')
        return agent, registry, remote, service, node

    def test_registry_redacts_secrets_persists_and_restricts_addresses(self):
        _, registry, _ = self.modules()
        store = registry.Registry(root=self.root/'registry')
        safe = store.add(dict(name='PC', url='http://127.0.0.1:9001', token='a'*24, slots=2))
        self.assertNotIn('token', safe)
        self.assertEqual(store.enabled_nodes()[0]['token'], 'a'*24)
        self.assertEqual(registry.Registry(root=self.root/'registry').list(), [safe])
        updated = store.update(safe['id'], dict(name='renamed', enabled=False))
        self.assertEqual(updated['name'], 'renamed')
        self.assertEqual(store.enabled_nodes(), [])
        for url in ('http://192.168.1.2:9001', 'https://example.com',
                    'https://8.8.8.8', 'http://127.0.0.1:9001/path', 'http://user@127.0.0.1'):
            with self.assertRaises(ValueError, msg=url):
                store.add(dict(name='unsafe', url=url, token='a'*24, slots=1))
        store.delete(safe['id'])
        self.assertEqual(store.list(), [])

    def test_authenticated_status_and_registry_probe(self):
        _, registry, remote, _, node = self.start()
        client = remote.Client(node)
        status = client.request('GET', '/v1/status')
        self.assertEqual(status['protocol'], 1)
        self.assertEqual(status['capacity'], 2)
        with self.assertRaises(remote.RemoteError):
            remote.Client(dict(node, token='wrong')).request('GET', '/v1/status')
        store = registry.Registry(root=self.root/'registry')
        safe = store.add(dict(node, name='test'))
        probed = store.probe(safe['id'])
        self.assertEqual(probed['status'], 'online')
        self.assertNotIn('token', json.dumps(probed))

    def test_remote_evaluation_matches_simulator_and_reuses_snapshot(self):
        _, _, remote, service, node = self.start()
        source = bars([(105,115,95,105),(105,120,99,110)]*80)
        tasks = [dict(id=i, parameters={'intervals':4+i%3}, stage='train') for i in range(4)]
        snapshot = Snapshot.create(source, root=self.root)
        expected = [dict(t, valid=True, error=None,
                         metrics=simulate(source, {**config(), **t['parameters']}, details=False)['metrics'])
                    for t in tasks]
        with remote.RemotePool(node, snapshot.path, config()) as pool:
            delivered = []
            self.assertEqual(pool.evaluate(tasks, on_result=delivered.append), expected)
            self.assertEqual(len(delivered), 4)
            self.assertTrue(pool.stats()['worker_pids'])
            self.assertNotIn(os.getpid(), pool.stats()['worker_pids'])
        self.assertEqual(len(list((service.root/'snapshots').glob('*.bin'))), 1)
        with remote.RemotePool(node, snapshot.path, config()) as pool:
            self.assertEqual(pool.evaluate(tasks[:1]), expected[:1])
            self.assertEqual(pool.stats()['uploaded_bytes'], 0)

    def test_corruption_mismatch_idempotence_and_stale_attempt_rejected(self):
        agent, _, remote, _, node = self.start()
        client = remote.Client(node)
        with self.assertRaises(remote.RemoteError):
            client.request('PUT', '/v1/snapshots/'+'0'*64, b'corrupt')
        snapshot = Snapshot.create(bars([(105,115,95,105)]), root=self.root)
        client.upload(snapshot.path, snapshot.digest)
        payload = dict(protocol=1, engine=agent.engine_fingerprint(), snapshot=snapshot.digest,
                       settings=config(), tasks=[dict(id=8, parameters={}, stage='train')], seconds=20)
        with self.assertRaises(remote.RemoteError):
            client.request('POST', '/v1/attempts/badengine', dict(payload, engine='0'*64))
        with self.assertRaises(remote.RemoteError):
            client.request('POST', '/v1/attempts/badversion', dict(payload, protocol=2))
        first = client.request('POST', '/v1/attempts/same', payload)
        second = client.request('POST', '/v1/attempts/same', payload)
        self.assertEqual(first['attempt'], second['attempt'])
        with self.assertRaises(remote.RemoteError):
            client.request('POST', '/v1/attempts/same', dict(payload, seconds=19))
        # A delayed response for another attempt must never be accepted.
        with remote.RemotePool(node, snapshot.path, config()) as pool:
            with self.assertRaises(remote.RemoteError):
                pool._validate_reply(dict(attempt='older', snapshot=snapshot.digest,
                    engine=agent.engine_fingerprint(), rows=[]), 'newer', payload['tasks'])

    def test_cancel_before_dispatch_and_live_cancel_preserves_completed_work(self):
        _, _, remote, _, node = self.start()
        snapshot = Snapshot.create(bars([(105,115,95,105)]*3000), root=self.root)
        tasks = [dict(id=i, parameters={}, stage='train') for i in range(30)]
        with remote.RemotePool(node, snapshot.path, config()) as pool:
            self.assertEqual(pool.evaluate(tasks, cancel=lambda:True), [])
            received = []
            before = time.monotonic()
            rows = pool.evaluate(tasks, cancel=lambda:bool(received), on_result=received.append)
            self.assertGreaterEqual(len(rows), 1)
            self.assertLess(len(rows), len(tasks))
            self.assertLess(time.monotonic()-before, 10)
            self.assertEqual(rows, sorted(received, key=lambda r:r['id']))

    def test_tls_pinning_checks_certificate_before_sending_secret(self):
        agent, _, remote = self.modules()
        cert, key = agent.initialize_tls(self.root/'tls')
        service = agent.AgentService(self.root/'https-agent', 'test-secret-1234567890', workers=1)
        server = agent.create_server('127.0.0.1', 0, service, cert, key)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def shutdown():
            server.shutdown()
            server.server_close()
            service.close()
            thread.join(3)
        self.addCleanup(shutdown)
        import ssl
        pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(Path(cert).read_text())).hexdigest()
        node = dict(url='https://127.0.0.1:'+str(server.server_port), token=service.token,
                    slots=1, cert_sha256=pin)
        self.assertEqual(remote.Client(node).request('GET', '/v1/status')['capacity'], 1)
        with self.assertRaises(remote.RemoteError):
            remote.Client(dict(node, cert_sha256='0'*64)).request('GET', '/v1/status')
        with self.assertRaises(remote.RemoteError):
            remote.Client(dict(node, cert_sha256='')).request('GET', '/v1/status')
        # The same absolute header deadline includes TLS handshake ingress.
        import socket
        server.header_timeout = .15
        connection = socket.create_connection(('127.0.0.1', server.server_port))
        connection.settimeout(.5)
        try:
            connection.sendall(b'\x16\x03\x01\x00\xff\x01')
            time.sleep(.3)  # Silent peer must also wake Windows timeout-mode select.
            try:
                self.assertEqual(connection.recv(100), b'')
            except (ConnectionResetError, ConnectionAbortedError):
                pass
        finally:
            connection.close()
        self.assertEqual(remote.Client(node).request('GET', '/v1/status')['capacity'], 1)
        snapshot = Snapshot.create(bars([(105,115,95,105)]), root=self.root)
        stop = threading.Event()
        timer = threading.Timer(.2, stop.set)
        service.upload_lock.acquire()
        timer.start()
        try:
            with remote.RemotePool(node, snapshot.path, config()) as pool:
                before = time.monotonic()
                self.assertEqual(pool.evaluate([dict(id=1, parameters={}, stage='train')],
                                 cancel=stop.is_set, remaining_seconds=2), [])
                self.assertLess(time.monotonic()-before, .8)
        finally:
            service.upload_lock.release()
            timer.cancel()

    def test_remote_slot_limit_controls_spawned_process_count(self):
        _, _, remote, _, node = self.start()
        snapshot = Snapshot.create(bars([(105,115,95,105)]*100), root=self.root)
        tasks = [dict(id=i, parameters={}, stage='train') for i in range(5)]
        with remote.RemotePool(dict(node, slots=1), snapshot.path, config()) as pool:
            self.assertEqual(len(pool.evaluate(tasks)), len(tasks))
            self.assertEqual(len(pool.stats()['worker_pids']), 1)

    def test_callback_failure_cancels_remote_work(self):
        _, _, remote, service, node = self.start()
        snapshot = Snapshot.create(bars([(105,115,95,105)]*3000), root=self.root)
        tasks = [dict(id=i, parameters={}, stage='train') for i in range(30)]
        with remote.RemotePool(node, snapshot.path, config()) as pool:
            def failed_persistence(_):
                raise OSError('Coordinator persistence failed')
            with self.assertRaises(OSError):
                pool.evaluate(tasks, on_result=failed_persistence)
        for _ in range(50):
            if service.active is None:
                break
            time.sleep(.03)
        self.assertEqual(service.active, None)
        self.assertEqual(next(iter(service.attempts.values()))['status'], 'cancelled')

    def _assert_ingress_trickle_closed(self, body):
        _, _, remote, _, node = self.start()
        self.server.header_timeout = .2
        self.server.body_timeout = .3
        import socket
        connections = []
        stop = threading.Event()
        try:
            for _ in range(16):
                connection = socket.create_connection(('127.0.0.1', self.server.server_port))
                connection.settimeout(.15)
                if body:
                    request = ('POST /v1/attempts/slow/cancel HTTP/1.1\r\n'
                               'Authorization: Bearer '+node['token']+'\r\n'
                               'Content-Length: 1024\r\n\r\n{').encode()
                else:
                    request = b'GET /v1/status HTTP/1.1\r\nX-Slow: '
                connection.sendall(request)
                connections.append(connection)
            def trickle():
                while not stop.wait(.02):
                    for connection in connections:
                        try:
                            connection.sendall(b' ')
                        except OSError:
                            pass
            sender = threading.Thread(target=trickle, daemon=True)
            sender.start()
            time.sleep(.6)
            for connection in connections:
                try:
                    self.assertEqual(connection.recv(1024), b'', 'Absolute ingress deadline did not close trickling peer')
                except (ConnectionResetError, ConnectionAbortedError):
                    pass
                except TimeoutError:
                    self.fail('Trickling peer retained an ingress slot past its absolute deadline')
            self.assertEqual(remote.Client(node).request('GET', '/v1/status')['capacity'], 2)
        finally:
            stop.set()
            for connection in connections:
                connection.close()

    def test_header_trickle_expires_and_all_sixteen_slots_recover(self):
        self._assert_ingress_trickle_closed(body=False)

    def test_authenticated_body_trickle_expires_and_slots_recover(self):
        self._assert_ingress_trickle_closed(body=True)

    def test_oversized_or_unknown_task_metadata_is_rejected_before_dispatch(self):
        agent, _, remote, service, node = self.start()
        client = remote.Client(node)
        snapshot = Snapshot.create(bars([(105,115,95,105)]), root=self.root)
        client.upload(snapshot.path, snapshot.digest)
        task = dict(id=1, parameters={}, stage='train')
        payload = dict(protocol=1, engine=agent.engine_fingerprint(), snapshot=snapshot.digest,
                       settings=config(), tasks=[task], seconds=10)
        invalid = [dict(task, tag='x'*2048), dict(task, stage='x'*65), dict(task, generation=-1),
                   dict(task, parameters={'large':'x'*2048})]
        for i, candidate in enumerate(invalid):
            with self.assertRaises(remote.RemoteError):
                client.request('POST', '/v1/attempts/oversized'+str(i), dict(payload, tasks=[candidate]))
        self.assertEqual(service.attempts, {})

    def test_authenticated_body_gets_its_own_deadline_after_headers(self):
        _, _, _, _, node = self.start()
        self.server.header_timeout = .1
        self.server.body_timeout = 1
        import socket
        connection = socket.create_connection(('127.0.0.1', self.server.server_port))
        connection.settimeout(2)
        try:
            connection.sendall(('POST /v1/attempts/absent/cancel HTTP/1.1\r\n'
                                'Authorization: Bearer '+node['token']+'\r\nContent-Length: 2\r\n\r\n{').encode())
            time.sleep(.3)
            connection.sendall(b'}')
            # Unknown attempt is expected; reaching404 proves body completed,
            # despite taking longer than the independent0.1s header deadline.
            self.assertIn(b'404', connection.recv(1024).split(b'\r\n')[0])
        finally:
            connection.close()

    def test_oversized_protocol_response_has_a_small_explicit_error(self):
        _, _, remote, service, node = self.start()
        from unittest.mock import patch
        with patch.object(service, 'status', return_value={'huge':'x'*(2*1024*1024)}):
            with self.assertRaisesRegex(remote.RemoteError, 'HTTP 413'):
                remote.Client(node).request('GET', '/v1/status')

    def test_upload_lock_wait_is_bounded_by_authenticated_body_deadline(self):
        _, _, remote, service, node = self.start()
        self.server.body_timeout = .2
        snapshot = Snapshot.create(bars([(105,115,95,105)]), root=self.root)
        service.upload_lock.acquire()
        try:
            before = time.monotonic()
            with self.assertRaises(remote.RemoteError):
                remote.Client(node).upload(snapshot.path, snapshot.digest, timeout=1)
            self.assertLess(time.monotonic()-before, .6)
        finally:
            service.upload_lock.release()

    def test_stalled_tls_upload_connection_is_bounded_separately_from_transfer(self):
        _, _, remote = self.modules()
        import socket
        listener = socket.socket()
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        listener.settimeout(.1)
        stopped = threading.Event()
        connected = threading.Event()
        stop = threading.Event()
        def stalled_peer():
            connection = None
            try:
                while not stopped.is_set():
                    try:
                        connection, _ = listener.accept()
                        connected.set()
                        stopped.wait(5)  # Accept TCP, never send ServerHello.
                        break
                    except TimeoutError:
                        continue
            finally:
                if connection is not None:
                    connection.close()
        worker = threading.Thread(target=stalled_peer, daemon=True)
        worker.start()
        timer = threading.Timer(.15, stop.set)
        snapshot = Snapshot.create(bars([(105,115,95,105)]), root=self.root)
        node = dict(url='https://127.0.0.1:'+str(listener.getsockname()[1]),
                    token='test-secret-1234567890', cert_sha256='0'*64)
        timer.start()
        before = time.monotonic()
        try:
            with self.assertRaises(remote.RemoteError):
                remote.Client(node).upload(snapshot.path, snapshot.digest, timeout=3, cancel=stop.is_set)
            self.assertTrue(connected.is_set())
            self.assertLess(time.monotonic()-before, 2.6,
                            'TLS setup consumed the long transfer budget despite user cancellation')
        finally:
            stopped.set()
            listener.close()
            timer.cancel()
            worker.join(1)

    def test_cancel_interrupts_a_snapshot_transfer_waiting_for_response(self):
        _, _, remote, service, node = self.start()
        snapshot = Snapshot.create(bars([(105,115,95,105)]), root=self.root)
        stop = threading.Event()
        timer = threading.Timer(.15, stop.set)
        service.upload_lock.acquire()
        timer.start()
        try:
            with remote.RemotePool(node, snapshot.path, config()) as pool:
                before = time.monotonic()
                self.assertEqual(pool.evaluate([dict(id=1, parameters={}, stage='train')],
                                 cancel=stop.is_set, remaining_seconds=2), [])
                self.assertLess(time.monotonic()-before, .7)
        finally:
            service.upload_lock.release()
            timer.cancel()

    def test_large_snapshot_transfer_uses_global_preparation_budget(self):
        _, _, remote, _, node = self.start()
        from unittest.mock import patch
        snapshot = Snapshot.create(bars([(105,115,95,105)]), root=self.root)
        with remote.RemotePool(node, snapshot.path, config()) as pool:
            original = pool.client.upload
            budgets = []
            def capture(path, digest, timeout, **kwargs):
                budgets.append(timeout)
                return original(path, digest, timeout, **kwargs)
            with patch.object(pool.client, 'upload', side_effect=capture):
                self.assertEqual(len(pool.evaluate([dict(id=1, parameters={}, stage='train')], remaining_seconds=30)), 1)
            self.assertGreater(budgets[0], 20, 'Upload was capped to ten seconds despite available global budget')

    def test_slow_dns_cannot_exceed_request_budget(self):
        _, registry, remote = self.modules()
        from unittest.mock import patch
        original = registry.socket.getaddrinfo
        def delayed(host, *args, **kwargs):
            time.sleep(1)
            return original('127.0.0.1', *args, **kwargs)
        client = remote.Client(dict(url='http://slow.test:1', token='secret'))
        started = time.monotonic()
        with patch.object(registry.socket, 'getaddrinfo', side_effect=delayed):
            with self.assertRaises(remote.RemoteError):
                client.request('GET', '/v1/status', timeout=.1)
        self.assertLess(time.monotonic()-started, .5)

    def test_trickling_response_cannot_extend_request_deadline(self):
        _, _, remote = self.modules()
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        class SlowHandler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Length', '1024')
                self.end_headers()
                try:
                    for _ in range(1024):
                        self.wfile.write(b' ')
                        self.wfile.flush()
                        time.sleep(.02)
                except (BrokenPipeError, ConnectionError):
                    pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), SlowHandler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        client = remote.Client(dict(url='http://127.0.0.1:'+str(server.server_port), token='secret'))
        started = time.monotonic()
        with self.assertRaises(remote.RemoteError):
            client.request('GET', '/v1/status', timeout=.15)
        self.assertLess(time.monotonic()-started, .6)

    def test_restart_and_result_retention_keep_attempt_tombstones(self):
        agent, _, _ = self.modules()
        root = self.root/'retention-agent'
        service = agent.AgentService(root, 'test-secret-1234567890', workers=1)
        self.addCleanup(service.close)
        snapshot = Snapshot.create(bars([(105,115,95,105)]), root=self.root)
        with open(snapshot.path, 'rb') as stream:
            service.put_snapshot(snapshot.digest, stream, Path(snapshot.path).stat().st_size)
        for i in range(257):
            record = dict(attempt='old'+str(i), snapshot=snapshot.digest, engine=agent.engine_fingerprint(),
                          protocol=1, status='completed', rows=[dict(id=i)], stats={}, payload_hash='old', error=None)
            service.attempts[record['attempt']] = record
        payload = dict(protocol=1, engine=agent.engine_fingerprint(), snapshot=snapshot.digest,
                       settings=config(), tasks=[dict(id=1, parameters={}, stage='train')], seconds=1)
        service.submit('current', payload)
        service.close()
        self.assertEqual(service.poll('old0')['status'], 'archived')
        self.assertEqual(service.poll('old0')['completed_count'], 1)
        self.assertEqual(service.poll('old0')['rows'], [])
        restored = agent.AgentService(root, 'test-secret-1234567890', workers=1)
        self.addCleanup(restored.close)
        self.assertEqual(restored.poll('old0')['status'], 'archived')

    def test_restarted_agent_does_not_reexecute_durable_attempt(self):
        agent, _, _ = self.modules()
        root = self.root/'restarted-agent'
        (root/'attempts').mkdir(parents=True)
        record = dict(attempt='original', snapshot='0'*64, engine=agent.engine_fingerprint(),
                      protocol=1, status='running', rows=[], stats={}, payload_hash='old', error=None)
        (root/'attempts'/'original.json').write_text(json.dumps(record))
        service = agent.AgentService(root, 'test-secret-1234567890', workers=1)
        self.addCleanup(service.close)
        self.assertEqual(service.poll('original')['status'], 'interrupted')
        self.assertEqual(service.status()['active_attempt'], None)

    def test_cancel_is_durable_and_same_attempt_never_restarts(self):
        agent, _, remote, service, node = self.start()
        client = remote.Client(node)
        snapshot = Snapshot.create(bars([(105,115,95,105)]*10000), root=self.root)
        client.upload(snapshot.path, snapshot.digest)
        payload = dict(protocol=1, engine=agent.engine_fingerprint(), snapshot=snapshot.digest,
                       settings=config(), tasks=[dict(id=i, parameters={}, stage='train') for i in range(10)], seconds=20)
        client.request('POST', '/v1/attempts/cancelme', payload)
        reply = client.request('POST', '/v1/attempts/cancelme/cancel', {})
        for _ in range(100):
            reply = client.request('GET', '/v1/attempts/cancelme')
            if reply['status'] not in ('queued', 'running'):
                break
            time.sleep(.03)
        self.assertEqual(reply['status'], 'cancelled')
        self.assertLess(len(reply['rows']), 10)
        self.assertEqual(client.request('POST', '/v1/attempts/cancelme', payload)['status'], 'cancelled')
        self.assertTrue((service.root/'attempts'/'cancelme.json').exists())


if __name__ == '__main__':
    unittest.main()
