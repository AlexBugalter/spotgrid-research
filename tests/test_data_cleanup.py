import json
import tempfile
import threading
import unittest
from pathlib import Path

from app import reporting
from app import server, cleanup
from app.research import Research


class DataCleanupTests(unittest.TestCase):
    def test_deletes_only_selected_finished_research_files(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root=Path(tmp)/'research';research=Research(None,root)
            selected='a'*32;other='b'*32
            research.jobs[selected]=dict(id=selected,kind='simulation',status='done',created_at='1')
            research.jobs[other]=dict(id=other,kind='simulation',status='done',created_at='2')
            for jid in (selected,other):
                research.path(jid).write_text('{}',encoding='utf-8')
                research.path(jid,'.meta.json').write_text('{}',encoding='utf-8')
            result=research.delete(selected)
            self.assertEqual(result['id'],selected)
            self.assertNotIn(selected,research.jobs)
            self.assertFalse(research.path(selected).exists())
            self.assertFalse(research.path(selected,'.meta.json').exists())
            self.assertTrue(research.path(other).exists())
            self.assertIn(other,research.jobs)

    def test_refuses_to_delete_running_research(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            research=Research(None,Path(tmp)/'research');jid='c'*32
            research.jobs[jid]=dict(id=jid,kind='optimization',status='running',created_at='1')
            research.cancel_flags[jid]=threading.Event()
            research.path(jid,'.meta.json').write_text('{}',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'выполняется'):
                research.delete(jid)
            self.assertTrue(research.path(jid,'.meta.json').exists())

    def test_deletes_only_selected_report_and_refuses_active_report(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root=Path(tmp)/'research';research=Research(None,root)
            selected='d'*32;other='e'*32
            for rid in (selected,other):
                folder=reporting.root(research)/rid;folder.mkdir(parents=True)
                (folder/'meta.json').write_text(json.dumps({'id':rid,'title':rid}),encoding='utf-8')
            result=reporting.delete(research,selected)
            self.assertEqual(result['id'],selected)
            self.assertFalse(reporting.folder(research,selected).exists())
            self.assertTrue(reporting.folder(research,other).exists())
            active='f'*32;research.jobs[active]=dict(id=active,kind='report',status='running')
            research.cancel_flags[active]=threading.Event()
            folder=reporting.folder(research,active);folder.mkdir()
            (folder/'meta.json').write_text('{}',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'выполняется'):
                reporting.delete(research,active)
            self.assertTrue(folder.exists())

    def test_clear_logs_truncates_only_top_level_log_files(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root=Path(tmp);(root/'mcp.log').write_text('service log',encoding='utf-8')
            (root/'notes.txt').write_text('keep',encoding='utf-8')
            nested=root/'nested';nested.mkdir();(nested/'old.log').write_text('keep nested',encoding='utf-8')
            result=cleanup.clear_logs(root)
            self.assertEqual(result['cleared'],1)
            self.assertEqual((root/'mcp.log').read_bytes(),b'')
            self.assertEqual((root/'notes.txt').read_text(encoding='utf-8'),'keep')
            self.assertEqual((nested/'old.log').read_text(encoding='utf-8'),'keep nested')


if __name__=='__main__':unittest.main()


