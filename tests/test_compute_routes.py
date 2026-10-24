import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request,urlopen
from unittest.mock import patch
from app import server
from app.compute_registry import Registry


class ComputeRoutesTests(unittest.TestCase):
    def test_registry_routes_redact_secret_and_preserve_node_edits(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            registry=Registry(folder)
            http=server.LocalHTTPServer(('127.0.0.1',0),server.Handler)
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            base=f'http://127.0.0.1:{http.server_port}'
            def call(path,data=None):
                request=Request(base+path,data=json.dumps(data).encode() if data is not None else None,
                    headers={'Content-Type':'application/json','Origin':base})
                with urlopen(request,timeout=5) as response:return json.load(response)
            try:
                with patch.object(server,'COMPUTE_REGISTRY',registry,create=True):
                    node=call('/api/compute/agents/add',dict(name='Test PC',url='http://127.0.0.1:8901',
                        token='never-return-this-secret',slots=2))
                    self.assertNotIn('token',node)
                    listing=call('/api/compute/agents')
                    self.assertEqual(listing['nodes'][0]['id'],node['id'])
                    self.assertIn('logical_processors',listing['local'])
                    edited=call('/api/compute/agents/update',{'id':node['id'],'enabled':False,'slots':1})
                    self.assertFalse(edited['enabled'])
                    self.assertNotIn('token',edited)
                    self.assertEqual(call('/api/compute/agents/delete',{'id':node['id']})['deleted'],node['id'])
                    self.assertEqual(call('/api/compute/agents')['nodes'],[])
            finally:http.shutdown();http.server_close();thread.join(timeout=3)


if __name__=='__main__':unittest.main()
