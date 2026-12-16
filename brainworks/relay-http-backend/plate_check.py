"""Owner checks for the character-plate-accept recipe (trusted; standard library only).

Run as: python -I -B plate_check.py <intake|list|files|canvas|background|pose_count|skill_usage>
WORK is the folder this script runs from. The worker copies a fresh, hash-pinned copy here before each check.
intake copies contract-named PNGs from the inbox named in plate_paths.json into WORK/candidate and prints a
SKIPPED line for any other inbox entry. list shows the candidate files.
The checks read only WORK/candidate and WORK/contract.json. Chat text is data here, never code.
Every plate-reading check prints CHECKED <name> <sha256> for the exact bytes it parsed; the worker binds promotion
to those hashes.
skill_usage is a NOTES check only: it reads WORK/submission.md and does not prove the skill was followed.
Exit 0 only on a real pass. A failure prints FAIL: <CODE>: <detail> and exits 1.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import zlib
from pathlib import Path

WORK = Path(__file__).resolve().parent
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_DIM = 4096
BORDER = 2
DEFAULT_ALPHA_THRESHOLD = 16
DEFAULT_MIN_BACKGROUND_SHARE = 0.20
DEFAULT_EXTRA_FIGURE_RATIO = 0.5
JOB_RE = re.compile(r'[a-z0-9][a-z0-9_-]{0,79}')
PLATE_RE = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]*\.png')
POSE_RE = re.compile(r'[a-z0-9_]+')
HEX64 = re.compile(r'[0-9a-f]{64}')
# colour type -> channels; allowed bit depths per colour type (PNG spec)
PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
PNG_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}


class PlateFail(Exception):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def read_png(path):
    """Return (width, height, rgba) where rgba is bytes of length w*h*4."""
    path = Path(path)
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise PlateFail('FILE_TOO_LARGE', '%s is %d bytes, limit %d' % (path.name, size, MAX_FILE_BYTES))
    return read_png_bytes(path.read_bytes(), path.name)


def samples(row, n, depth):
    """Integer samples of one scanline: 8-bit values, 16-bit high bytes, or unpacked 1/2/4-bit values."""
    if depth == 8:
        return row[:n]
    if depth == 16:
        return row[0:2 * n:2]
    per = 8 // depth
    mask = (1 << depth) - 1
    return [(row[i // per] >> (8 - depth * (i % per + 1))) & mask for i in range(n)]


def to_rgba(out, width, height, stride, ctype, depth, plte, trns, name):
    if ctype == 6 and depth == 8:
        return bytes(out)
    if ctype == 2 and depth == 8:
        rgba = bytearray(width * height * 4)
        rgba[0::4] = out[0::3]
        rgba[1::4] = out[1::3]
        rgba[2::4] = out[2::3]
        rgba[3::4] = b'\xff' * (width * height)
        return bytes(rgba)
    channels = PNG_CHANNELS[ctype]
    n = width * channels
    mask = (1 << depth) - 1
    rgba = bytearray(width * height * 4)
    pos = 0
    for y in range(height):
        vals = samples(out[y * stride:(y + 1) * stride], n, depth)
        for x in range(width):
            s = vals[x * channels:(x + 1) * channels]
            if ctype == 0:
                g = s[0] * 255 // mask if depth < 8 else s[0]
                px = (g, g, g, 255)
            elif ctype == 4:
                px = (s[0], s[0], s[0], s[1])
            elif ctype == 2:
                px = (s[0], s[1], s[2], 255)
            elif ctype == 6:
                px = (s[0], s[1], s[2], s[3])
            else:
                idx = s[0]
                if 3 * idx + 3 > len(plte):
                    raise PlateFail('PNG_CORRUPT', '%s uses palette index %d but its palette has %d entries'
                                    % (name, idx, len(plte) // 3))
                a = trns[idx] if idx < len(trns) else 255
                px = (plte[3 * idx], plte[3 * idx + 1], plte[3 * idx + 2], a)
            rgba[pos:pos + 4] = bytes(px)
            pos += 4
    return bytes(rgba)


def read_png_bytes(data, name):
    """Parse PNG bytes that were already read, so the checked hash and the parsed pixels are the same bytes."""
    if len(data) > MAX_FILE_BYTES:
        raise PlateFail('FILE_TOO_LARGE', '%s is %d bytes, limit %d' % (name, len(data), MAX_FILE_BYTES))
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise PlateFail('NOT_PNG', '%s has no PNG signature' % name)
    pos, ihdr, idat, seen_iend, plte, trns = 8, None, [], False, None, None
    while pos < len(data) and not seen_iend:
        if pos + 8 > len(data):
            raise PlateFail('PNG_CORRUPT', '%s has a truncated chunk header' % name)
        n = struct.unpack('>I', data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        body_end = pos + 8 + n
        if body_end + 4 > len(data):
            raise PlateFail('PNG_CORRUPT', '%s has a truncated %r chunk' % (name, kind))
        body = data[pos + 8:body_end]
        crc = struct.unpack('>I', data[body_end:body_end + 4])[0]
        if zlib.crc32(kind + body) & 0xffffffff != crc:
            raise PlateFail('PNG_CORRUPT', '%s has a bad CRC in %r chunk' % (name, kind))
        pos = body_end + 4
        if kind == b'IHDR':
            ihdr = body
        elif kind == b'IDAT':
            idat.append(body)
        elif kind == b'PLTE':
            plte = body
        elif kind == b'tRNS':
            trns = body
        elif kind == b'IEND':
            seen_iend = True
    if ihdr is None or len(ihdr) != 13 or not seen_iend or not idat:
        raise PlateFail('PNG_CORRUPT', '%s is missing IHDR, IDAT or IEND' % name)
    width, height = struct.unpack('>II', ihdr[:8])
    depth, ctype, comp, flt, inter = ihdr[8], ihdr[9], ihdr[10], ihdr[11], ihdr[12]
    if (ctype not in PNG_DEPTHS or depth not in PNG_DEPTHS[ctype] or comp != 0 or flt != 0 or inter != 0
            or not (1 <= width <= MAX_DIM and 1 <= height <= MAX_DIM)):
        raise PlateFail('UNSUPPORTED_PNG', '%s: need grey, RGB, palette, grey+alpha or RGBA at a valid bit depth, '
                        'no interlace, 1..%d px; got depth %d, colour type %d, interlace %d, %dx%d'
                        % (name, MAX_DIM, depth, ctype, inter, width, height))
    if trns is not None and ctype != 3:
        raise PlateFail('UNSUPPORTED_PNG', '%s: tRNS on grey or RGB images is not supported' % name)
    if ctype == 3:
        if plte is None or len(plte) % 3 or not 1 <= len(plte) // 3 <= 256:
            raise PlateFail('PNG_CORRUPT', '%s is a palette image without a valid PLTE chunk' % name)
    channels = PNG_CHANNELS[ctype]
    bits = channels * depth
    stride = (width * bits + 7) // 8
    bpp = max(1, bits // 8)
    expected = height * (1 + stride)
    d = zlib.decompressobj()
    try:
        raw = d.decompress(b''.join(idat), expected + 1)
    except zlib.error as exc:
        raise PlateFail('PNG_CORRUPT', '%s has a bad zlib stream: %s' % (name, exc))
    if d.unconsumed_tail or len(raw) > expected:
        raise PlateFail('PNG_TOO_LARGE', '%s has more pixel data than its header allows' % name)
    if len(raw) < expected:
        raise PlateFail('PNG_CORRUPT', '%s has less pixel data than its header allows' % name)
    out = bytearray(height * stride)
    prev = bytearray(stride)
    for y in range(height):
        ft = raw[y * (stride + 1)]
        line = raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)]
        cur = bytearray(stride)
        if ft == 0:
            cur[:] = line
        elif ft == 1:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (line[i] + left) & 255
        elif ft == 2:
            for i in range(stride):
                cur[i] = (line[i] + prev[i]) & 255
        elif ft == 3:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif ft == 4:
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                cur[i] = (line[i] + pred) & 255
        else:
            raise PlateFail('PNG_CORRUPT', '%s has unknown filter type %d' % (name, ft))
        out[y * stride:(y + 1) * stride] = cur
        prev = cur
    return width, height, to_rgba(out, width, height, stride, ctype, depth, plte, trns, name)


def load_contract():
    try:
        c = json.loads((WORK / 'contract.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise PlateFail('CONTRACT_INVALID', 'contract.json is missing or is not JSON')

    def need(ok, what):
        if not ok:
            raise PlateFail('CONTRACT_INVALID', 'contract.json: ' + what)
    need(isinstance(c, dict), 'not an object')
    need(isinstance(c.get('job_id'), str) and JOB_RE.fullmatch(c['job_id']), 'job_id must be a plain id')
    plates = c.get('plates')
    need(isinstance(plates, list) and plates, 'plates must be a non-empty list')
    for p in plates:
        need(isinstance(p, dict) and isinstance(p.get('file'), str) and PLATE_RE.fullmatch(p['file']),
             'each plate needs a plain .png file name')
        poses = p.get('poses')
        need(isinstance(poses, list) and poses and all(isinstance(x, str) and POSE_RE.fullmatch(x) for x in poses)
             and len(set(poses)) == len(poses), 'poses must be unique plain ids')
    names = [p['file'] for p in plates]
    need(len(set(names)) == len(names), 'duplicate plate file')
    canvas, grid = c.get('canvas'), c.get('grid')
    need(isinstance(canvas, list) and len(canvas) == 2 and all(type(v) is int and 1 <= v <= MAX_DIM for v in canvas),
         'canvas must be [width, height]')
    need(isinstance(grid, list) and len(grid) == 2 and all(type(v) is int and v >= 1 for v in grid),
         'grid must be [cols, rows]')
    need(canvas[0] % grid[0] == 0 and canvas[1] % grid[1] == 0, 'canvas must divide evenly into the grid')
    bg = c.get('background')
    need(isinstance(bg, dict) and (bg.get('rule') == 'transparent' or (
        bg.get('rule') == 'flat' and isinstance(bg.get('rgb'), list) and len(bg['rgb']) == 3
        and all(type(v) is int and 0 <= v <= 255 for v in bg['rgb'])
        and type(bg.get('tolerance')) is int and bg['tolerance'] >= 0)), 'background rule must be transparent or flat')
    need(isinstance(c.get('reference_sha256'), str) and HEX64.fullmatch(c['reference_sha256']),
         'reference_sha256 must be 64 hex characters')
    frac = c.get('min_figure_fraction')
    need(isinstance(frac, (int, float)) and not isinstance(frac, bool) and 0 < frac < 1,
         'min_figure_fraction must be between 0 and 1')
    need(type(c.get('max_attempts_per_pose')) is int and c['max_attempts_per_pose'] >= 1,
         'max_attempts_per_pose must be a positive integer')
    at = c.get('alpha_threshold', DEFAULT_ALPHA_THRESHOLD)
    need(type(at) is int and 0 <= at <= 254, 'alpha_threshold must be an integer from 0 to 254')
    ms = c.get('min_background_share', DEFAULT_MIN_BACKGROUND_SHARE)
    need(isinstance(ms, (int, float)) and not isinstance(ms, bool) and 0 <= ms <= 1,
         'min_background_share must be from 0 to 1')
    er = c.get('extra_figure_ratio', DEFAULT_EXTRA_FIGURE_RATIO)
    need(isinstance(er, (int, float)) and not isinstance(er, bool) and 0 < er <= 1,
         'extra_figure_ratio must be above 0 and at most 1')
    for p in plates:
        need(len(p['poses']) == grid[0] * grid[1], 'plate %s needs one pose per grid cell (%d)'
             % (p['file'], grid[0] * grid[1]))
    return c


def check_files(c):
    """Raise unless WORK/candidate holds exactly the contract's plate files (regular files only)."""
    d = WORK / 'candidate'
    got = []
    if d.exists() or d.is_symlink():
        if d.is_symlink() or not d.is_dir():
            raise PlateFail('CANDIDATE_INVALID', 'candidate is not a plain folder')
        for e in os.scandir(d):
            if e.is_symlink() or not e.is_file(follow_symlinks=False):
                raise PlateFail('CANDIDATE_INVALID', '%s is not a plain file' % e.name)
            got.append(e.name)
    want = [p['file'] for p in c['plates']]
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    if missing or extra:
        raise PlateFail('FILES_MISMATCH', 'missing %s extra %s' % (missing, extra))


def read_plates(c):
    """Read each plate file once. Prints CHECKED <name> <sha256> for the exact bytes returned; every
    plate-reading check prints these lines and the worker requires them to agree before promotion."""
    check_files(c)
    out = []
    for p in c['plates']:
        path = WORK / 'candidate' / p['file']
        if path.stat().st_size > MAX_FILE_BYTES:
            raise PlateFail('FILE_TOO_LARGE', '%s is larger than 20 MB' % p['file'])
        data = path.read_bytes()
        print('CHECKED %s %s' % (p['file'], hashlib.sha256(data).hexdigest()))
        out.append((p, data))
    return out


def load_plates(c):
    loaded = []
    for p, data in read_plates(c):
        w_, h_, rgba = read_png_bytes(data, p['file'])
        loaded.append((p, w_, h_, rgba))
    return loaded


def check_files_cmd(c):
    read_plates(c)
    return 'PASS files: candidate holds exactly the contract plate files'


def bg_flags(rule, rgba, thr):
    """1 where a pixel is background under the contract rule, else 0. Transparent: alpha <= alpha_threshold."""
    if rule['rule'] == 'transparent':
        return bytearray(1 if a <= thr else 0 for a in rgba[3::4])
    R, G, B = rule['rgb']
    tol = rule['tolerance']
    return bytearray(1 if max(abs(r - R), abs(g - G), abs(b - B)) <= tol else 0
                     for r, g, b in zip(rgba[0::4], rgba[1::4], rgba[2::4]))


def check_canvas(c):
    cw, ch = c['canvas']
    msgs = []
    for p, w_, h_, _ in load_plates(c):
        if (w_, h_) != (cw, ch):
            raise PlateFail('CANVAS_WRONG', '%s is %dx%d, contract %dx%d' % (p['file'], w_, h_, cw, ch))
        msgs.append('%s is %dx%d' % (p['file'], w_, h_))
    return 'PASS canvas: ' + '; '.join(msgs)


def check_background(c):
    rule = c['background']
    thr = c.get('alpha_threshold', DEFAULT_ALPHA_THRESHOLD)
    min_share = c.get('min_background_share', DEFAULT_MIN_BACKGROUND_SHARE)
    code = 'BACKGROUND_NOT_TRANSPARENT' if rule['rule'] == 'transparent' else 'BACKGROUND_NOT_FLAT'
    msgs = []
    for p, w_, h_, rgba in load_plates(c):
        flags = bg_flags(rule, rgba, thr)
        border_bad = border_n = 0
        for y in range(h_):
            for x in range(w_):
                if x < BORDER or y < BORDER or x >= w_ - BORDER or y >= h_ - BORDER:
                    border_n += 1
                    if not flags[y * w_ + x]:
                        border_bad += 1
        share = sum(flags) / float(w_ * h_)
        if border_bad or share < min_share:
            raise PlateFail(code, '%s: %d of %d border pixels are not background; background share %.1f%% '
                            '(need %.1f%%)' % (p['file'], border_bad, border_n, share * 100, min_share * 100))
        msgs.append('%s background share %.1f%%' % (p['file'], share * 100))
    return 'PASS background (%s): ' % rule['rule'] + '; '.join(msgs)


def cell_pieces(fg, W, x0, y0, cw, ch):
    """Areas of every 8-connected foreground piece inside one cell (iterative flood fill)."""
    seen = bytearray(cw * ch)
    areas = []
    for yy in range(ch):
        for xx in range(cw):
            i = yy * cw + xx
            if seen[i] or not fg[(y0 + yy) * W + x0 + xx]:
                continue
            seen[i] = 1
            stack = [(xx, yy)]
            area = 0
            while stack:
                x, y = stack.pop()
                area += 1
                for ny in (y - 1, y, y + 1):
                    if ny < 0 or ny >= ch:
                        continue
                    for nx in (x - 1, x, x + 1):
                        if nx < 0 or nx >= cw or (nx == x and ny == y):
                            continue
                        j = ny * cw + nx
                        if not seen[j] and fg[(y0 + ny) * W + x0 + nx]:
                            seen[j] = 1
                            stack.append((nx, ny))
            areas.append(area)
    return areas


def classify_cell(areas, min_area, ratio):
    """(figures in the cell, attachments). The largest piece is the figure. Another piece is an extra figure
    if it is at least ratio x the largest; smaller pieces of at least min_area are attachments; specks are ignored."""
    big = sorted((a for a in areas if a >= min_area), reverse=True)
    if not big:
        return 0, 0
    others = big[1:]
    extra = sum(1 for a in others if a >= ratio * big[0])
    attach = len(others) - extra
    return 1 + extra, attach


def check_pose_count(c):
    cols, rows = c['grid']
    cw, ch = c['canvas'][0] // cols, c['canvas'][1] // rows
    min_area = c['min_figure_fraction'] * cw * ch
    rule = c['background']
    thr = c.get('alpha_threshold', DEFAULT_ALPHA_THRESHOLD)
    ratio = c.get('extra_figure_ratio', DEFAULT_EXTRA_FIGURE_RATIO)
    msgs = []
    for p, W, H, rgba in load_plates(c):
        if rule['rule'] == 'transparent':
            fg = bytearray(1 if a > thr else 0 for a in rgba[3::4])
        else:
            fg = bytearray(1 - f for f in bg_flags(rule, rgba, thr))
        for k in range(1, cols):
            x = k * cw - 1
            if any(fg[y * W + x] for y in range(H)):
                raise PlateFail('FIGURE_CROSSES_CELLS', '%s has foreground on the seam at x=%d' % (p['file'], x))
        for k in range(1, rows):
            y = k * ch - 1
            if any(fg[y * W + x] for x in range(W)):
                raise PlateFail('FIGURE_CROSSES_CELLS', '%s has foreground on the seam at y=%d' % (p['file'], y))
        counts, attachments = [], 0
        for row in range(rows):
            for col in range(cols):
                n, a = classify_cell(cell_pieces(fg, W, col * cw, row * ch, cw, ch), min_area, ratio)
                counts.append(n)
                attachments += a
        total = sum(counts)
        if any(n != 1 for n in counts) or total != len(p['poses']):
            raise PlateFail('POSE_COUNT_WRONG', '%s has %d figures in %d cells (cells: %s)'
                            % (p['file'], total, len(counts), ','.join(str(n) for n in counts)))
        msgs.append('%s has %d figures, one per cell (%s), attachments: %d'
                    % (p['file'], total, ','.join(str(n) for n in counts), attachments))
    return 'PASS pose_count: ' + '; '.join(msgs)


def check_skill_usage(c):
    """NOTES check only: submission.md must exist, be at least 15 words and name every pose id. It does not
    prove the skill was followed."""
    f = WORK / 'submission.md'
    if not f.is_file():
        raise PlateFail('SUBMISSION_MISSING', 'submission.md does not exist')
    text = f.read_text(encoding='utf-8', errors='replace')
    words = re.findall(r"[A-Za-z0-9_'-]+", text)
    if len(words) < 15:
        raise PlateFail('SUBMISSION_TOO_SHORT', 'submission.md has %d words, need 15' % len(words))
    poses = [x for p in c['plates'] for x in p['poses']]
    missing = [x for x in poses if not re.search(r'(?<![A-Za-z0-9_])' + re.escape(x) + r'(?![A-Za-z0-9_])', text, re.I)]
    if missing:
        raise PlateFail('SUBMISSION_INCOMPLETE', 'submission.md does not name pose ids %s' % missing)
    return ('PASS skill_usage (notes check only; does not prove the skill was followed): '
            'submission.md names %s (%d words)' % (', '.join(poses), len(words)))


def intake():
    try:
        inbox = Path(json.loads((WORK / 'plate_paths.json').read_text(encoding='utf-8-sig'))['inbox'])
    except (OSError, ValueError, KeyError, TypeError):
        raise PlateFail('INBOX_PATH_MISSING', 'plate_paths.json does not name an inbox')
    if inbox.is_symlink() or not inbox.is_dir():
        raise PlateFail('INBOX_MISSING', 'the inbox folder is missing or is a link')
    c = load_contract()
    allowed = {p['file'] for p in c['plates']}
    keep, skipped = [], []
    for e in sorted(os.scandir(inbox), key=lambda e: e.name):
        if e.name not in allowed:
            skipped.append('SKIPPED %s (not in contract)' % e.name)
            continue
        if e.is_symlink() or not e.is_file(follow_symlinks=False):
            raise PlateFail('INBOX_ENTRY_REFUSED', '%s is not a plain file' % e.name)
        if e.stat(follow_symlinks=False).st_size > MAX_FILE_BYTES:
            raise PlateFail('FILE_TOO_LARGE', '%s is larger than 20 MB' % e.name)
        keep.append(e)
    cand = WORK / 'candidate'
    if cand.is_symlink():
        raise PlateFail('CANDIDATE_INVALID', 'candidate is a link')
    if cand.exists():
        shutil.rmtree(cand)
    cand.mkdir()
    lines = list(skipped)
    for e in keep:
        data = Path(e.path).read_bytes()
        if len(data) > MAX_FILE_BYTES:
            raise PlateFail('FILE_TOO_LARGE', '%s is larger than 20 MB' % e.name)
        (cand / e.name).write_bytes(data)
        lines.append('COPIED %s %d bytes sha256 %s' % (e.name, len(data), hashlib.sha256(data).hexdigest()))
    if not keep:
        lines.append('COPIED nothing: the inbox has no contract plate files')
    print('\n'.join(lines))
    return 0


def list_candidate():
    cand = WORK / 'candidate'
    if not cand.is_dir():
        print('candidate: empty (run intake first)')
        return 0
    for name in sorted(os.listdir(cand)):
        data = (cand / name).read_bytes()
        print('%s %d bytes sha256 %s' % (name, len(data), hashlib.sha256(data).hexdigest()))
    return 0


CHECKS = {'files': check_files_cmd, 'canvas': check_canvas, 'background': check_background,
          'pose_count': check_pose_count, 'skill_usage': check_skill_usage}


def main(argv):
    if len(argv) != 1 or (argv[0] not in CHECKS and argv[0] not in ('intake', 'list')):
        print('FAIL: USAGE: plate_check.py intake|list|' + '|'.join(CHECKS))
        return 1
    try:
        if argv[0] == 'intake':
            return intake()
        if argv[0] == 'list':
            return list_candidate()
        result = CHECKS[argv[0]](load_contract())
        print(result if isinstance(result, str) else 'PASS %s' % argv[0])
        return 0
    except PlateFail as exc:
        print('FAIL: %s: %s' % (exc.code, exc.detail))
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
