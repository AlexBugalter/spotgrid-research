"""Lossless immutable OHLCV snapshots and bounded local candidate execution.

Only the coordinator selects candidates. A spawned worker maps the snapshot once
and runs the unchanged sequential simulator for each assigned candidate.
"""
from collections.abc import Sequence
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
import hashlib
import math
import mmap
import multiprocessing
import operator
import os
from pathlib import Path
import struct
import tempfile
import time

from .simulation import Cancelled, simulate


_MAGIC = b'SGBARS01'
_HEADER = struct.Struct('<8sQ')
_RECORD = struct.Struct('<q5dqB')
_PRICES = ('open', 'high', 'low', 'close', 'volume')


class SnapshotError(ValueError):
    """Malformed candle transport data, never an invalid trading candidate."""


@dataclass(frozen=True)
class Snapshot:
    path: str
    digest: str

    @classmethod
    def create(cls, bars, root=None):
        """Write complete records without converting integer timestamps to floats."""
        if root is not None:
            Path(root).mkdir(parents=True, exist_ok=True)
        handle, path = tempfile.mkstemp(prefix='spotgrid-bars-', suffix='.bin', dir=root)
        try:
            with os.fdopen(handle, 'w+b') as output:
                output.write(_HEADER.pack(_MAGIC, 0))
                count = 0
                for bar in bars:
                    flags = (1 | (2 if bar['complete'] else 0)) if 'complete' in bar else 0
                    output.write(_RECORD.pack(operator.index(bar['t']),
                        *(bar[key] for key in _PRICES), operator.index(bar['seconds']), flags))
                    count += 1
                output.seek(0)
                output.write(_HEADER.pack(_MAGIC, count))
                output.flush()
                output.seek(0)
                digest = hashlib.file_digest(output, 'sha256').hexdigest()
            return cls(str(Path(path).resolve()), digest)
        except BaseException:
            Path(path).unlink(missing_ok=True)
            raise

    def close(self):
        """Delete an owned snapshot after all worker mappings have been closed."""
        Path(self.path).unlink(missing_ok=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class MappedBars(Sequence):
    """Read-only, lazily decoded candle sequence backed by an mmap."""
    def __init__(self, path):
        self._file = open(path, 'rb')
        self._map = None
        try:
            size = os.fstat(self._file.fileno()).st_size
            if size < _HEADER.size:
                raise SnapshotError('Invalid candle snapshot header')
            self._map = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ)
            magic, self._count = _HEADER.unpack_from(self._map)
            if magic != _MAGIC or size != _HEADER.size + self._count * _RECORD.size:
                raise SnapshotError('Invalid or truncated candle snapshot')
        except BaseException:
            self.close()
            raise

    def __len__(self):
        return self._count

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(self._count))]
        index = operator.index(index)
        if index < 0:
            index += self._count
        if not 0 <= index < self._count:
            raise IndexError('Candle index out of range')
        t, opening, high, low, closing, volume, seconds, flags = _RECORD.unpack_from(
            self._map, _HEADER.size + index * _RECORD.size)
        if flags not in (0, 1, 3):
            raise SnapshotError('Invalid candle snapshot flags')
        bar = dict(t=t, open=opening, high=high, low=low, close=closing,
                   volume=volume, seconds=seconds)
        if flags & 1:
            bar['complete'] = bool(flags & 2)
        return bar

    def close(self):
        if self._map is not None:
            self._map.close()
            self._map = None
        if self._file is not None:
            self._file.close()
            self._file = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


_worker_bars = None
_worker_settings = None
_worker_cancel = None


def _initialize_worker(path, settings, cancel):
    global _worker_bars, _worker_settings, _worker_cancel
    _worker_bars = MappedBars(path)
    _worker_settings = settings
    _worker_cancel = cancel
    # multiprocessing finalizers run even though workers do not run atexit.
    from multiprocessing.util import Finalize
    Finalize(_worker_bars, _worker_bars.close, exitpriority=10)


def _evaluate_worker(task):
    parameters = task['parameters']
    if _worker_cancel.is_set():
        return None, os.getpid()
    try:
        result = simulate(_worker_bars, {**_worker_settings, **parameters},
                          details=False, cancel=_worker_cancel.is_set)
        row = dict(task, valid=True, metrics=result['metrics'], error=None)
    except Cancelled:
        row = None
    except SnapshotError:
        raise
    except ValueError as exc:
        row = dict(task, valid=False, metrics=None, error=str(exc))
    return row, os.getpid()


class LocalPool:
    """Spawn-safe executor with at most one outstanding task per worker.

    Callbacks receive completed rows promptly; evaluate returns them in submitted
    order. Cancellation never fabricates invalid candidates. Statistics are kept
    outside candidate rows, preserving sequential/parallel row equality.
    """
    def __init__(self, snapshot_path, settings, workers):
        if isinstance(workers, bool):
            raise ValueError('Worker count must be an integer, not a boolean')
        workers = operator.index(workers)
        if not 0 <= workers <= 61:
            raise ValueError('Worker count must be between 0 and 61')
        self.capacity = workers or min(61, (getattr(os, 'process_cpu_count', os.cpu_count)() or 1))
        self.snapshot_path = str(snapshot_path)
        self.settings = dict(settings)
        self._context = multiprocessing.get_context('spawn')
        self._executor = None
        self._cancel = None
        self._closed = False
        self._evaluating = False
        self._pids = set()
        self._submitted = self._completed = self._cancelled = 0

    def _start(self):
        if self._closed:
            raise RuntimeError('LocalPool is closed')
        if self._executor is None:
            # Validate once in the coordinator, so a malformed input is an
            # infrastructure error rather than a ValueError trading result.
            with MappedBars(self.snapshot_path):
                pass
            self._cancel = self._context.Event()
            self._executor = ProcessPoolExecutor(max_workers=self.capacity,
                mp_context=self._context, initializer=_initialize_worker,
                initargs=(self.snapshot_path, self.settings, self._cancel))

    def __enter__(self):
        self._start()
        return self

    def __exit__(self, *exc):
        self.close()

    def stats(self):
        return dict(capacity=self.capacity, worker_pids=sorted(self._pids),
                    submitted=self._submitted, completed=self._completed,
                    cancelled=self._cancelled)

    def _shutdown(self):
        """Bound shutdown even if a simulator call cannot cooperate promptly."""
        executor, self._executor = self._executor, None
        if executor is None:
            return
        self._cancel.set()
        # Python <3.14 has no public terminate_workers. Capture process handles
        # before shutdown, which clears the executor's process collection.
        processes = list((getattr(executor, '_processes', None) or {}).values())
        manager = getattr(executor, '_executor_manager_thread', None)
        executor.shutdown(wait=False, cancel_futures=True)
        deadline = time.perf_counter() + 0.5
        for process in processes:
            process.join(max(0, deadline-time.perf_counter()))
        forced = False
        for process in processes:
            if process.is_alive():
                process.terminate()
                forced = True
        deadline = time.perf_counter() + 0.5
        for process in processes:
            process.join(max(0, deadline-time.perf_counter()))
            if process.is_alive():
                process.kill()
                forced = True
        # Windows termination is asynchronous. Reap killed children before
        # allowing their immutable snapshot mappings to be unlinked.
        deadline = time.perf_counter() + 0.5
        for process in processes:
            process.join(max(0, deadline-time.perf_counter()))
        survivors = [process.pid for process in processes if process.is_alive()]
        if survivors:
            raise RuntimeError(f'Local worker shutdown did not finish: {survivors}')
        # Worker exit and delivery of its queued result are separate events.
        # Drain the manager within a bound before the final Future harvest.
        if manager is not None:
            manager.join(timeout=.5)
            if manager.is_alive():
                raise RuntimeError('Local worker shutdown result collection did not finish')
        return forced

    def close(self):
        self._closed = True
        self._shutdown()

    def evaluate(self, tasks, cancel=lambda:False, remaining_seconds=120, on_result=None):
        if self._evaluating:
            raise RuntimeError('LocalPool.evaluate may not run concurrently')
        seconds = float(remaining_seconds)
        if not math.isfinite(seconds):
            raise ValueError('Remaining time must be finite')
        if self._closed:
            raise RuntimeError('LocalPool is closed')
        deadline = time.perf_counter() + max(0, seconds)
        if cancel() or seconds <= 0:
            return []
        self._start()
        self._evaluating = True
        pending = {}
        completed = {}
        task_iterator = iter(enumerate(tasks))
        exhausted = False
        interrupted = False

        def collect(done, forced=False):
            for future in sorted(done, key=lambda f:pending[f]):
                index = pending.pop(future)
                if future.cancelled():
                    self._cancelled += 1
                    continue
                if forced and isinstance(future.exception(), BrokenProcessPool):
                    # Deliberately terminated unfinished work is cancelled;
                    # unrelated worker failures still propagate below.
                    self._cancelled += 1
                    continue
                row, pid = future.result()
                self._pids.add(pid)
                if row is None:
                    self._cancelled += 1
                else:
                    completed[index] = row
                    self._completed += 1
                    if on_result is not None:
                        on_result(row)

        try:
            while pending or not exhausted:
                collect([f for f in pending if f.done()])
                if cancel() or time.perf_counter() >= deadline:
                    interrupted = True
                    break
                while not exhausted and len(pending) < self.capacity:
                    if cancel() or time.perf_counter() >= deadline:
                        interrupted = True
                        break
                    try:
                        index, task = next(task_iterator)
                    except StopIteration:
                        exhausted = True
                        break
                    future = self._executor.submit(_evaluate_worker, dict(task))
                    pending[future] = index
                    self._submitted += 1
                if interrupted:
                    break
                if pending:
                    done, _ = wait(pending, timeout=min(.025, max(0, deadline-time.perf_counter())),
                                   return_when=FIRST_COMPLETED)
                    collect(done)
            if interrupted:
                self._cancel.set()
                for future in pending:
                    future.cancel()
                # Accept actual completions racing the stop signal; no new work
                # is submitted. Cooperative workers normally leave in one poll.
                grace = time.perf_counter()+.5
                while pending and time.perf_counter() < grace:
                    done, _ = wait(pending, timeout=.025, return_when=FIRST_COMPLETED)
                    collect(done)
                forced = self._shutdown()
                # shutdown can deliver final successful results after the
                # cooperative grace window. Persist those before counting only
                # genuinely unfinished work as cancelled.
                collect([future for future in pending if future.done()], forced=forced)
                self._cancelled += len(pending)
            return [completed[index] for index in sorted(completed)]
        except BaseException:
            self._shutdown()
            raise
        finally:
            self._evaluating = False
