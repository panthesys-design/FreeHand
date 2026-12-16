import hashlib, io, json, os, re, subprocess, sys, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
import verify_harness2 as v

LAB = v.LAB
H1, H2 = v.PINS["freehand"], v.PINS["harness2"]
STEPS = ("pins", "governed", "followthrough", "adapter_1", "adapter_2", "adapter_3")


class FakeWsl:
    """Stands in for subprocess.run; records every argv."""

    def __init__(self, heads=(H1, H2), dirty=(False, False), test_rc=0, timeout=False, summary="14 passed in 1.5s"):
        self.heads = dict(zip(("freehand", "harness2"), heads))
        self.dirty = dict(zip(("freehand", "harness2"), dirty))
        self.test_rc, self.timeout, self.summary = test_rc, timeout, summary
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if self.timeout:
            raise subprocess.TimeoutExpired(argv, 30)
        repo = argv[argv.index("--cd") + 1].rsplit("/", 1)[1]
        tail = argv[argv.index("--exec") + 1:]
        if tail[0] == "git" and tail[1] == "rev-parse":
            out = self.heads[repo] + "\n"
        elif tail[0] == "git" and tail[1] == "status":
            out = " M x.py\n" if self.dirty[repo] else ""
        else:
            out = "noise\n" + self.summary + "\n\n"
        rc = self.test_rc if tail[0].endswith("python") else 0
        return subprocess.CompletedProcess(argv, rc, out, "")


class Base(unittest.TestCase):
    def setUp(self):
        old = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, old)

    def run_step(self, step, **kw):
        fake = FakeWsl(**kw)
        buf = io.StringIO()
        with mock.patch.object(v.subprocess, "run", fake), redirect_stdout(buf):
            rc = v.main(step)
        self.fake = fake
        return rc, json.loads(buf.getvalue())

    def receipt(self):
        return json.loads(Path("verification.json").read_text())


class Steps(Base):
    def test_pins_pass(self):
        rc, out = self.run_step("pins")
        self.assertEqual(rc, 0)
        self.assertTrue(out["passed"])
        self.assertTrue(self.receipt()["steps"]["pins"]["passed"])

    def test_pins_wrong_head(self):
        rc, out = self.run_step("pins", heads=(H1, "0" * 40))
        self.assertEqual(rc, 1)
        self.assertFalse(out["passed"])

    def test_pins_dirty(self):
        rc, out = self.run_step("pins", dirty=(False, True))
        self.assertEqual(rc, 1)
        self.assertFalse(out["passed"])

    def test_test_step_records_summary(self):
        rc, out = self.run_step("governed")
        self.assertEqual(rc, 0)
        self.assertEqual(out["summary"], "14 passed in 1.5s")
        self.assertEqual(out["exit_code"], 0)
        self.assertIn("seconds", out)

    def test_nonzero_exit_fails(self):
        rc, out = self.run_step("governed", test_rc=1, summary="1 failed, 13 passed")
        self.assertEqual(rc, 1)
        self.assertFalse(out["passed"])
        self.assertEqual(out["exit_code"], 1)

    def test_timeout_fails_with_reason(self):
        for step in STEPS:
            rc, out = self.run_step(step, timeout=True)
            self.assertEqual(rc, 1)
            self.assertFalse(out["passed"])
            self.assertIn("timeout", out["reason"])

    def test_missing_wsl_fails(self):
        with mock.patch.object(v.subprocess, "run", side_effect=FileNotFoundError("wsl.exe")), redirect_stdout(io.StringIO()):
            self.assertEqual(v.main("pins"), 1)
        self.assertFalse(self.receipt()["steps"]["pins"]["passed"])

    def test_argv(self):
        self.run_step("pins")
        self.run_step("followthrough")
        for argv, kw in self.fake.calls:
            self.assertEqual(argv[1:6], ["-d", "Ubuntu", "-u", "bbw-worker", "--cd"])
            self.assertNotIn("shell", kw)
            self.assertEqual(kw["timeout"], 30)
        argv = self.fake.calls[-1][0]
        self.assertTrue(argv[0].endswith("wsl.exe"))
        self.assertEqual(argv[argv.index("--cd") + 1], LAB + "/freehand")
        self.assertEqual(argv[argv.index("--exec") + 1:], [
            LAB + "/venv/bin/python", "-m", "pytest", "tests/test_followthrough_h2.py",
            "-q", "-p", "no:cacheprovider"])

    def test_unknown_step(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(v.main("bogus"), 2)
        self.assertFalse(Path("verification.json").exists())


class Verified(Base):
    def all_but_last(self):
        for s in ("pins", "governed", "followthrough"):
            self.run_step(s)
            self.assertFalse(self.receipt()["verified"])
        self.run_step("adapter_1", summary="7 passed, 4 deselected in 7s")
        self.run_step("adapter_2", summary="2 passed, 9 deselected in 12s")
        self.assertFalse(self.receipt()["verified"])
        self.assertEqual(self.receipt()["missing_steps"], ["adapter_3"])

    def test_verified_lifecycle(self):
        self.all_but_last()
        self.run_step("adapter_3", summary="2 passed, 9 deselected in 13s")
        r = self.receipt()
        self.assertTrue(r["verified"])
        self.assertEqual((r["failed_steps"], r["missing_steps"], r["adapter_tests_passed"]), ([], [], 11))
        self.assertEqual(r["schema"], "harness2-guarded-check-v2")
        self.run_step("followthrough", test_rc=1)
        self.assertFalse(self.receipt()["verified"])
        self.run_step("followthrough")
        self.assertTrue(self.receipt()["verified"])
        self.run_step("pins", dirty=(True, False))
        self.assertFalse(self.receipt()["verified"])

    def test_adapter_timeout_is_not_verified(self):
        self.all_but_last()
        self.run_step("adapter_3", timeout=True)
        r = self.receipt()
        self.assertFalse(r["verified"])
        self.assertEqual(r["failed_steps"], ["adapter_3"])

    def test_adapter_parts_must_cover_all_tests(self):
        self.all_but_last()
        self.run_step("adapter_3", summary="1 passed, 10 deselected in 13s")
        r = self.receipt()
        self.assertFalse(r["verified"])
        self.assertEqual(r["adapter_tests_passed"], 10)

    def test_keyword_filter_in_argv(self):
        self.run_step("adapter_2")
        argv = self.fake.calls[-1][0]
        self.assertEqual(argv[-2:], ["-k", "harness2_improves"])
        self.assertIn("tests/test_harness2.py", argv)

    def test_corrupt_receipt_restarts(self):
        Path("verification.json").write_text("{not json")
        self.run_step("pins")
        self.assertEqual(list(self.receipt()["steps"]), ["pins"])


class Recipe(unittest.TestCase):
    def setUp(self):
        self.path = BASE / "recipes" / "harness2-guarded-check.json"
        self.r = json.loads(self.path.read_text())

    def test_hash_matches_file(self):
        ts = self.r["trusted_script"]
        self.assertEqual(ts["file"], "verify_harness2.py")
        self.assertEqual(ts["destination"], "verify_harness2.py")
        self.assertEqual(ts["sha256"], hashlib.sha256((BASE / ts["file"]).read_bytes()).hexdigest())

    def test_commands(self):
        got = {c["id"]: c["command"] for c in self.r["commands"]}
        want = {s: "python -B verify_harness2.py " + s for s in STEPS}
        want["read_receipt"] = "cat verification.json"
        self.assertEqual(got, want)
        self.assertEqual(len(self.r["commands"]), len(want))

    def test_accepted_by_worker_and_preflight_logic(self):
        import relay_worker as w
        r = self.r
        self.assertEqual(r["id"], self.path.stem)
        self.assertTrue(re.fullmatch(r"[a-z0-9_-]{1,80}", r["id"]))  # server.start_session
        self.assertIsInstance(r["task"], str)
        # worker: sources loop (empty is fine), trusted script hash check, command map
        self.assertEqual(r["sources"], [])
        s = r["trusted_script"]
        self.assertEqual(w.sha(w.BASE / s["file"]), s["sha256"])
        cmd = {c["id"]: c["command"] for c in r["commands"]}
        self.assertEqual(len(cmd), len(r["commands"]))
        self.assertTrue(all(c.strip() in frozenset(cmd.values()) for c in cmd.values()))
        # preflight: inputs = sources + trusted script, all hash-verified
        inputs = [(w.BASE / s["file"], s["sha256"])] + [(Path(x["source"]), x["sha256"]) for x in r["sources"]]
        self.assertTrue(all(f.is_file() and w.sha(f) == h.lower() for f, h in inputs))


if __name__ == "__main__":
    unittest.main()
