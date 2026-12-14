"""Launch the already installed local Brainworks relay; stdout is MCP protocol."""
import pathlib
import subprocess
import sys
base = pathlib.Path.home() / 'Brainworks-Freehand-Relay-Plugin'
python = base / '.venv' / 'Scripts' / 'python.exe'
server = base / 'server.py'
if not python.is_file() or not server.is_file():
    print('Freehand Relay backend is not installed on this machine. Use the authorized workstation connection or install locally.', file=sys.stderr)
    raise SystemExit(1)
raise SystemExit(subprocess.call([str(python), '-B', str(server)], cwd=str(base)))
