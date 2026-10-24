"""Behavioral checks for immutable candles and spawned local execution."""
import hashlib
import importlib
import importlib.util
import os
from pathlib import Path
import struct
import tempfile
import time
import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import patch

from app.simulation import simulate
from test_simulation import bars, config


def _delayed_candidate(task):
    """Emulate a worker temporarily unable to observe cooperative cancellation."""
    from app import execution
    Path(task['marker']).write_text('started', encoding='utf-8')
    time.sleep(task['delay'])
    run = simulate(execution._worker_bars, execution._worker_settings, details=False)
    return dict(task, valid=True, metrics=run['metrics'], error=None), os.getpid()


class ExecutionTests(unittest.TestCase):
    def engine(self):
        self.assertIsNotNone(importlib.util.find_spec('app.execution'),
                             'Compact snapshots and local process execution are not implemented')
        return importlib.import_module('app.execution')

    def test_snapshot_roundtrip_preserves_int64_and_float64_without_approximation(self):
        execution = self.engine()
        source = [dict(t=2**60+7, seconds=2**42+1, open=1.2345678901234567,
                       high=9.876543210987654, low=0.000000000123456789,
                       close=1.0000000000000002, volume=1234567890.1234567,
                       complete=False),
                  dict(t=-(2**60)+3, seconds=60, open=-0.0, high=1.0,
                       low=0.0, close=0.5, volume=0.0, complete=True),
                  dict(t=0, seconds=1, open=1., high=1., low=1., close=1., volume=1.)]
        with tempfile.TemporaryDirectory() as root:
            snapshot = execution.Snapshot.create(source, root=root)
            self.assertEqual(snapshot.digest, hashlib.sha256(Path(snapshot.path).read_bytes()).hexdigest())
            with execution.MappedBars(snapshot.path) as mapped:
                self.assertEqual(list(mapped), source)
                self.assertEqual(mapped[-1], source[-1])
                self.assertEqual(mapped[::-1], source[::-1])
                self.assertEqual(mapped[1:3], source[1:3])
                for original, restored in zip(source, mapped):
                    for key in ('open', 'high', 'low', 'close', 'volume'):
                        self.assertEqual(struct.pack('<d', original[key]), struct.pack('<d', restored[key]))
                copy = mapped[0]
                copy['open'] = 999
                self.assertEqual(mapped[0], source[0])
                with self.assertRaises(TypeError):
                    mapped[0] = source[1]
                with self.assertRaises(IndexError):
                    _ = mapped[len(source)]
            mapped.close()

    def test_snapshot_digest_is_stable_and_corrupt_or_truncated_files_are_rejected(self):
        execution = self.engine()
        with tempfile.TemporaryDirectory() as root:
            a = execution.Snapshot.create(bars([(105,115,95,105)]), root=root)
            b = execution.Snapshot.create(bars([(105,115,95,105)]), root=root)
            self.assertEqual(a.digest, b.digest)
            self.assertNotEqual(a.path, b.path)
            bad = Path(root) / 'bad.bin'
            bad.write_bytes(Path(a.path).read_bytes()[:-1])
            with self.assertRaises(ValueError):
                execution.MappedBars(bad)
            bad.write_bytes(b'bad-header')
            with self.assertRaises(ValueError):
                execution.MappedBars(bad)

    def test_empty_snapshot_and_slices_are_valid_sequences(self):
        execution = self.engine()
        with tempfile.TemporaryDirectory() as root:
            snapshot = execution.Snapshot.create([], root=root)
            with execution.MappedBars(snapshot.path) as mapped:
                self.assertEqual(len(mapped), 0)
                self.assertEqual(mapped[:], [])
                with self.assertRaises(IndexError):
                    _ = mapped[-1]

    def test_two_spawned_workers_equal_direct_metrics_and_preserve_task_order(self):
        execution = self.engine()
        source = bars([(105,115,95,105),(105,120,99,110)] * 600)
        tasks = [dict(id=i+1, parameters={'intervals':4+i%3}, stage='train', generation=3)
                 for i in range(8)]
        expected = [dict(**task, valid=True,
                         metrics=simulate(source, {**config(), **task['parameters']}, details=False)['metrics'],
                         error=None) for task in tasks]
        with tempfile.TemporaryDirectory() as root:
            snapshot = execution.Snapshot.create(source, root=root)
            with execution.LocalPool(snapshot.path, config(), workers=2) as pool:
                self.assertEqual(pool.capacity, 2)
                self.assertEqual(pool.evaluate(tasks), expected)
                pids = pool.stats()['worker_pids']
                self.assertEqual(len(pids), 2)
                self.assertNotIn(os.getpid(), pids)

    def test_invalid_candidates_have_original_simulator_error(self):
        execution = self.engine()
        tasks = [dict(id=9, parameters={'upper':80}, stage='train')]
        with tempfile.TemporaryDirectory() as root:
            snapshot = execution.Snapshot.create(bars([(105,115,95,105)]), root=root)
            with execution.LocalPool(snapshot.path, config(), 1) as pool:
                rows = pool.evaluate(tasks)
        with self.assertRaises(ValueError) as direct:
            simulate(bars([(105,115,95,105)]), {**config(), 'upper':80}, details=False)
        self.assertEqual(rows, [dict(**tasks[0], valid=False, metrics=None, error=str(direct.exception))])

    def test_cancellation_returns_completed_rows_and_pool_can_be_reused(self):
        execution = self.engine()
        tasks = [dict(id=i+1, parameters={}, stage='train') for i in range(30)]
        with tempfile.TemporaryDirectory() as root:
            snapshot = execution.Snapshot.create(bars([(105,115,95,105)]*2000), root=root)
            with execution.LocalPool(snapshot.path, config(), 2) as pool:
                delivered = []
                start = time.perf_counter()
                rows = pool.evaluate(tasks, cancel=lambda:bool(delivered), on_result=delivered.append)
                elapsed = time.perf_counter()-start
                self.assertGreaterEqual(len(rows), 1)
                self.assertLess(len(rows), len(tasks))
                self.assertTrue(all(r['valid'] for r in rows))
                self.assertEqual([r['id'] for r in rows], sorted(r['id'] for r in rows))
                self.assertEqual(sorted(delivered, key=lambda r:r['id']), rows)
                self.assertLess(elapsed, 8)
                self.assertEqual(pool.stats()['submitted'], pool.stats()['completed']+pool.stats()['cancelled'])
                self.assertEqual(pool.evaluate(tasks[:1])[0]['id'], 1)

    def test_cancel_before_dispatch_and_expired_budget_do_no_work(self):
        execution = self.engine()
        with tempfile.TemporaryDirectory() as root:
            snapshot = execution.Snapshot.create(bars([(105,115,95,105)]), root=root)
            with execution.LocalPool(snapshot.path, config(), 2) as pool:
                task = dict(id=1, parameters={}, stage='train')
                self.assertEqual(pool.evaluate([task], cancel=lambda:True), [])
                self.assertEqual(pool.evaluate([task], remaining_seconds=0), [])
                self.assertEqual(pool.stats()['submitted'], 0)

    def test_corrupt_snapshot_record_is_infrastructure_failure(self):
        execution = self.engine()
        with tempfile.TemporaryDirectory() as root:
            snapshot = execution.Snapshot.create(bars([(105,115,95,105)]), root=root)
            content = bytearray(Path(snapshot.path).read_bytes())
            content[-1] = 255  # Impossible complete flag, while header/size remain correct.
            Path(snapshot.path).write_bytes(content)
            with execution.LocalPool(snapshot.path, config(), 1) as pool:
                with self.assertRaises(ValueError):
                    pool.evaluate([dict(id=1, parameters={}, stage='train')])

    def test_real_worker_death_is_an_infrastructure_exception(self):
        from concurrent.futures.process import BrokenProcessPool
        execution = self.engine()
        with tempfile.TemporaryDirectory() as root:
            snapshot = execution.Snapshot.create(bars([(105,115,95,105)]*5000), root=root)
            with execution.LocalPool(snapshot.path, config(), 1) as pool:
                killed = False
                def kill_once():
                    nonlocal killed
                    if not killed and pool.stats()['submitted']:
                        next(iter(pool._executor._processes.values())).terminate()
                        killed = True
                    return False
                with self.assertRaises(BrokenProcessPool):
                    pool.evaluate([dict(id=1, parameters={}, stage='train')],
                                  cancel=kill_once, remaining_seconds=5)
                self.assertTrue(killed)

    def test_cancellation_preserves_results_completed_during_shutdown(self):
        execution = self.engine()
        task = dict(id=1, parameters={}, stage='train')
        expected = dict(task, valid=True, metrics={'total_pnl':17}, error=None)
        future = Future()
        future.set_running_or_notify_cancel()
        clock = [0.0]
        def fake_wait(futures, **kwargs):
            clock[0] += .3
            return set(), set(futures)
        def shutdown(**kwargs):
            future.set_result((expected, 123))
        executor = SimpleNamespace(submit=lambda *args:future, shutdown=shutdown, _processes={})
        with tempfile.TemporaryDirectory() as root:
            snapshot = execution.Snapshot.create(bars([(105,115,95,105)]), root=root)
            with patch.object(execution, 'ProcessPoolExecutor', return_value=executor), \
                 patch.object(execution.time, 'perf_counter', side_effect=lambda:clock[0]), \
                 patch.object(execution, 'wait', side_effect=fake_wait):
                with execution.LocalPool(snapshot.path, config(), 1) as pool:
                    delivered = []
                    rows = pool.evaluate([task], cancel=lambda:bool(pool.stats()['submitted']),
                                         on_result=delivered.append)
                    self.assertEqual(rows, [expected])
                    self.assertEqual(delivered, [expected])
                    self.assertEqual(pool.stats()['completed'], 1)
                    self.assertEqual(pool.stats()['cancelled'], 0)

    def test_real_late_worker_completion_survives_cancellation_shutdown(self):
        execution = self.engine()
        with tempfile.TemporaryDirectory() as root:
            source = bars([(105,115,95,105)])
            with execution.Snapshot.create(source, root=root) as snapshot:
                with execution.LocalPool(snapshot.path, config(), 1) as pool:
                    task = dict(id=1, parameters={}, stage='train', delay=.7,
                                marker=str(Path(root)/'started'))
                    with patch.object(execution, '_evaluate_worker', _delayed_candidate):
                        rows = pool.evaluate([task], cancel=lambda:Path(task['marker']).exists())
                    self.assertEqual(rows, [dict(task, valid=True, error=None,
                        metrics=simulate(source, config(), details=False)['metrics'])])
                    self.assertEqual(pool.stats()['cancelled'], 0)

    def test_cancel_joins_real_uncooperative_worker_before_snapshot_cleanup(self):
        execution = self.engine()
        with tempfile.TemporaryDirectory() as root:
            with execution.Snapshot.create(bars([(105,115,95,105)]), root=root) as snapshot:
                with execution.LocalPool(snapshot.path, config(), 1) as pool:
                    task = dict(id=1, parameters={}, stage='train', delay=30,
                                marker=str(Path(root)/'started'))
                    processes = []
                    def stop_started_worker():
                        if Path(task['marker']).exists():
                            processes.extend(pool._executor._processes.values())
                            return True
                        return False
                    start = time.perf_counter()
                    with patch.object(execution, '_evaluate_worker', _delayed_candidate):
                        self.assertEqual(pool.evaluate([task], cancel=stop_started_worker), [])
                    self.assertTrue(processes)
                    self.assertTrue(all(not process.is_alive() for process in processes))
                    self.assertEqual(pool.stats()['cancelled'], 1)
                    self.assertLess(time.perf_counter()-start, 5)

    def test_shutdown_reaps_asynchronous_kill_before_returning(self):
        execution = self.engine()
        state = dict(alive=True, killed=False, joined_after_kill=False)
        def join(timeout):
            if state['killed']:
                state['joined_after_kill'] = True
                state['alive'] = False
        process = SimpleNamespace(pid=123, join=join,
            is_alive=lambda:state['alive'], terminate=lambda:None,
            kill=lambda:state.update(killed=True))
        pool = execution.LocalPool('unused.bin', config(), 1)
        pool._cancel = SimpleNamespace(set=lambda:None)
        pool._executor = SimpleNamespace(shutdown=lambda **kwargs:None, _processes={123:process})
        pool.close()
        self.assertTrue(state['joined_after_kill'])
        self.assertFalse(state['alive'])

    def test_shutdown_reports_worker_that_survives_bounded_kill(self):
        execution = self.engine()
        process = SimpleNamespace(pid=123, join=lambda timeout:None, is_alive=lambda:True,
                                  terminate=lambda:None, kill=lambda:None)
        pool = execution.LocalPool('unused.bin', config(), 1)
        pool._cancel = SimpleNamespace(set=lambda:None)
        pool._executor = SimpleNamespace(shutdown=lambda **kwargs:None, _processes={123:process})
        with self.assertRaisesRegex(RuntimeError, 'shutdown'):
            pool.close()

    def test_windows_worker_capacity_and_booleans_are_validated(self):
        execution = self.engine()
        for invalid in (True, False, -1, 62, 128):
            with self.subTest(workers=invalid), self.assertRaises(ValueError):
                execution.LocalPool('unused.bin', config(), invalid)
        with patch.object(execution.os, 'process_cpu_count', return_value=128, create=True):
            self.assertEqual(execution.LocalPool('unused.bin', config(), 0).capacity, 61)
        self.assertEqual(execution.LocalPool('unused.bin', config(), 61).capacity, 61)

    def test_task_and_worker_failures_propagate_instead_of_invalid_candidate(self):
        execution = self.engine()
        with tempfile.TemporaryDirectory() as root:
            snapshot = execution.Snapshot.create(bars([(105,115,95,105)]), root=root)
            with execution.LocalPool(snapshot.path, config(), 1) as pool:
                with self.assertRaises(KeyError):
                    pool.evaluate([dict(id=1, stage='train')])


if __name__ == '__main__':
    unittest.main()
