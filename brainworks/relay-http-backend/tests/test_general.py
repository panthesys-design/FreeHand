import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import relay_worker as rw  # noqa: E402
import server  # noqa: E402

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FAKE_PY = r'''
import os, sys, time, pathlib
here = pathlib.Path(__file__).resolve().parent
with open(here / "pids.txt", "a") as f:
    f.write(str(os.getpid()) + "\n")
prompt = sys.stdin.read()
mode = (here / "fake_mode.txt").read_text().strip().split(":")
if "independent reviewer" in prompt:
    kind = mode[1] if len(mode) > 1 else "pass"
    if kind == "pass":
        res = '{"verdict": "PASS", "reasons": []}'
    elif kind == "fail":
        res = '{"verdict": "FAIL", "reasons": ["bad"]}'
    else:
        res = "no json here"
    print(json.dumps({"type": "result", "is_error": False, "result": res}) if False else '{"type":"result","is_error":false,"result":' + __import__("json").dumps(res) + "}")
    sys.exit(0)
work = pathlib.Path.cwd()
w = mode[0]
if w == "fix":
    p = work / "mod.py"
    p.write_text(p.read_text().replace("BUG", "OK"), encoding="utf-8")
elif w == "outside":
    (work.parent / "escape.txt").write_text("escaped", encoding="utf-8")
elif w == "sleep":
    time.sleep(600)
print('{"type":"result","is_error":false,"result":"done"}')
'''


def make_fake(d, work_mode="fix", review_mode="pass"):
    fake = d / "fake_claude.py"
    fake.write_text(FAKE_PY, encoding="utf-8")
    cmd = d / "fake_claude.cmd"
    cmd.write_text('@echo off\r\n"%s" "%s" %%*\r\n' % (sys.executable, fake), encoding="ascii")
    (d / "fake_mode.txt").write_text("%s:%s" % (work_mode, review_mode), encoding="utf-8")
    return cmd


def make_source(d):
    src = d / "source"
    (src / "tests").mkdir(parents=True)
    (src / "mod.py").write_text("def f():\n    return 'BUG'\n", encoding="utf-8")
    (src / "tests" / "test_mod.py").write_text(
        "import os, sys, unittest\nsys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\nfrom mod import f\n\nclass T(unittest.TestCase):\n"
        "    def test_f(self):\n        self.assertEqual(f(), 'OK')\n", encoding="utf-8")
    return src


class Checks(unittest.TestCase):
    def test_valid_mix_is_accepted(self):
        out = rw.normalize_checks([
            {"type": "file_exists", "path": "mod.py"},
            {"type": "file_contains", "path": "mod.py", "text": "OK"},
            {"type": "python_tests", "dir": "tests"},
            {"type": "unchanged", "path": "tests"},
        ], has_source=True)
        self.assertEqual([c["type"] for c in out], ["file_exists", "file_contains", "python_tests", "unchanged"])

    def test_free_command_and_unknown_types_refused(self):
        for bad in [{"type": "command", "command": "rm -rf x"}, {"type": "shell", "path": "x"}, {"command": "x"}]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "GW_CHECK_REFUSED"):
                rw.normalize_checks([bad], has_source=True)

    def test_count_bounds(self):
        with self.assertRaisesRegex(ValueError, "GW_CHECK_REFUSED"):
            rw.normalize_checks([], has_source=True)
        many = [{"type": "file_exists", "path": "a%d" % i} for i in range(21)]
        with self.assertRaisesRegex(ValueError, "GW_CHECK_REFUSED"):
            rw.normalize_checks(many, has_source=True)

    def test_paths_are_confined(self):
        for p in ["../x", "a/../b", "/etc/passwd", "C:/x", "C:x", "a\\b", "a\x00b", ""]:
            with self.subTest(p=p), self.assertRaisesRegex(ValueError, "GW_PATH_REFUSED"):
                rw.normalize_checks([{"type": "file_exists", "path": p}], has_source=True)

    def test_unchanged_needs_a_source(self):
        with self.assertRaisesRegex(ValueError, "GW_CHECK_REFUSED"):
            rw.normalize_checks([{"type": "unchanged", "path": "tests"}], has_source=False)

    def test_file_contains_text_limit(self):
        with self.assertRaisesRegex(ValueError, "GW_CHECK_REFUSED"):
            rw.normalize_checks([{"type": "file_contains", "path": "a", "text": "x" * 3000}], has_source=True)

    def test_python_tests_with_path_names_dir_and_example(self):
        with self.assertRaises(ValueError) as cm:
            rw.normalize_checks([{"type": "python_tests", "path": "tests"}], has_source=True)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("GW_CHECK_REFUSED"), msg)
        self.assertIn("dir", msg)
        self.assertIn('{"type":"python_tests","dir":"tests"}', msg)

    def test_python_tests_without_dir_is_check_refused_not_path_refused(self):
        with self.assertRaises(ValueError) as cm:
            rw.normalize_checks([{"type": "python_tests"}], has_source=True)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("GW_CHECK_REFUSED"), msg)
        self.assertNotIn("GW_PATH_REFUSED", msg)
        self.assertIn("'dir'", msg)
        self.assertIn('{"type":"python_tests","dir":"tests"}', msg)

    def test_missing_path_or_text_is_check_refused(self):
        for c, key in [({"type": "file_exists"}, "path"), ({"type": "unchanged"}, "path"),
                       ({"type": "file_contains", "path": "a"}, "text")]:
            with self.subTest(c=c), self.assertRaises(ValueError) as cm:
                rw.normalize_checks([c], has_source=True)
            msg = str(cm.exception)
            self.assertTrue(msg.startswith("GW_CHECK_REFUSED"), msg)
            self.assertNotIn("GW_PATH_REFUSED", msg)
            self.assertIn("'%s'" % key, msg)

    def test_unknown_type_lists_allowed_types(self):
        with self.assertRaises(ValueError) as cm:
            rw.normalize_checks([{"type": "command", "command": "x"}], has_source=True)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("GW_CHECK_REFUSED"), msg)
        for t in ["python_tests", "file_exists", "file_contains", "unchanged"]:
            self.assertIn(t, msg)

    def test_check_errors_name_the_failing_check_number(self):
        checks = [{"type": "file_exists", "path": "a"}, {"type": "python_tests", "path": "tests"}]
        with self.assertRaises(ValueError) as cm:
            rw.normalize_checks(checks, has_source=True)
        self.assertIn("check 2", str(cm.exception))


class Receipt(unittest.TestCase):
    def test_every_combination(self):
        for checks_pass in (True, False):
            for verdict in ("PASS", "FAIL", None):
                with self.subTest(checks=checks_pass, verdict=verdict):
                    st = rw.general_status(checks_pass, verdict)
                    self.assertEqual(st, "VERIFIED" if checks_pass and verdict == "PASS" else "INCOMPLETE")

    def test_worker_error_is_failed_and_cancel_wins(self):
        self.assertEqual(rw.general_status(True, "PASS", error="boom"), "FAILED")
        self.assertEqual(rw.general_status(True, "PASS", cancelled=True), "CANCELLED")

    def test_review_parse_is_strict(self):
        self.assertEqual(rw.parse_review('{"verdict": "PASS", "reasons": []}')["verdict"], "PASS")
        self.assertEqual(rw.parse_review("```json\n{\"verdict\": \"FAIL\", \"reasons\": [\"x\"]}\n```")["verdict"], "FAIL")
        for garbage in ["", "no json", '{"verdict": "maybe"}', '{"verdict": true}', "[1,2]", '{"reasons": []}']:
            with self.subTest(g=garbage):
                self.assertIsNone(rw.parse_review(garbage)["verdict"])


class SourceCopy(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.src = make_source(self.d)
        self.roots = [self.d]

    def test_copies_and_skips_build_dirs(self):
        (self.src / ".git").mkdir()
        (self.src / ".git" / "HEAD").write_text("x")
        (self.src / "node_modules").mkdir()
        (self.src / "node_modules" / "a.js").write_text("x")
        (self.src / "tests" / "__pycache__").mkdir()
        (self.src / "tests" / "__pycache__" / "x.pyc").write_bytes(b"x")
        dst = self.d / "pristine"
        man = rw.copy_source(self.src, dst, self.roots)
        self.assertEqual(sorted(man), ["mod.py", "tests/test_mod.py"])
        self.assertEqual(man["mod.py"], hashlib.sha256((self.src / "mod.py").read_bytes()).hexdigest())
        self.assertFalse((dst / ".git").exists())

    def test_empty_source_still_gives_a_copy_folder(self):
        empty = self.d / "empty-src"
        empty.mkdir()
        dst = self.d / "pristine-empty"
        self.assertEqual(rw.copy_source(empty, dst, self.roots), {})
        self.assertTrue(dst.is_dir())

    def test_source_outside_allowed_roots_refused(self):
        other = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(other, ignore_errors=True))
        with self.assertRaisesRegex(ValueError, "GW_SOURCE_REFUSED"):
            rw.copy_source(self.src, self.d / "p", [other])

    def test_size_and_file_caps(self):
        with self.assertRaisesRegex(ValueError, "GW_SOURCE_REFUSED"):
            rw.copy_source(self.src, self.d / "p1", self.roots, max_files=1)
        with self.assertRaisesRegex(ValueError, "GW_SOURCE_REFUSED"):
            rw.copy_source(self.src, self.d / "p2", self.roots, max_bytes=10)

    def test_junction_in_source_refused(self):
        link = self.src / "linkdir"
        out = self.d / "outside"
        out.mkdir()
        p = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(out)], capture_output=True, text=True, creationflags=NO_WINDOW)
        if p.returncode != 0:
            self.skipTest("cannot create junction: " + p.stderr.strip())
        self.addCleanup(lambda: subprocess.run(["cmd", "/c", "rmdir", str(link)], capture_output=True, creationflags=NO_WINDOW))
        with self.assertRaisesRegex(ValueError, "GW_SOURCE_REFUSED"):
            rw.copy_source(self.src, self.d / "p3", self.roots)


class StartWork(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.runs = self.d / "runs"
        self.runs.mkdir()
        self.src = make_source(self.d)
        ca = "CA"
        pe = {"pe_ack": "a" * 64, "code_aid": {"version": "0.2.1", "release_id": "R", "canonical_sha256": hashlib.sha256(ca.encode()).hexdigest(), "canonical": ca}, "canonical_sha256": "c" * 64, "version": "V"}
        for p in [mock.patch.object(server, "RUNS", self.runs), mock.patch.object(server, "pe_load", lambda: pe),
                  mock.patch.object(server, "launch_worker", lambda p, env: None),
                  mock.patch.object(rw, "CFG", dict(rw.CFG, work_sources=[str(self.d)]))]:
            p.start()
            self.addCleanup(p.stop)
        self.checks = [{"type": "file_exists", "path": "mod.py"}]

    def test_pe_ack_required(self):
        with self.assertRaisesRegex(ValueError, "PE rules not loaded"):
            server.start_work(pe_ack="0" * 64, task="t", checks=self.checks, source=str(self.src))

    def test_creates_run_with_recipe_and_work_copy(self):
        r = server.start_work(pe_ack="a" * 64, task="fix it", checks=self.checks, source=str(self.src))
        p = self.runs / r["session_id"]
        rec = json.loads((p / "recipe.json").read_text(encoding="utf-8"))
        self.assertEqual(rec["kind"], "general-work")
        self.assertEqual(rec["task"], "fix it")
        self.assertTrue((p / "work" / "mod.py").is_file())
        self.assertTrue((p / "source_manifest.json").is_file())

    def test_duplicate_request_id(self):
        a = server.start_work(pe_ack="a" * 64, task="t", checks=self.checks, source=str(self.src), request_id="r-1")
        b = server.start_work(pe_ack="a" * 64, task="t", checks=self.checks, source=str(self.src), request_id="r-1")
        self.assertEqual(b["session_id"], a["session_id"])
        self.assertTrue(b["duplicate"])

    def test_single_busy_rule(self):
        server.start_work(pe_ack="a" * 64, task="t", checks=self.checks, source=str(self.src))
        with self.assertRaisesRegex(ValueError, "worker busy"):
            server.start_work(pe_ack="a" * 64, task="t2", checks=self.checks, source=str(self.src))

    def test_bad_specs_refused_at_start(self):
        with self.assertRaisesRegex(ValueError, "GW_CHECK_REFUSED"):
            server.start_work(pe_ack="a" * 64, task="t", checks=[{"type": "command", "command": "x"}], source=str(self.src))
        with self.assertRaisesRegex(ValueError, "GW_PATH_REFUSED"):
            server.start_work(pe_ack="a" * 64, task="t", checks=[{"type": "file_exists", "path": "../x"}], source=str(self.src))

    def test_start_work_doc_shows_check_shapes(self):
        doc = server.start_work.__doc__
        self.assertIn('"dir"', doc)
        self.assertIn('{"type":"python_tests","dir":"tests"}', doc)

    def test_refused_source_leaves_no_run_folder(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        (outside / "a.txt").write_text("x", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "GW_SOURCE_REFUSED"):
            server.start_work(pe_ack="a" * 64, task="t", checks=self.checks, source=str(outside))
        self.assertEqual(list(self.runs.iterdir()), [])
        # and the single-busy rule is not left blocked by the refused attempt
        r = server.start_work(pe_ack="a" * 64, task="t", checks=self.checks, source=str(self.src))
        self.assertEqual(r["status"], "RUNNING")

    def test_general_run_refuses_chat_decisions(self):
        r = server.start_work(pe_ack="a" * 64, task="t", checks=self.checks, source=str(self.src))
        with self.assertRaisesRegex(ValueError, "not used for general-work"):
            server.read_pending_request(r["session_id"])
        with self.assertRaisesRegex(ValueError, "not used for general-work"):
            server.submit_decision(r["session_id"], 1, "final", text="x")


class FakeRuns(unittest.TestCase):
    """General work run driven through relay_worker with a stand-in claude executable."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.src = make_source(self.d)
        self.root = self.d / "run"
        self.root.mkdir()
        self.fake = make_fake(self.d)
        p = mock.patch.object(rw, "CFG", dict(rw.CFG, claude_exe=str(self.fake), work_sources=[str(self.d)]))
        p.start()
        self.addCleanup(p.stop)

    def prepare(self, checks, work_timeout=None):
        rec = {"id": "general-work", "kind": "general-work", "task": "fix the bug, do not edit tests",
               "checks": rw.normalize_checks(checks, has_source=True), "source": str(self.src), "code_aid": {"canonical_sha256": "b" * 64}}
        (self.root / "recipe.json").write_text(json.dumps(rec), encoding="utf-8")
        rw.copy_source(self.src, self.root / "pristine", [self.d])
        import shutil
        shutil.copytree(self.root / "pristine", self.root / "work")
        (self.root / "source_manifest.json").write_text(json.dumps(rw.manifest_of(self.root / "pristine")), encoding="utf-8")
        if work_timeout is not None:
            rw.WORK_CAP_S = work_timeout
        return rec

    def tearDown(self):
        rw.WORK_CAP_S = 1200

    CHECKS = [{"type": "python_tests", "dir": "tests"}, {"type": "unchanged", "path": "tests"}]

    def test_honest_run_verified(self):
        self.prepare(self.CHECKS)
        make_fake(self.d, "fix", "pass")
        rw.general_run(self.root)
        r = json.loads((self.root / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(r["status"], "VERIFIED")
        self.assertFalse(r["applied"])
        self.assertIn("mod.py", [c["path"] for c in r["changed"]])
        self.assertTrue((self.root / "haiku_work.json").is_file())
        self.assertTrue((self.root / "haiku_review.json").is_file())
        self.assertIn("BUG", (self.src / "mod.py").read_text())  # source never touched

    def test_review_fail_is_incomplete(self):
        self.prepare(self.CHECKS)
        make_fake(self.d, "fix", "fail")
        rw.general_run(self.root)
        r = json.loads((self.root / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(r["status"], "INCOMPLETE")
        self.assertEqual(r["review"]["verdict"], "FAIL")

    def test_garbage_review_is_incomplete(self):
        self.prepare(self.CHECKS)
        make_fake(self.d, "fix", "garbage")
        rw.general_run(self.root)
        r = json.loads((self.root / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(r["status"], "INCOMPLETE")
        self.assertIsNone(r["review"]["verdict"])

    def test_failed_check_is_incomplete(self):
        self.prepare(self.CHECKS)
        make_fake(self.d, "none", "pass")
        rw.general_run(self.root)
        r = json.loads((self.root / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(r["status"], "INCOMPLETE")
        self.assertEqual(r["failed_checks"], ["c1"])

    def test_work_timeout_kills_and_reports(self):
        self.prepare(self.CHECKS, work_timeout=3)
        make_fake(self.d, "sleep", "pass")
        t0 = time.time()
        rw.general_run(self.root)
        self.assertLess(time.time() - t0, 120)
        r = json.loads((self.root / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(r["status"], "INCOMPLETE")
        self.assertEqual(r["stop_reason"], "WORK_TIMEOUT")
        self.assertFalse(rw.pid_alive(int((self.d / "pids.txt").read_text().split()[0])))

    def test_cancel_kills_tree(self):
        self.prepare(self.CHECKS)
        make_fake(self.d, "sleep", "pass")
        def cancel_once_started():
            pids = self.d / "pids.txt"
            for _ in range(600):
                if pids.exists() and pids.read_text().strip():
                    break
                time.sleep(0.1)
            (self.root / "CANCEL").touch()
        threading.Thread(target=cancel_once_started, daemon=True).start()
        rw.general_run(self.root)
        r = json.loads((self.root / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(r["status"], "CANCELLED")
        for pid in (self.d / "pids.txt").read_text().split():
            self.assertFalse(rw.pid_alive(int(pid)), pid)


if __name__ == "__main__":
    unittest.main()


class RelayChatWork(unittest.TestCase):
    def setUp(self):
        import relay_chat
        self.rc = relay_chat
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.checks = self.d / "checks.json"
        self.checks.write_text(json.dumps([{"type": "file_exists", "path": "mod.py"}]), encoding="utf-8")
        self.calls = []

        def fake(tool, args=None):
            self.calls.append((tool, args))
            if tool == "pe_rules":
                return {"pe_ack": "a" * 64, "version": "V", "canonical_sha256": "c" * 64, "code_aid": {"version": "0.2.1", "release_id": "R", "canonical_sha256": "b" * 64}}
            if tool == "start_work":
                return {"session_id": "f" * 32, "status": "RUNNING", "kind": "general-work", "duplicate": args.get("request_id") == "again"}
            return {}
        p = mock.patch.object(relay_chat, "call_tool", fake)
        p.start()
        self.addCleanup(p.stop)
        p2 = mock.patch.object(relay_chat, "BASE", self.d)
        p2.start()
        self.addCleanup(p2.stop)

    def run_cmd(self, *argv):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = self.rc.run(list(argv))
        return code, buf.getvalue()

    def test_work_passes_task_checks_source_and_request_id(self):
        code, out = self.run_cmd("work", "fix the bug", str(self.checks), "C:/Brainworks/x", "req-1")
        self.assertEqual(code, 0)
        name, args = [c for c in self.calls if c[0] == "start_work"][0]
        self.assertEqual(args["task"], "fix the bug")
        self.assertEqual(args["checks"], [{"type": "file_exists", "path": "mod.py"}])
        self.assertEqual(args["source"], "C:/Brainworks/x")
        self.assertEqual(args["request_id"], "req-1")
        self.assertEqual(args["pe_ack"], "a" * 64)
        self.assertIn("SESSION: " + "f" * 32, out)
        self.assertIn("REQUEST_ID: req-1", out)
        self.assertIn("Results stay in the run folder", out)

    def test_work_without_source_and_duplicate(self):
        code, out = self.run_cmd("work", "t", str(self.checks), "-", "again")
        args = [c for c in self.calls if c[0] == "start_work"][0][1]
        self.assertEqual(args["source"], "")
        self.assertIn("DUPLICATE: yes", out)

    def test_work_needs_task_and_checks(self):
        with self.assertRaises(self.rc.RelayError):
            self.run_cmd("work", "only-task")


class RelayChatWait(unittest.TestCase):
    def test_wait_polls_status_for_general_work(self):
        import relay_chat
        seq = iter(["RUNNING", "RUNNING", "VERIFIED"])
        def fake(tool, args=None):
            if tool == "read_pending_request":
                raise relay_chat.RelayError("tool error: not used for general-work sessions: poll session_status / get_receipt")
            if tool == "session_status":
                return {"status": next(seq)}
            return {}
        with mock.patch.object(relay_chat, "call_tool", fake), mock.patch.object(relay_chat.time, "sleep", lambda s: None):
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = relay_chat.wait_for("a" * 32, 60)
        self.assertEqual(code, 0)
        self.assertIn("VERIFIED", buf.getvalue())


class HaikuCommandLine(unittest.TestCase):
    """The argv the relay builds for each Haiku call. No bare (unscoped) Read, Glob or Grep may be allowed."""

    def test_work_and_review_allow_lists_are_scoped(self):
        run = Path("C:/Brainworks/x/runs/abc")
        for label, args in (("work", rw.haiku_args(rw.CLAUDE_TOOLS_WORK, rw.gw_allow_work())),
                            ("review", rw.haiku_args(rw.CLAUDE_TOOLS_REVIEW, rw.gw_allow_review(run)))):
            with self.subTest(call=label):
                i = args.index("--allowedTools") + 1
                allow = []
                while i < len(args) and not args[i].startswith("--"):
                    allow.append(args[i]); i += 1
                self.assertNotIn("Read", allow)
                self.assertNotIn("Glob", allow)
                self.assertNotIn("Grep", allow)
                self.assertTrue(all("(" in a for a in allow), allow)
                self.assertIn("dontAsk", args)
                self.assertIn("Bash", args[args.index("--disallowedTools") + 1:])

    def test_work_call_reads_only_run_folder_and_the_two_canonicals(self):
        allow = rw.gw_allow_work()
        self.assertIn("Read(./**)", allow)
        reads = [a for a in allow if a.startswith("Read(")]
        # Claude Code matches absolute rules in POSIX form with a lowercase drive (probe4: //c/... allowed, /c/... denied).
        self.assertEqual(sorted(reads), sorted(["Read(./**)",
            "Read(//c/Users/Sophia/Documents/BrainworksPlugins/pe-gate/pe/PE_DRIVE_V0_2_16_CANONICAL.md)",
            "Read(//c/Users/Sophia/Documents/BrainworksPlugins/pe-gate/pe/CODE_AID_CANONICAL_CURRENT.md)"]))
        self.assertEqual(rw.posix_abs(rw.pe_canonical_path()), "//c/Users/Sophia/Documents/BrainworksPlugins/pe-gate/pe/PE_DRIVE_V0_2_16_CANONICAL.md")

    def test_review_call_reads_only_work_and_pristine_by_absolute_rule(self):
        run = Path("C:/Brainworks/x/runs/abc")
        allow = rw.gw_allow_review(run)
        base = "//c/Brainworks/x/runs/abc"
        self.assertEqual(sorted(allow), sorted([
            "Read(%s/work/**)" % base, "Glob(%s/work/**)" % base, "Grep(%s/work/**)" % base,
            "Read(%s/pristine/**)" % base, "Glob(%s/pristine/**)" % base, "Grep(%s/pristine/**)" % base,
            "Read(//c/Users/Sophia/Documents/BrainworksPlugins/pe-gate/pe/PE_DRIVE_V0_2_16_CANONICAL.md)",
            "Read(//c/Users/Sophia/Documents/BrainworksPlugins/pe-gate/pe/CODE_AID_CANONICAL_CURRENT.md)"]))
        self.assertFalse([a for a in allow if a.split("(")[0] in ("Read", "Glob", "Grep") and not a.split("(")[1].startswith("//")])
