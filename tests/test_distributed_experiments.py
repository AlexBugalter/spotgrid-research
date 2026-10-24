from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from app import experiments
from app.compute_agent import AgentService,create_server
from app.compute_registry import Registry
from test_simulation import bars,config


class DistributedExperimentTests(unittest.TestCase):
    def test_mixed_local_and_remote_real_processes_match_serial_for_all_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);service=AgentService(root/'agent','test-secret-for-local-node',workers=2)
            http=create_server('127.0.0.1',0,service)
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            registry=Registry(root/'registry')
            registry.add(dict(name='Loopback node',url=f'http://127.0.0.1:{http.server_port}',
                              token='test-secret-for-local-node',slots=2))
            source=bars([(105,115,95,105),(105,120,99,110)]*200)
            ranges={'lower':{'min':90,'max':94,'step':1},'upper':{'min':125,'max':130,'step':1},
                    'intervals':{'min':3,'max':5,'step':1}}
            try:
                for method in ('full','adaptive','genetic'):
                    with self.subTest(method=method):
                        opts=dict(method=method,max_trials=12,time_limit_seconds=30,population_size=6,seed=17)
                        serial=experiments.optimize(source,config(),ranges,options={**opts,'workers':1})
                        with patch('app.compute_registry.Registry',return_value=registry):
                            mixed=experiments.optimize(source,config(),ranges,options={**opts,'workers':2,'use_remote':True})
                        self.assertEqual(serial['rows'],mixed['rows'])
                        self.assertEqual(serial['best_id'],mixed['best_id'])
                        execution=mixed['search']['execution']
                        self.assertEqual(execution['capacity'],4)
                        self.assertEqual(execution['failed_backends'],0)
                        self.assertEqual(len(execution['nodes']),2)
                        self.assertGreaterEqual(len(execution['worker_pids']),2)
                        if method!='full':self.assertEqual(execution['nodes'][1]['uploaded_bytes'],0)
            finally:http.shutdown();http.server_close();service.close();thread.join(timeout=3)


if __name__=='__main__':unittest.main()
