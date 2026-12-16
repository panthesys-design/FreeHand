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


def write_raw_png(path, w_, h, ctype, depth, rows, extra=()):
    """Write a PNG from already-packed scanlines (filter 0). extra: (chunk_kind, data) placed before IDAT."""
    raw = bytearray()
    for row in rows:
        raw.append(0)
        raw += row
    ihdr = struct.pack('>IIBBBBB', w_, h, depth, ctype, 0, 0, 0)
    chunks = [chunk(b'IHDR', ihdr)] + [chunk(k, d) for k, d in extra]
    chunks += [chunk(b'IDAT', zlib.compress(bytes(raw), 6)), chunk(b'IEND', b'')]
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' + b''.join(chunks))


def palette_plate(path, W, H, rects):
    """Palette image: index 0 = transparent background (tRNS alpha 0), index 1 = opaque red figure."""
    rows = []
    for y in range(H):
        row = bytearray(W)
        for x in range(W):
            row[x] = 1 if any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in rects) else 0
        rows.append(bytes(row))
    write_raw_png(path, W, H, 3, 8, rows, extra=[(b'PLTE', bytes([0, 0, 0, 200, 40, 40])), (b'tRNS', bytes([0]))])


def rgba16_plate(path, W, H, px):
    """16-bit RGBA: every 8-bit value v is stored as v*257, so the high byte is v."""
    rows = []
    for y in range(H):
        row = bytearray()
        for x in range(W):
            for v in px(x, y):
                row += struct.pack('>H', v * 257)
        rows.append(bytes(row))
    write_raw_png(path, W, H, 6, 16, rows)


def noisy(px):
    """Faint alpha-5 specks scattered over every background pixel, including the border and the seams."""
    def out(x, y):
        v = px(x, y)
        if v[3] == 0 and (x * 7 + y * 13) % 11 == 0:
            return (10, 10, 10, 5)
        return v
    return out


def with_shadows(blobs):
    """Each cell gets its figure plus a detached elliptical shadow (about 16% of the figure, not touching it)."""
    def px(x, y):
        for x0, y0, x1, y1 in blobs:
            if x0 <= x < x1 and y0 <= y < y1:
                return (200, 40, 40, 255)
        for k in range(4):
            if ((x - (128 + 256 * k)) / 50.0) ** 2 + ((y - 204) / 10.0) ** 2 <= 1.0:
                return (60, 60, 60, 255)
        return (0, 0, 0, 0)
    return px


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
        p = subprocess.run([sys.executable, '-I', '-B', 'plate_check.py', 'intake'], cwd=str(self.work), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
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

    def state_path(self):
        return w.plate_state_path(w.read(self.work / 'contract.json'), w.plate_pin(self.r, BASE))

    def test_verified_run_does_not_count_an_attempt(self):
        res = self.run_inbox({'plate_01.png': lambda p: write_png(p, 1024, 256, blob_scene(cell_blobs(4)))})
        self.assertTrue(res['verified'], res)
        self.assertFalse(w.record_attempts(self.r, self.root, self.work, res))
        self.assertFalse(self.state_path().exists())

    def test_empty_candidate_does_not_count_an_attempt(self):
        self.submit()
        res = self.finish()
        self.assertFalse(res['verified'])
        self.assertFalse(w.record_attempts(self.r, self.root, self.work, res))
        self.assertFalse(self.state_path().exists())

    def test_failed_run_counts_and_five_failures_exhaust(self):
        write_png(self.inbox / 'plate_01.png', 1024, 256, blob_scene(cell_blobs(3)))
        code, out = self.intake()
        self.assertEqual(code, 0, out)
        self.submit()
        res = self.finish()
        self.assertFalse(res['verified'])
        self.assertIsNone(w.recipe_problem(self.r, BASE))
        for _ in range(5):
            self.assertTrue(w.record_attempts(self.r, self.root, self.work, res))
        why = w.recipe_problem(self.r, BASE)
        self.assertIn('PLATE_ATTEMPTS_EXHAUSTED', why)
        self.assertIn(str(self.state_path()), why)

    def test_default_attempt_limit_is_five(self):
        self.assertEqual(w.read(CONTRACT)['max_attempts_per_pose'], 5)

    def test_alpha_noise_does_not_fail_a_clean_plate(self):
        res = self.run_inbox({'plate_01.png': lambda p: write_png(
            p, 1024, 256, noisy(blob_scene(cell_blobs(4))))})
        self.assertTrue(res['verified'], res)

    def test_alpha_200_scenery_still_fails(self):
        scenery = lambda x, y: (x % 256, y % 256, 128, 200)
        res = self.run_inbox({'plate_01.png': lambda p: write_png(
            p, 1024, 256, blob_scene(cell_blobs(4), scenery))})
        self.assertFalse(res['verified'])
        self.assertIn('BACKGROUND_NOT_TRANSPARENT', self.check_output(res, 'background'))

    def test_large_figures_pass_with_default_background_share(self):
        big = [(21 + 256 * k, 21, 235 + 256 * k, 235) for k in range(4)]
        res = self.run_inbox({'plate_01.png': lambda p: write_png(p, 1024, 256, blob_scene(big))})
        self.assertTrue(res['verified'], res)

    def test_detached_shadow_is_an_attachment_not_a_figure(self):
        res = self.run_inbox({'plate_01.png': lambda p: write_png(
            p, 1024, 256, with_shadows(cell_blobs(4)))})
        self.assertTrue(res['verified'], res)
        self.assertIn('attachments: 4', self.check_output(res, 'pose_count'))

    def test_two_same_size_figures_in_one_cell_fail(self):
        blobs = cell_blobs(4) + [(172, 68, 252, 188)]
        res = self.run_inbox({'plate_01.png': lambda p: write_png(p, 1024, 256, blob_scene(blobs))})
        self.assertFalse(res['verified'])
        self.assertIn('POSE_COUNT_WRONG', self.check_output(res, 'pose_count'))

    def test_intake_skips_files_not_in_contract(self):
        write_png(self.inbox / 'plate_01.png', 1024, 256, blob_scene(cell_blobs(4)))
        (self.inbox / 'notes.txt').write_text('draft notes')
        write_png(self.inbox / 'old.png', 64, 64, blob_scene([]))
        code, out = self.intake()
        self.assertEqual(code, 0, out)
        self.assertIn('SKIPPED notes.txt (not in contract)', out)
        self.assertIn('SKIPPED old.png (not in contract)', out)
        self.assertEqual(sorted(os.listdir(self.work / 'candidate')), ['plate_01.png'])

    def test_palette_with_trns_plate_passes(self):
        rects = cell_blobs(4)
        res = self.run_inbox({'plate_01.png': lambda p: palette_plate(p, 1024, 256, rects)})
        self.assertTrue(res['verified'], res)

    def test_16_bit_rgba_plate_passes(self):
        res = self.run_inbox({'plate_01.png': lambda p: rgba16_plate(p, 1024, 256, blob_scene(cell_blobs(4)))})
        self.assertTrue(res['verified'], res)

    def test_skill_is_282_and_recipe_says_so(self):
        skill = BASE / 'skills/sprite-working/SKILL.md'
        self.assertEqual(sha_of(skill), 'b149e2d1e106f962d47dcdcf3d429a2fe0c3bdb688bcf1fe41ae5758c86ac546')
        self.assertEqual(skill.stat().st_size, 104380)
        r = w.read(RECIPE)
        self.assertIn('sprite-working 2.82 (bbw-sprite-flow d2bd82f)', r['task'])
        self.assertNotIn('stand-in', r['task'].lower())
        self.assertEqual(r['skill']['sha256'], sha_of(skill))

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

    def test_read_png_rejects_interlaced_and_palette_16_bit(self):
        # 16-bit grey, RGB, grey+alpha and RGBA are now supported; palette at 16 bits is not a valid PNG.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for kwargs in (dict(interlace=1), dict(depth=16, ctype=3)):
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
