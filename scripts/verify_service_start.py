"""Verify independent service survives MCP disconnect and rejects second owners."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import urllib.request

from mcp import Client,StdioServerParameters

ROOT=Path(__file__).resolve().parents[1]


async def main():
    async with Client(StdioServerParameters(command=sys.executable,args=[str(ROOT/'scripts/mcp_entry.py')],cwd=ROOT.parent),read_timeout_seconds=30) as session:
        result=await session.call_tool('spotgrid_ensure_service')
        assert not result.is_error,result
        data=result.structured_content
        assert not data['started'] and data['running'],data
        status=await session.call_tool('spotgrid_status');assert not status.is_error
        assert status.structured_content['workspace']==str(ROOT)
    with urllib.request.urlopen('http://127.0.0.1:8766/api/bootstrap',timeout=5) as response:
        assert json.load(response)['workspace']==str(ROOT)
    # A second port must not obtain a second Research owner or run recover().
    second=subprocess.run([sys.executable,'-m','app.server','--port','8776'],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=10)
    assert second.returncode!=0 and 'already owns this project' in second.stderr,second
    target=ROOT/'artifacts'/'mcp-reports-2026-10-21'/'service-verification.json'
    target.write_text(json.dumps(dict(start=data,second_owner_exit=second.returncode,second_owner_error=second.stderr),ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(data))


if __name__=='__main__':asyncio.run(main())
