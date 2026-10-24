from pathlib import Path
import tempfile
import threading
import unittest
from app.compute_agent import AgentService,create_server
from app.execution import Snapshot
from app.remote_execution import RemotePool
from test_simulation import bars,config


class AgentReuseTests(unittest.TestCase):
    def test_same_snapshot_and_settings_reuse_workers_between_packets(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);service=AgentService(root/'agent','test-secret-for-worker-reuse',2)
            http=create_server('127.0.0.1',0,service)
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            node=dict(url=f'http://127.0.0.1:{http.server_port}',token='test-secret-for-worker-reuse',slots=2)
            try:
                with Snapshot.create(bars([(105,115,95,105)]*1200)) as snapshot:
                    with RemotePool(node,snapshot.path,config()) as pool:
                        first=[dict(id=i,parameters={},stage='full') for i in range(8)]
                        self.assertEqual(len(pool.evaluate(first)),8)
                        initial=set(pool.stats()['worker_pids'])
                        self.assertEqual(len(initial),2)
                        second=[dict(id=i,parameters={},stage='full') for i in range(8,12)]
                        self.assertEqual(len(pool.evaluate(second)),4)
                        self.assertEqual(set(pool.stats()['worker_pids']),initial)
                        self.assertEqual(service.status()['completed'],12)
            finally:http.shutdown();http.server_close();service.close();thread.join(timeout=3)


if __name__=='__main__':unittest.main()
