from pathlib import Path
source = Path('source.txt').read_bytes()
Path('answer.txt').write_bytes(source)
import hashlib, json
actual = Path('answer.txt').read_bytes()
if actual != source:
    raise SystemExit(1)
Path('verification.json').write_text(json.dumps({'sha256': hashlib.sha256(actual).hexdigest()}))
