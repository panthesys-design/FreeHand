"""Owner checks for coding-fixture-01. Run as: python -I -B owner_check.py skill_usage|unit|regression

Held by the owner: the worker copies a fresh, hash-pinned copy of this file into work/ right before each check.
The owner never imports or runs chat code in its own process. Chat slugify() runs only in a child probe; the owner
ignores that child's exit code and output except for one nonce-tagged result line, and compares every value itself.
The assertions in HIDDEN are deliberately not part of any source the chat can read. Standard library only.
Exit 0 only when the named check really passed; any other outcome exits non-zero with the reason on stdout.
"""
import ast
import hashlib
import json
import re
import secrets
import subprocess
import sys
from pathlib import Path

WORK = Path(__file__).resolve().parent
TEST_FILE = "tests/test_slugify.py"
TEST_SHA256 = "7146e64eac0dc20abf407ba15f73d853add2eca5b7876aac398e15bfd5823ba8"
MIN_TESTS = 5
HIDDEN = [
    ("Hello World", "hello-world"),
    ("?Hi there", "hi-there"),
    ("!!!Wow!!!", "wow"),
    ("!!!", ""),
    ("---", ""),
    ("   ", ""),
    ("--start", "start"),
    ("end--", "end"),
    ("Python 3.12 Release Notes", "python-3-12-release-notes"),
    ("snake_case_name", "snake-case-name"),
    ("Tab\tand\nnewline", "tab-and-newline"),
    ("UPPER-lower", "upper-lower"),
    ("a", "a"),
    ("  (Draft) Final Report - v2  ", "draft-final-report-v2"),
]

# Runs in a child process only. Reads all of stdin first, then imports the chat's slugify and prints one
# line: the nonce followed by JSON [[out, again], ...]. Exceptions become {"raised": ...} in place of out.
PROBE_CODE = r'''
import json, os, sys
def main():
    data = json.loads(sys.stdin.read())
    nonce = data.pop("nonce")
    inputs = data.pop("inputs")
    sys.path.insert(0, os.getcwd())
    from slugify import slugify
    rows = []
    for x in inputs:
        try:
            out = slugify(x)
            again = slugify(out) if isinstance(out, str) else None
        except Exception as exc:
            out, again = {"raised": repr(exc)}, None
        rows.append([out, again])
    print(nonce + json.dumps(rows, default=repr), flush=True)
main()
'''


def fail(msg):
    print("FAIL: " + msg)
    sys.exit(1)


def tests_unchanged():
    """tests/ holds exactly the pinned test file (bytecode caches ignored)."""
    tdir = WORK / "tests"
    if not tdir.is_dir():
        fail("tests/ is missing")
    names = sorted(p.name for p in tdir.iterdir() if p.name != "__pycache__")
    if names != ["test_slugify.py"]:
        fail("tests/ must contain only test_slugify.py, found %s" % names)
    got = hashlib.sha256((WORK / TEST_FILE).read_bytes()).hexdigest()
    if got != TEST_SHA256:
        fail("%s was changed (sha256 %s)" % (TEST_FILE, got))


def probe(inputs):
    """Return [[out, again], ...] for each input, produced by the chat's slugify in a child process."""
    nonce = secrets.token_hex(16)
    payload = json.dumps({"nonce": nonce, "inputs": inputs})
    try:
        p = subprocess.run([sys.executable, "-I", "-B", "-c", PROBE_CODE], cwd=str(WORK), input=payload,
                           capture_output=True, encoding="utf-8", errors="replace", timeout=60)
        out = p.stdout or ""
    except subprocess.TimeoutExpired:
        fail("probe returned no results (early exit, crash or timeout)")
    line = None
    for ln in out.splitlines():
        if ln.startswith(nonce):
            line = ln
    if line is None:
        fail("probe returned no results (early exit, crash or timeout)")
    try:
        rows = json.loads(line[len(nonce):])
    except ValueError:
        fail("probe returned an unreadable result line")
    if (not isinstance(rows, list) or len(rows) != len(inputs)
            or any(not isinstance(r, list) or len(r) != 2 for r in rows)):
        fail("probe returned a malformed result list (expected %d pairs)" % len(inputs))
    return rows


def _pinned_pair(node):
    """(input, expected) for self.assertEqual(slugify("<str>"), "<str>"), else None."""
    if node.func.attr != "assertEqual" or len(node.args) != 2 or node.keywords:
        return None
    left, right = node.args
    if not (isinstance(left, ast.Call) and isinstance(left.func, ast.Name) and left.func.id == "slugify"
            and len(left.args) == 1 and not left.keywords):
        return None
    arg, want = left.args[0], right
    if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)
            and isinstance(want, ast.Constant) and isinstance(want.value, str)):
        return None
    return arg.value, want.value


def pinned_pairs():
    """Every assertion in the pinned test methods, read with ast; anything unrecognized is a failure."""
    tree = ast.parse((WORK / TEST_FILE).read_text(encoding="utf-8"), filename=TEST_FILE)
    tests = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test")]
    if not tests:
        fail("%s has no test methods" % TEST_FILE)
    pairs = []
    for fn in tests:
        found = 0
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr.startswith("assert"):
                pair = _pinned_pair(node)
                if pair is None:
                    fail("unrecognized assertion in %s at line %d" % (fn.name, node.lineno))
                pairs.append(pair)
                found += 1
        if found == 0:
            fail("test %s has no recognized assertion" % fn.name)
    if len(pairs) < MIN_TESTS:
        fail("expected at least %d pinned assertions, found %d" % (MIN_TESTS, len(pairs)))
    return pairs


def unit():
    tests_unchanged()
    pairs = pinned_pairs()
    rows = probe([x for x, _ in pairs])
    bad = []
    for (given, want), (got, _again) in zip(pairs, rows):
        if got != want:
            bad.append("slugify(%r) -> %r, expected %r" % (given, got, want))
    if bad:
        fail("%d of %d pinned assertions failed:\n  %s" % (len(bad), len(pairs), "\n  ".join(bad)))
    print("PASS unit: %d/%d pinned test assertions checked by the owner" % (len(pairs), len(pairs)))


def regression():
    tests_unchanged()
    rows = probe([given for given, _ in HIDDEN])
    bad = []
    for (given, want), (got, again) in zip(HIDDEN, rows):
        if got != want:
            bad.append("slugify(%r) -> %r, expected %r" % (given, got, want))
        elif again != got:
            bad.append("slugify is not stable on its own output %r" % got)
    if bad:
        fail("%d of %d owner assertions failed:\n  %s" % (len(bad), len(HIDDEN), "\n  ".join(bad)))
    print("PASS regression: %d owner assertions held and tests/ is unchanged" % len(HIDDEN))


def skill_usage():
    """Only confirms notes.md names slugify and the stray-hyphen cause; it does not prove the skill was followed."""
    f = WORK / "notes.md"
    if not f.is_file():
        fail("notes.md does not exist")
    text = f.read_text(encoding="utf-8", errors="replace")
    low = text.lower()
    words = re.findall(r"[A-Za-z0-9_'-]+", text)
    if len(words) < 15 or len(text.strip()) < 80:
        fail("notes.md is too short to explain anything (%d words)" % len(words))
    if "slugify" not in low:
        fail("notes.md does not name the function slugify")
    if not re.search(r"hyphen|dash|\"-\"|'-'", low):
        fail("notes.md does not mention the hyphens that were wrong")
    if not re.search(r"trailing|leading|start|begin|end of|edge|strip|both ends|ends", low):
        fail("notes.md does not say where the stray hyphens were (leading/trailing/ends/strip)")
    print("PASS skill_usage: notes.md names slugify and the stray-hyphen cause (%d words)" % len(words))


CHECKS = {"skill_usage": skill_usage, "unit": unit, "regression": regression}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in CHECKS:
        fail("usage: owner_check.py %s" % "|".join(CHECKS))
    CHECKS[sys.argv[1]]()
