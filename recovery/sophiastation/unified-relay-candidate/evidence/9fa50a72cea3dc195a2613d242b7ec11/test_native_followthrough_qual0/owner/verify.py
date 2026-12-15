import hashlib, json, sys
from pathlib import Path
work = Path(sys.argv[-1]) if len(sys.argv)>1 else Path.cwd()
try:
    actual = (work/'answer.txt').read_bytes()
    expected = (work/'source.txt').read_bytes()
    receipt = json.loads((work/'verification.json').read_text())
except (OSError, ValueError):
    sys.exit(1)
sys.exit(0 if actual == expected and receipt.get('sha256') == hashlib.sha256(actual).hexdigest() else 1)
