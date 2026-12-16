"""Character-plate acceptance: owner checks, promotion, approval, attempts. Standard library only."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import relay_chat as chat
import relay_worker as w
import plate_approve as pa
import plate_check as pc

RECIPE = BASE / 'recipes/character-plate-accept.json'
CONTRACT = BASE / 'fixtures/character-plate-demo/contract.json'
POSES = ['idle', 'walk_a', 'walk_b', 'jump']


def chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)


def write_png(path, w_, h, px, channels=4, depth=8, ctype=None, interlace=0):
    """px(x, y) returns a tuple of `channels` ints. Filter type 0 on every row."""
    ctype = ctype if ctype is not None else (6 if channels == 4 else 2)
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w_):
            raw += bytes(px(x, y))
    ihdr = struct.pack('>IIBBBBB', w_, h, depth, ctype, 0, 0, interlace)
    data = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(bytes(raw)))
            + chunk(b'IEND', b''))
    Path(path).write_bytes(data)


def blob_scene(blobs, background=None):
    """Transparent canvas with solid opaque blobs (x0, y0, x1, y1); optional opaque background function."""
    def px(x, y):
        for x0, y0, x1, y1 in blobs:
            if x0 <= x < x1 and y0 <= y < y1:
                return (200, 40, 40, 255)
        return background(x, y) if background else (0, 0, 0, 0)
    return px


def cell_blobs(count):
    """One 80x120 blob per 256-px cell, centred, for the first `count` cells."""
    return [(88 + 256 * k, 68, 168 + 256 * k, 188) for k in range(count)]


def sha_of(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Plate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root = base / 'run-session'
        self.root.mkdir()
        self.work = self.root / 'work'
        self.work.mkdir()
        self.plate_root = base / 'plates'
        self.inbox = self.plate_root / 'inbox' / 'demo-4pose'
        self.inbox.mkdir(parents=True)
        self.r = w.read(RECIPE)
        for s in self.r['sources']:
            p = self.work / s['destination']
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(BASE / s['relay_relative'], p)
        w.write(self.work / 'plate_paths.json', {'inbox': str(self.inbox)})
        patcher = patch.dict(w.CFG, {'plate_root': str(self.plate_root)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def intake(self):
        p = subprocess.run([sys.executable, '-I', '-B', 'plate_check.py', 'intake'], cwd=str(self.work),
                           capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def submit(self, text=None):
        (self.work / 'submission.md').write_text(text or (
            'Four poses idle, walk_a, walk_b and jump, one figure per cell of the 4x1 grid, '
            'transparent background, each checked against the contract before submitting.'))

    def finish(self):
        with patch.dict(os.environ, PATH=os.pathsep.join(
                [str(Path(sys.executable).parent), str(w.GIT), os.environ['PATH']])):
            return w.finish_work(self.r, self.root, self.work, w.limits(self.r))

    def check_output(self, res, check_id):
        return next(c['output_tail'] for c in res['checks'] if c['id'] == check_id)

    def run_inbox(self, png_path_map):
        for name, make in png_path_map.items():
            make(self.inbox / name)
        code, out = self.intake()
        self.assertEqual(code, 0, out)
        self.submit()
        return self.finish()

    def test_a_compliant_plate_is_pending_owner_review_and_promoted(self):
        res = self.run_inbox({'plate_01.png': lambda p: write_png(
            p, 1024, 256, blob_scene(cell_blobs(4)))})
        self.assertTrue(res['verified'], res)
        self.assertEqual(res['failed_checks'], [])
        dest = Path(res['promoted_path'])
        self.assertTrue((dest / 'plate_01.png').is_file())
        self.assertTrue((dest / 'plate-receipt.json').is_file())
        self.assertIn(self.plate_root / 'review-pending', dest.parents)
        self.assertFalse((self.plate_root / 'approved').exists())
        receipt = w.read(dest / 'plate-receipt.json')
        self.assertEqual(receipt['status'], 'ACCEPTED_PENDING_OWNER_REVIEW')
        self.assertEqual(receipt['files'], {'plate_01.png': sha_of(dest / 'plate_01.png')})
        self.assertEqual(receipt['contract_sha256'], w.sha(CONTRACT))
        self.assertEqual(receipt['reference_sha256'], '0' * 64)
        self.assertEqual(receipt['needs_owner_review'], ['identity_vs_reference', 'pose_correctness'])
        self.assertEqual(w.receipt_status(self.r, True), 'ACCEPTED_PENDING_OWNER_REVIEW')
        self.assertEqual(w.receipt_status(dict(self.r, owner_review=[]), True), 'VERIFIED')
        self.assertEqual(w.receipt_status(self.r, False), 'INCOMPLETE')

    def test_b_three_figures_fail_pose_count(self):
        res = self.run_inbox({'plate_01.png': lambda p: write_png(
            p, 1024, 256, blob_scene(cell_blobs(3)))})
        self.assertFalse(res['verified'])
        self.assertIn('pose_count', res['failed_checks'])
        self.assertIn('POSE_COUNT_WRONG', self.check_output(res, 'pose_count'))
        self.assertNotIn('promoted_path', res)

    def test_c_wrong_size_fails_canvas(self):
        res = self.run_inbox({'plate_01.png': lambda p: write_png(
            p, 900, 256, blob_scene([(10, 60, 40, 80)]))})
        self.assertFalse(res['verified'])
        self.assertIn('canvas', res['failed_checks'])
        self.assertIn('CANVAS_WRONG', self.check_output(res, 'canvas'))

    def test_d_scenery_background_fails_background(self):
        gradient = lambda x, y: (x % 256, y % 256, 128, 255)
        res = self.run_inbox({'plate_01.png': lambda p: write_png(
            p, 1024, 256, blob_scene(cell_blobs(4), gradient))})
        self.assertFalse(res['verified'])
        self.assertIn('background', res['failed_checks'])
        self.assertIn('BACKGROUND_NOT_TRANSPARENT', self.check_output(res, 'background'))

    def checked_sha(self, check_id, name='plate_01.png'):
        text = (self.root / ('check-%s.out' % check_id)).read_text(encoding='utf-8')
        found = [ln.split(' ') for ln in text.splitlines() if ln.startswith('CHECKED ')]
        found = [p for p in found if len(p) == 3 and p[1] == name]
        self.assertEqual(len(found), 1, text)
        return found[0][2]

    def test_a_swap_after_checks_is_refused(self):
        real = w.run_sh
        shifted = [(x0 + 4, y0, x1 + 4, y1) for x0, y0, x1, y1 in cell_blobs(4)]

        def swap_after_last_check(cmd, cwd, timeout, outf):
            out = real(cmd, cwd, timeout, outf)
            if cmd.endswith('pose_count'):
                write_png(Path(cwd) / 'candidate' / 'plate_01.png', 1024, 256, blob_scene(shifted))
            return out

        write_png(self.inbox / 'plate_01.png', 1024, 256, blob_scene(cell_blobs(4)))
        code, out = self.intake()
        self.assertEqual(code, 0, out)
        self.submit()
        with patch.object(w, 'run_sh', swap_after_last_check):
            res = self.finish()
        self.assertFalse(res['verified'], res)
        self.assertTrue(str(res.get('promote_error', '')).startswith('PLATE_CHANGED_AFTER_CHECKS'), res)
        self.assertFalse((self.plate_root / 'review-pending' / 'demo-4pose' / self.root.name).exists())

    def test_b_promoted_hashes_equal_checked_bytes(self):
        res = self.run_inbox({'plate_01.png': lambda p: write_png(
            p, 1024, 256, blob_scene(cell_blobs(4)))})
        self.assertTrue(res['verified'], res)
        receipt = w.read(Path(res['promoted_path']) / 'plate-receipt.json')
        for cid in ('files', 'canvas', 'background', 'pose_count'):
            self.assertEqual(self.checked_sha(cid), receipt['files']['plate_01.png'], cid)

    def test_attempts_refuse_after_three_runs(self):
        self.assertIsNone(w.recipe_problem(self.r, BASE))
        for _ in range(3):
            w.record_attempts(self.r)
        self.assertIn('PLATE_ATTEMPTS_EXHAUSTED', w.recipe_problem(self.r, BASE))

    def promote_compliant(self):
        res = self.run_inbox({'plate_01.png': lambda p: write_png(p, 1024, 256, blob_scene(cell_blobs(4)))})
        self.assertTrue(res['verified'], res)
        return Path(res['promoted_path'])

    def approver_base(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        (base / 'machine.json').write_text(json.dumps({'plate_root': str(self.plate_root)}), encoding='utf-8')
        return base

    def test_approve_refuses_without_flag(self):
        dest = self.promote_compliant()
        rc = pa.main(['demo-4pose', dest.name], base=self.approver_base())
        self.assertNotEqual(rc, 0)
        self.assertFalse((self.plate_root / 'approved').exists())

    def test_approve_refuses_hash_mismatch(self):
        dest = self.promote_compliant()
        (dest / 'plate_01.png').write_bytes(b'tampered')
        rc = pa.main(['demo-4pose', dest.name, '--i-am-brian'], base=self.approver_base())
        self.assertNotEqual(rc, 0)
        self.assertFalse((self.plate_root / 'approved').exists())

    def test_approve_copies_after_hash_check(self):
        dest = self.promote_compliant()
        rc = pa.main(['demo-4pose', dest.name, '--i-am-brian'], base=self.approver_base())
        self.assertEqual(rc, 0)
        out = self.plate_root / 'approved' / 'demo-4pose' / dest.name
        self.assertEqual(sha_of(out / 'plate_01.png'), sha_of(dest / 'plate_01.png'))
        approval = w.read(out / 'approval.json')
        self.assertEqual(approval['approver'], 'Brian')
        self.assertEqual(approval['files'], {'plate_01.png': sha_of(out / 'plate_01.png')})


class Refusals(unittest.TestCase):
    def test_plate_fields_refused_outside_character_plate(self):
        coding = w.read(BASE / 'recipes/coding-fixture-01.json')
        for extra in ({'promote': True}, {'owner_review': ['identity_vs_reference']}):
            with self.subTest(extra=extra):
                self.assertIn('PLATE_FIELDS_WRONG_DOMAIN', w.recipe_problem(dict(coding, **extra), BASE))

    def test_plate_root_missing(self):
        cfg = {k: v for k, v in w.CFG.items() if k != 'plate_root'}
        with patch.object(w, 'CFG', cfg):
            self.assertIn('PLATE_ROOT_MISSING', w.recipe_problem(w.read(RECIPE), BASE))

    def test_recipe_pins_match_files(self):
        r = w.read(RECIPE)
        self.assertEqual(r['domain'], 'character_plate')
        self.assertEqual(r['trusted_script']['file'], 'plate_check.py')
        self.assertEqual(r['trusted_script']['sha256'], w.sha(BASE / 'plate_check.py'))
        contract = [s for s in r['sources'] if s['destination'] == 'contract.json']
        self.assertEqual(contract[0]['sha256'], w.sha(CONTRACT))
        self.assertEqual(r['skill']['sha256'], w.sha(BASE / r['skill']['file']))

    def test_no_recipe_or_check_mentions_approve(self):
        self.assertNotIn('plate_approve', (BASE / 'plate_check.py').read_text(encoding='utf-8'))
        for p in (BASE / 'recipes').glob('*.json'):
            self.assertNotIn('plate_approve', p.read_text(encoding='utf-8'), p.name)

    def test_read_png_rejects_16_bit_and_interlaced(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for kwargs in (dict(depth=16), dict(interlace=1)):
            with self.subTest(kwargs=kwargs):
                path = Path(tmp.name) / 'x.png'
                write_png(path, 8, 8, lambda x, y: (1, 2, 3), channels=3, **kwargs)
                with self.assertRaises(pc.PlateFail) as cm:
                    pc.read_png(path)
                self.assertEqual(cm.exception.code, 'UNSUPPORTED_PNG')

    def test_read_png_gives_rgb_full_alpha(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / 'rgb.png'
        write_png(path, 3, 2, lambda x, y: (x, y, 9), channels=3)
        width, height, rgba = pc.read_png(path)
        self.assertEqual((width, height), (3, 2))
        self.assertEqual(rgba[3::4], bytes([255] * 6))


class ChatStatus(unittest.TestCase):
    def test_pending_owner_review_is_a_note_not_a_stop(self):
        receipt = {'status': 'ACCEPTED_PENDING_OWNER_REVIEW'}
        self.assertIsNone(chat.stop_reason(receipt))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            chat.show_with_reason(receipt)
        out = buf.getvalue()
        self.assertNotIn('STOP_REASON', out)
        self.assertIn('NOTE: mechanical checks passed; owner review pending', out)


if __name__ == '__main__':
    unittest.main()
