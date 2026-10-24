import importlib.util
from pathlib import Path
import unittest
import tempfile
import urllib.error
from unittest.mock import patch

from app.agent_client import LocalClient,ROOT


class ClientTests(unittest.TestCase):
    def test_offline_preflight_identifies_launchers_independent_of_chat_directory(self):
        client=LocalClient(8771)
        with tempfile.TemporaryDirectory() as folder,patch('os.getcwd',return_value=folder),patch.object(client,'health',side_effect=ConnectionError('offline')):
            with self.assertRaises(ConnectionError) as raised:client.ensure()
        message=str(raised.exception)
        self.assertIn(str(ROOT/'Start-SpotGrid.bat'),message)
        self.assertIn(str(ROOT/'Start-SpotGrid.ps1'),message)
        self.assertIn('-Port 8771',message)
        self.assertIn('-NoBrowser',message)

    def test_direct_api_offline_error_also_identifies_the_real_workspace(self):
        client=LocalClient()
        with patch.object(client.opener,'open',side_effect=urllib.error.URLError('offline')):
            with self.assertRaises(ConnectionError) as raised:client.health()
        self.assertIn(str(ROOT/'Start-SpotGrid.ps1'),str(raised.exception))

    def test_online_preflight_exposes_workspace_and_absolute_launchers(self):
        client=LocalClient()
        with patch.object(client,'health',return_value={'workspace':str(ROOT)}):result=client.ensure()
        self.assertTrue(result['running'])
        self.assertFalse(result['started'])
        self.assertEqual(result['workspace'],str(ROOT))
        self.assertEqual(result['launchers']['powershell'],str(ROOT/'Start-SpotGrid.ps1'))

    def test_offline_preflight_does_not_spawn_a_child_service(self):
        client=LocalClient()
        with patch.object(client,'health',side_effect=ConnectionError('offline')):
            with self.assertRaisesRegex(ConnectionError,'Start-SpotGrid.bat'):client.ensure()
    def test_two_project_service_owners_are_rejected_and_lock_releases(self):
        from app.service_lock import ServiceLock
        with tempfile.TemporaryDirectory(dir=ROOT/'tests') as target:
            path=Path(target)/'service.lock'
            with ServiceLock(path):
                with self.assertRaises(ValueError):ServiceLock(path).acquire()
            with ServiceLock(path):pass
    def test_port_and_non_api_urls_are_rejected(self):
        for port in (80,70000):
            with self.assertRaises(ValueError):LocalClient(port)
        with self.assertRaises(ValueError):LocalClient().call('https://example.com/')

    def test_other_workspace_or_old_backend_is_not_used(self):
        client=LocalClient()
        for body in ({'version':'0.2'},{'workspace':str(ROOT.parent/'other-project')}):
            with patch.object(client,'call',return_value=body):
                with self.assertRaises(ValueError):client.health()


@unittest.skipUnless(importlib.util.find_spec('mcp'),'MCP schema checks require .venv-mcp')
class SchemaTests(unittest.TestCase):
    def test_invalid_settings_and_unknown_fields_are_not_silently_accepted(self):
        from app.mcp_server import BacktestRequest,OptimizationRequest
        from pydantic import ValidationError
        settings=dict(venue='binance',symbol='ETHBTC',lower=.02,upper=.04,intervals=20,investment=.1)
        base=dict(settings=settings,start='2026-10-14',end='2026-10-19')
        self.assertEqual(BacktestRequest(**base).settings.symbol,'ETHBTC')
        for changes in ({'investment':-1},{'fee_pct':float('nan')},{'venue':'bybit','intervals':300},{'price_tick':.00001}):
            with self.assertRaises(ValidationError):BacktestRequest(**{**base,'settings':{**settings,**changes}})
        with self.assertRaises(ValidationError):
            OptimizationRequest(**base,ranges={'lower':{'min':1,'max':2,'step':0},'upper':{'min':2,'max':3,'step':1},'intervals':{'min':2,'max':4,'step':1}})

    def test_optional_optimization_axes_are_typed_and_trailing_up_is_forbidden(self):
        from app.mcp_server import OptimizationRequest
        from pydantic import ValidationError
        settings=dict(venue='binance',symbol='ETHBTC',lower=.02,upper=.04,intervals=20,investment=.1)
        base=dict(settings=settings,start='2026-10-14',end='2026-10-19')
        ranges={'lower':{'min':.02,'max':.02,'step':.001},'upper':{'min':.04,'max':.04,'step':.001},
                'intervals':{'min':20,'max':20,'step':1},
                'trigger_price':{'min':.025,'max':.03,'step':.005,'include_disabled':True},
                'sell_all_on_stop':True}
        parsed=OptimizationRequest(**base,ranges=ranges)
        self.assertEqual(parsed.ranges.trigger_price.min,.025)
        self.assertTrue(parsed.ranges.sell_all_on_stop)
        with self.assertRaises(ValidationError):OptimizationRequest(**base,ranges={**ranges,'trailing_up':True})
        with self.assertRaises(ValidationError):OptimizationRequest(**base,ranges={**ranges,'surprise':True})

    def test_import_tool_cannot_read_outside_project(self):
        from app.mcp_server import import_csv
        from mcp.server.mcpserver.exceptions import ToolError
        with self.assertRaises(ToolError):import_csv('binance','BTCUSDT',str(ROOT.parent/'private.csv'))


if __name__=='__main__':unittest.main()
