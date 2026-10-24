import tempfile
import unittest
from pathlib import Path
from app import simulation,search
from app.research import Research
from test_simulation import config


class ComputeIdentityTests(unittest.TestCase):
    def test_declared_model_version_does_not_authorize_unknown_engine_reuse(self):
        with tempfile.TemporaryDirectory() as folder:
            research=Research(None,Path(folder));jid='a'*32
            settings=simulation.normalize(config());ranges={'lower':{'min':90,'max':90,'step':1},
                'upper':{'min':130,'max':130,'step':1},'intervals':{'min':3,'max':3,'step':1}}
            old=dict(code_sha256='UNKNOWN-OLD-ENGINE',model=simulation.VERSION,start=0,end=180,
                     base_seconds=60,candles_sha256='same',rules={})
            opts=search.normalize_options({'method':'full'})
            research.jobs[jid]=dict(id=jid,kind='optimization',status='done',created_at='test')
            research.write(research.path(jid),dict(id=jid,kind='optimization',manifest=old,settings=settings,
                ranges=ranges,rank_by='total_pnl',holdout_pct=0,search=opts,rows=[]))
            current={**old,'code_sha256':'NEW-WRAPPER','evaluation_sha256':'CURRENT-ENGINE'}
            payload=dict(ranges=ranges,rank_by='total_pnl',holdout_pct=0)
            self.assertIsNone(research.compatible_previous(current,settings,payload,opts))
            research.engine_identities['UNKNOWN-OLD-ENGINE']='CURRENT-ENGINE'
            self.assertEqual(research.compatible_previous(current,settings,payload,opts)['id'],jid)


if __name__=='__main__':unittest.main()
