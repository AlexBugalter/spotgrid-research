import json
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
from unittest.mock import patch

from app import server, reporting
from app.research import Research


class CleanupRoutesTests(unittest.TestCase):
    def post(self,base,path,payload):
        request=Request(base+path,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','Origin':base},method='POST')
        with urlopen(request,timeout=3) as response:return response.status,json.load(response)

    def test_research_and_report_deletion_routes_keep_artifact_classes_independent(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root=Path(tmp)/'research';research=Research(None,root)
            job='1'*32;research.jobs[job]=dict(id=job,kind='simulation',status='done',created_at='test')
            research.path(job).write_text('{}',encoding='utf-8');research.path(job,'.meta.json').write_text('{}',encoding='utf-8')
            report='2'*32;folder=reporting.folder(research,report);folder.mkdir(parents=True)
            (folder/'meta.json').write_text(json.dumps({'id':report,'title':'Frozen','source_id':job}),encoding='utf-8')
            http=server.LocalHTTPServer(('127.0.0.1',0),server.Handler);thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            try:
                with patch.object(server,'RESEARCH',research):
                    base=f'http://127.0.0.1:{http.server_port}'
                    self.assertEqual(self.post(base,'/api/research/delete',{'id':job})[1]['deleted'],True)
                    self.assertTrue(folder.exists())
                    self.assertEqual(self.post(base,'/api/reports/delete',{'id':report})[1]['deleted'],True)
                    self.assertFalse(folder.exists())
            finally:http.shutdown();http.server_close();thread.join(timeout=3)

    def test_logs_route_truncates_logs_without_touching_other_data(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            data=Path(tmp);logs=data/'logs';logs.mkdir();(logs/'service.log').write_text('log',encoding='utf-8')
            (logs/'readme.txt').write_text('keep',encoding='utf-8');(data/'research.json').write_text('keep',encoding='utf-8')
            http=server.LocalHTTPServer(('127.0.0.1',0),server.Handler);thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            try:
                with patch.object(server.market,'DATA',data):
                    base=f'http://127.0.0.1:{http.server_port}'
                    status,result=self.post(base,'/api/logs/clear',{})
                    self.assertEqual(status,200);self.assertEqual(result,{'cleared':1,'skipped':0})
                self.assertEqual((logs/'service.log').read_bytes(),b'')
                self.assertEqual((logs/'readme.txt').read_text(encoding='utf-8'),'keep')
                self.assertEqual((data/'research.json').read_text(encoding='utf-8'),'keep')
            finally:http.shutdown();http.server_close();thread.join(timeout=3)

    def test_management_controls_are_present(self):
        html=(Path(server.STATIC)/'index.html').read_text(encoding='utf-8')
        script=(Path(server.STATIC)/'management.js').read_text(encoding='utf-8')
        for item in ('tab-management','researchCleanupBody','reportCleanupBody','clearLogs'):
            self.assertIn(item,html)
        self.assertIn('/api/research/delete',script);self.assertIn('/api/reports/delete',script);self.assertIn('/api/logs/clear',script)


if __name__=='__main__':unittest.main()
