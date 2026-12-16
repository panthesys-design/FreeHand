"""Owner checks for coding-fixture-01. Run as: python -B owner_check.py skill_usage|unit|regression

Held by the owner: the worker copies a fresh, hash-pinned copy of this file into work/ right before each check.
The assertions in HIDDEN are deliberately not part of any source the chat can read. Standard library only.
Exit 0 only when the named check really passed; any other outcome exits non-zero with the reason on stdout.
"""
import hashlib
import re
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


def unit():
    tests_unchanged()
    p = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
                       cwd=str(WORK), stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                       errors="replace", timeout=120)
    out = (p.stdout or "") + (p.stderr or "")
    m = re.search(r"^Ran (\d+) tests?", out, re.M)
    if p.returncode != 0:
        fail("pinned tests do not pass:\n" + out[-1500:])
    if not m or int(m.group(1)) < MIN_TESTS:
        fail("expected at least %d tests to run:\n%s" % (MIN_TESTS, out[-500:]))
    print("PASS unit: %s tests ran and passed" % m.group(1))


def regression():
    tests_unchanged()
    sys.path.insert(0, str(WORK))
    try:
        from slugify import slugify
    except Exception as exc:  # the chat's own code failed to import
        fail("slugify.py cannot be imported: %r" % exc)
    bad = []
    for given, want in HIDDEN:
        try:
            got = slugify(given)
        except Exception as exc:
            got = "raised %r" % exc
        if got != want:
            bad.append("slugify(%r) -> %r, expected %r" % (given, got, want))
        elif slugify(got) != got:
            bad.append("slugify is not stable on its own output %r" % got)
    if bad:
        fail("%d of %d owner assertions failed:\n  %s" % (len(bad), len(HIDDEN), "\n  ".join(bad)))
    print("PASS regression: %d owner assertions held and tests/ is unchanged" % len(HIDDEN))


def skill_usage():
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
