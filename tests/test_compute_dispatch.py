import importlib
import importlib.util
import threading
import time
import unittest


class Backend:
    def __init__(self,fail=False):self.capacity=2;self.fail=fail;self.calls=[]
    def evaluate(self,tasks,cancel,remaining_seconds,on_result):
        self.calls.extend(t['id'] for t in tasks)
        result=[]
        for task in tasks:
            if cancel():break
            time.sleep(.003)
            row={**task,'valid':True,'metrics':{'total_pnl':task['id']},'error':None}
            on_result(row);result.append(row)
            if self.fail:raise RuntimeError('Node disconnected')
        return result
    def stats(self):return {'worker_pids':[],'capacity':2}


class DispatchTests(unittest.TestCase):
    def pool(self,backends):
        self.assertIsNotNone(importlib.util.find_spec('app.compute_dispatch'))
        return importlib.import_module('app.compute_dispatch').MixedPool(backends)

    def tasks(self):return [dict(id=i,parameters={},stage='full') for i in range(1,13)]

    def test_mixed_backends_are_used_and_callbacks_run_on_coordinator_thread(self):
        first=Backend();second=Backend();caller=threading.get_ident();callbacks=[]
        with self.pool([first,second]) as pool:
            rows=pool.evaluate(self.tasks(),on_result=lambda r:callbacks.append((r['id'],threading.get_ident())))
        self.assertEqual([r['id'] for r in rows],list(range(1,13)))
        self.assertTrue(first.calls);self.assertTrue(second.calls)
        self.assertEqual(len(callbacks),12)
        self.assertEqual({tid for _,tid in callbacks},{caller})

    def test_unfinished_work_retries_but_completed_results_are_accepted_once(self):
        broken=Backend(fail=True);healthy=Backend();callbacks=[]
        with self.pool([broken,healthy]) as pool:
            rows=pool.evaluate(self.tasks(),on_result=lambda r:callbacks.append(r['id']))
        self.assertEqual([r['id'] for r in rows],list(range(1,13)))
        self.assertEqual(len(callbacks),len(set(callbacks)))
        self.assertEqual(len(broken.calls),2)

    def test_cancel_preserves_completed_work_without_scheduling_whole_queue(self):
        first=Backend();second=Backend();callbacks=[]
        with self.pool([first,second]) as pool:
            rows=pool.evaluate(self.tasks(),cancel=lambda:bool(callbacks),on_result=lambda r:callbacks.append(r['id']))
        self.assertGreater(len(rows),0);self.assertLess(len(rows),12)
        self.assertEqual({r['id'] for r in rows},set(callbacks))


if __name__=='__main__':unittest.main()
