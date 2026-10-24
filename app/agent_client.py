"""Fixed-loopback client shared by MCP tools; no second job owner."""
import json
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

ROOT=Path(__file__).resolve().parents[1]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


class LocalClient:
    def __init__(self,port=None):
        self.port=int(port or os.environ.get('SPOTGRID_PORT','8766'))
        if not 1024<=self.port<=65535:raise ValueError('SPOTGRID_PORT must be 1024..65535')
        self.base=f'http://127.0.0.1:{self.port}'
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())

    def service_location(self):
        return dict(workspace=str(ROOT),url=self.base,port=self.port,
                    launchers=dict(bat=str(ROOT/'Start-SpotGrid.bat'),powershell=str(ROOT/'Start-SpotGrid.ps1')))

    def launch_instructions(self):
        return (f'Spot Grid is unavailable at {self.base}. Application workspace: {ROOT}. '
                f'Launch "{ROOT / "Start-SpotGrid.bat"}" (default port 8766), or use an authorized host terminal: '
                f'& "{ROOT / "Start-SpotGrid.ps1"}" -Port {self.port} -NoBrowser. '
                'These are absolute paths; the chat working directory can differ. '
                'MCP does not spawn its UI service; start it independently of the MCP process.')

    def call(self,path,payload=None,query=None):
        if not path.startswith('/api/'):raise ValueError('Only the local research API is allowed')
        if path!='/api/bootstrap':self.health()
        url=self.base+path+('?' + urllib.parse.urlencode(query) if query else '')
        request=urllib.request.Request(url,data=json.dumps(payload,allow_nan=False).encode() if payload is not None else None,
                                       headers={'Content-Type':'application/json'})
        try:
            with self.opener.open(request,timeout=20) as response:return json.load(response)
        except urllib.error.HTTPError as exc:
            body=exc.read().decode('utf-8',errors='replace')
            try:message=json.loads(body).get('error',body)
            except ValueError:message=body[:500]
            raise ValueError(f'Local API {exc.code}: {message}') from exc
        except urllib.error.URLError as exc:
            raise ConnectionError(self.launch_instructions()) from exc

    def health(self):
        result=self.call('/api/bootstrap')
        if not result.get('workspace'):
            raise ValueError('The running UI is an older version. Restart it with Start-SpotGrid.bat.')
        if os.path.normcase(os.path.abspath(result['workspace']))!=os.path.normcase(str(ROOT)):
            raise ValueError('This port belongs to another workspace; use its port or stop it explicitly.')
        return result

    def ensure(self):
        try:
            self.health();return dict(running=True,started=False,**self.service_location())
        except ConnectionError as exc:
            raise ConnectionError(self.launch_instructions()) from exc

    def profile_id(self,venue,symbol):
        profile=next((p for p in self.health()['profiles'] if p['venue']==venue and p['symbol']==symbol),None)
        if not profile:raise ValueError('Add this pair with spotgrid_add_pair before reading its history/volatility')
        return profile['id']
