"""Owner-only approval of one reviewed character-plate run. Standard library only.

Run from the relay folder by the owner: python plate_approve.py <job_id> <run_folder> --i-am-brian
Copies review-pending/<job_id>/<run_folder> to approved/<job_id>/<run_folder> after re-hashing every file
against plate-receipt.json. Refuses on any mismatch. No recipe or chat command refers to this script.
"""
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
SAFE = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}')
FLAG = '--i-am-brian'
RECEIPT = 'plate-receipt.json'


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def refuse(msg):
    print('REFUSED: ' + msg)
    return 1


def main(argv, base=None):
    base = Path(base) if base is not None else BASE
    if len(argv) != 3 or argv[2] != FLAG:
        return refuse('owner approval needs: plate_approve.py <job_id> <run_folder> ' + FLAG)
    job, run = argv[0], argv[1]
    if not SAFE.fullmatch(job) or not SAFE.fullmatch(run):
        return refuse('job_id and run_folder must be plain names')
    try:
        cfg = json.loads((base / 'machine.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return refuse('machine.json is missing or unreadable')
    if not cfg.get('plate_root'):
        return refuse('machine.json has no plate_root')
    root = Path(cfg['plate_root'])
    src = root / 'review-pending' / job / run
    dst = root / 'approved' / job / run
    if not src.is_dir() or src.is_symlink():
        return refuse('no pending run at review-pending/%s/%s' % (job, run))
    if dst.exists() or dst.is_symlink():
        return refuse('this run is already approved')
    try:
        receipt = json.loads((src / RECEIPT).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return refuse('%s is missing or unreadable' % RECEIPT)
    files = receipt.get('files') if isinstance(receipt, dict) else None
    if receipt.get('status') != 'ACCEPTED_PENDING_OWNER_REVIEW' or not isinstance(files, dict) or not files:
        return refuse('receipt is not a pending owner-review receipt')
    on_disk = {p.name for p in src.iterdir() if p.name != RECEIPT}
    if on_disk != set(files):
        return refuse('files on disk %s differ from the receipt %s' % (sorted(on_disk), sorted(files)))
    for name, want in files.items():
        p = src / name
        if p.is_symlink() or not p.is_file():
            return refuse('%s is not a plain file' % name)
        if sha(p) != want:
            return refuse('%s does not match its receipt hash' % name)
    dst.mkdir(parents=True)
    for name in list(files) + [RECEIPT]:
        shutil.copy2(src / name, dst / name)
    approval = {'approved_at': datetime.now(timezone.utc).isoformat(), 'approver': 'Brian',
                'job_id': job, 'run_folder': run, 'files': {n: sha(dst / n) for n in files},
                'receipt_sha256': sha(dst / RECEIPT)}
    (dst / 'approval.json').write_text(json.dumps(approval, indent=2), encoding='utf-8')
    print('APPROVED %s/%s -> %s' % (job, run, dst))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
