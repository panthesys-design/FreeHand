import hashlib,json
from pathlib import Path
p=Path('input')
files=sorted(p.glob('*'))
assert [f.name for f in files]==['agent.py','prompt.md']
hashes={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
assert hashes=={'agent.py': '128ce322995704aec2119b51d6b4bc7e32399995bb35f0323557af6eade128f4', 'prompt.md': 'ae0ae9106289b0dc58075609da92b3a833495cd8661663d1cb889e8c78f6d285'}
r={'verified':True,'scope':'pinned Freehand runtime and prompt hashes; actual current-chat MCP/runtime compatibility','files':hashes}
Path('verification.json').write_text(json.dumps(r,indent=2))
print(json.dumps(r))
