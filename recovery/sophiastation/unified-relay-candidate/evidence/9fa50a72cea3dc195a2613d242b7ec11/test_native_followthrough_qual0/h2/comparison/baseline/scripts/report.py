from pathlib import Path
source = Path('source.txt').read_bytes()
Path('answer.txt').write_bytes(source)
