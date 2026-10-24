"""Install only this project's two skills and named stdio MCP registration."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
SKILLS=('spotgrid-research','spotgrid-report')


def install_skills():
    destination=Path.home()/'.agents'/'skills'
    manifest=ROOT/'agent-access'/'installed-skills.json'
    recorded=json.loads(manifest.read_text(encoding='utf-8')) if manifest.is_file() else {}
    installed=[]
    for name in SKILLS:
        source=ROOT/'skills'/name;target=destination/name
        location=source/'references'/'local-service.json'
        location.parent.mkdir(parents=True,exist_ok=True)
        location.write_text(json.dumps(dict(workspace=str(ROOT),url='http://127.0.0.1:8766',port=8766,
            launchers=dict(bat=str(ROOT/'Start-SpotGrid.bat'),powershell=str(ROOT/'Start-SpotGrid.ps1'))),
            ensure_ascii=False,indent=2),encoding='utf-8')
        if target.exists():
            for file in source.rglob('*'):
                if not file.is_file():continue
                current=target/file.relative_to(source)
                if current.is_file() and file.read_bytes()==current.read_bytes():continue
                if current.exists() and (not current.is_file() or recorded.get(str(current))!=hashlib.sha256(current.read_bytes()).hexdigest()):
                    raise RuntimeError(f'Existing skill differs: {target}. Preserve user edits before updating it.')
            for file in source.rglob('*'):
                if file.is_file():
                    current=target/file.relative_to(source)
                    current.parent.mkdir(parents=True,exist_ok=True)
                    current.write_bytes(file.read_bytes())
        else:shutil.copytree(source,target)
        for file in source.rglob('*'):
            if file.is_file():recorded[str(target/file.relative_to(source))]=hashlib.sha256(file.read_bytes()).hexdigest()
        installed.append(str(target/'SKILL.md'))
    manifest.write_text(json.dumps(recorded,ensure_ascii=False,indent=2),encoding='utf-8')
    return installed


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--register-codex',action='store_true');parser.add_argument('--install-skills',action='store_true')
    args=parser.parse_args()
    python=ROOT/'.venv-mcp'/'Scripts'/'python.exe' if os.name=='nt' else ROOT/'.venv-mcp'/'bin'/'python'
    if not python.is_file():raise RuntimeError('Create .venv-mcp and install requirements-mcp.txt first')
    entry=ROOT/'scripts'/'mcp_entry.py'
    config={'mcpServers':{'spotgrid':{'command':str(python),'args':[str(entry)],'env':{'PYTHONUTF8':'1','SPOTGRID_PORT':'8766'}}}}
    output=ROOT/'agent-access';output.mkdir(exist_ok=True)
    (output/'mcp.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf-8')
    result=dict(config=str(output/'mcp.json'),registered=False,skills=[])
    if args.install_skills:result['skills']=install_skills()
    if args.register_codex:
        codex=shutil.which('codex')
        if not codex and os.name=='nt':
            binaries=list((Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData'/'Local'))/'OpenAI'/'Codex'/'bin').glob('*/codex.exe'))
            if binaries:codex=str(max(binaries,key=lambda p:p.stat().st_mtime))
        if not codex:raise RuntimeError('Codex CLI was not found. Import agent-access/mcp.json in your MCP client or add the server in Codex settings.')
        existing=subprocess.run([codex,'mcp','get','spotgrid','--json'],capture_output=True,text=True,encoding='utf-8',errors='replace')
        if existing.returncode==0:
            data=json.loads(existing.stdout);transport=data.get('transport',data)
            if os.path.normcase(transport.get('command',''))!=os.path.normcase(str(python)) or transport.get('args')!=[str(entry)]:
                raise RuntimeError('An unrelated MCP named spotgrid already exists. It was not overwritten.')
        else:
            added=subprocess.run([codex,'mcp','add','spotgrid','--env','PYTHONUTF8=1','--env','SPOTGRID_PORT=8766','--',str(python),str(entry)],
                                 capture_output=True,text=True,encoding='utf-8',errors='replace')
            if added.returncode:raise RuntimeError(added.stderr or added.stdout)
        verified=subprocess.run([codex,'mcp','get','spotgrid','--json'],capture_output=True,text=True,encoding='utf-8',errors='replace')
        if verified.returncode:raise RuntimeError(verified.stderr)
        result.update(registered=True,registration=json.loads(verified.stdout))
    (output/'installation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=True,indent=2))


if __name__=='__main__':main()
