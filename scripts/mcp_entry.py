"""Absolute-path stdio entry point; works from any MCP host working directory."""
from pathlib import Path
import runpy
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
runpy.run_module('app.mcp_server',run_name='__main__')
