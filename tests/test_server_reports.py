import json
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace
from urllib.request import urlopen
from unittest.mock import patch

from app import server


class ReportFileRouteTests(unittest.TestCase):
    def test_statement_csv_and_pages_are_served_only_from_report_directory(self):
        rid='a'*32
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as target:
            root=Path(target)/'research';folder=root.parent/'reports'/rid;folder.mkdir(parents=True)
            (folder/'statement.csv').write_text('sample',encoding='utf-8')
            (folder/'summary.csv').write_text('summary',encoding='utf-8')
            (folder/'statement-0000.json').write_text(json.dumps([{'row_type':'initial'}]),encoding='utf-8')
            http=server.LocalHTTPServer(('127.0.0.1',0),server.Handler)
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            try:
                with patch.object(server,'RESEARCH',SimpleNamespace(root=root)):
                    base=f'http://127.0.0.1:{http.server_port}/reports/{rid}'
                    with urlopen(base+'/statement.csv',timeout=3) as response:
                        self.assertEqual(response.read(),b'sample')
                    with urlopen(base+'/statement-0000.json',timeout=3) as response:
                        self.assertEqual(json.load(response),[{'row_type':'initial'}])
                    with urlopen(base+'/summary.csv',timeout=3) as response:
                        self.assertEqual(response.read(),b'summary')
            finally:
                http.shutdown();http.server_close();thread.join(timeout=3)


    def test_frozen_reports_use_current_tooltip_assets(self):
        rid='b'*32
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as target:
            root=Path(target)/'research';folder=root.parent/'reports'/rid;folder.mkdir(parents=True)
            (folder/'report.js').write_text('stale js',encoding='utf-8')
            (folder/'report.css').write_text('stale css',encoding='utf-8')
            static=Path(target)/'static';static.mkdir()
            (static/'report.js').write_text('current js with help',encoding='utf-8')
            (static/'report.css').write_text('current css with help',encoding='utf-8')
            http=server.LocalHTTPServer(('127.0.0.1',0),server.Handler)
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            try:
                with patch.object(server,'RESEARCH',SimpleNamespace(root=root)),patch.object(server,'STATIC',static):
                    base=f'http://127.0.0.1:{http.server_port}/reports/{rid}'
                    with urlopen(base+'/report.js',timeout=3) as response:
                        self.assertEqual(response.read(),b'current js with help')
                    with urlopen(base+'/report.css',timeout=3) as response:
                        self.assertEqual(response.read(),b'current css with help')
            finally:
                http.shutdown();http.server_close();thread.join(timeout=3)


if __name__=='__main__':unittest.main()
