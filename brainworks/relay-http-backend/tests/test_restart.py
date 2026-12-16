import ast
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import relay_worker as rw  # noqa: E402
import server  # noqa: E402

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # tests start processes too: no visible consoles

# A stand-in worker. It speaks the same run-folder protocol as relay_worker.py:
# worker.json (pid + token), heartbeat (token + time), receipt.json at the end.
FAKE_WORKER = r'''
import json, os, secrets, sys, threading, time
from pathlib import Path
root = Path(sys.argv[1])
def write(p, obj):
    t = p.with_name(p.name + "." + secrets.token_hex(6) + ".tmp")
    t.write_text(json.dumps(obj), encoding="utf-8")
    os.replace(t, p)
token = secrets.token_hex(16)
write(root / "worker.json", {"pid": os.getpid(), "token": token, "started": time.time()})
def beat():
    while True:
        try:
            write(root / "heartbeat", {"token": token, "time": time.time()})
        except OSError:
            pass
        time.sleep(0.5)
threading.Thread(target=beat, daemon=True).start()
while not (root / "FINISH").exists():
    time.sleep(0.1)
write(root / "receipt.json", {"status": "VERIFIED", "runtime_exit": 0})
'''

# Writes its receipt at once, then lingers LINGER seconds with a live pid (the window after a finished run).
FAKE_LINGER = r'''
import json, os, secrets, sys, threading, time
from pathlib import Path
root = Path(sys.argv[1])
def write(p, obj):
    t = p.with_name(p.name + "." + secrets.token_hex(6) + ".tmp")
    t.write_text(json.dumps(obj), encoding="utf-8")
    os.replace(t, p)
token = secrets.token_hex(16)
write(root / "worker.json", {"pid": os.getpid(), "token": token, "started": time.time()})
def beat():
    while True:
        try:
            write(root / "heartbeat", {"token": token, "time": time.time()})
        except OSError:
            pass
        time.sleep(0.5)
threading.Thread(target=beat, daemon=True).start()
write(root / "receipt.json", {"status": "VERIFIED", "runtime_exit": 0})
time.sleep(LINGER)
'''

HOST = r'''
import sys, time
from pathlib import Path
sys.path.insert(0, %(base)r)
import server
server.BASE = Path(%(tmp)r)
server.RUNS = Path(%(runs)r)
server.pe_load = lambda: {"pe_ack": "ack", "canonical_sha256": "0" * 64, "code_aid": {"version": "0.2.1", "release_id": "CA-0.2.1-r0002", "canonical_sha256": "4b650e5c4785025dee7bd65e3c5c527356717d7a1c0bfef5b4ada8ca1e9cbe17", "canonical": "CA"}}
server.recipe_problem = lambda r, b: None
server.WORKER_SCRIPT = Path(%(fake)r)
print(server.start_session("fake", "ack")["session_id"], flush=True)
time.sleep(600)
'''

START_ONCE = r'''
import json, sys
from pathlib import Path
sys.path.insert(0, %(base)r)
import server
server.BASE = Path(%(tmp)r)
server.RUNS = Path(%(runs)r)
server.pe_load = lambda: {"pe_ack": "ack", "canonical_sha256": "0" * 64, "code_aid": {"version": "0.2.1", "release_id": "CA-0.2.1-r0002", "canonical_sha256": "4b650e5c4785025dee7bd65e3c5c527356717d7a1c0bfef5b4ada8ca1e9cbe17", "canonical": "CA"}}
server.recipe_problem = lambda r, b: None
server.WORKER_SCRIPT = Path(%(fake)r)
print(json.dumps(server.start_session("fake", "ack", request_id=sys.argv[1])), flush=True)
'''


def pid_alive(pid):
    return rw.pid_alive(pid)


def kill_tree(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)


RUN_DIRS = []  # every run folder a test created: tearDownModule proves no worker from them is still alive


def worker_pids(runs):
    pids = []
    for d in runs.iterdir() if runs.exists() else []:
        wj = d / "worker.json"
        if wj.exists():
            try:
                pid = int(json.loads(wj.read_text(encoding="utf-8"))["pid"])
                if pid != os.getpid():  # some liveness tests stand in the runner itself as a "live" worker
                    pids.append(pid)
            except (ValueError, KeyError, OSError):
                pass
    return pids


def kill_workers(runs):
    for pid in worker_pids(runs):
        if pid_alive(pid):
            kill_tree(pid)


def tearDownModule():
    leaked = []
    for runs in RUN_DIRS:
        for pid in worker_pids(runs):
            if pid_alive(pid):
                leaked.append(pid)
                kill_tree(pid)
    if leaked:
        raise AssertionError("stand-in workers left alive by the suite (now killed): %s" % leaked)


class Env(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.runs = self.tmp / "runs"
        self.runs.mkdir()
        RUN_DIRS.append(self.runs)
        self.addCleanup(lambda: kill_workers(self.runs))  # runs before tmp.cleanup (LIFO)
        (self.tmp / "recipes").mkdir()
        (self.tmp / "recipes" / "fake.json").write_text('{"id": "fake"}', encoding="utf-8")
        self.fake = self.tmp / "fake_worker.py"
        self.fake.write_text(FAKE_WORKER, encoding="utf-8")
        self.procs = []
        for target, name, new in [
            (server, "BASE", self.tmp),
            (server, "RUNS", self.runs),
            (server, "WORKER_SCRIPT", self.fake),
            (server, "pe_load", lambda: {"pe_ack": "ack", "canonical_sha256": "0" * 64, "code_aid": {"version": "0.2.1", "release_id": "CA-0.2.1-r0002", "canonical_sha256": "4b650e5c4785025dee7bd65e3c5c527356717d7a1c0bfef5b4ada8ca1e9cbe17", "canonical": "CA"}}),
            (server, "recipe_problem", lambda r, b: None),
        ]:
            p = mock.patch.object(target, name, new, create=True)
            p.start()
            self.addCleanup(p.stop)

    def addCleanup_kill(self, pid):
        self.addCleanup(lambda: kill_tree(pid))

    def run_dirs(self):
        return sorted(d.name for d in self.runs.iterdir() if d.is_dir() and not d.name.startswith("_"))

    def write_worker(self, folder, pid, token="t" * 32, heartbeat_age=0.0, heartbeat_token=None):
        folder.mkdir(parents=True, exist_ok=True)
        rw.write(folder / "worker.json", {"pid": pid, "token": token, "started": time.time() - heartbeat_age,
                                          "created": rw.process_created_epoch(pid)})
        rw.write(folder / "heartbeat", {"token": heartbeat_token or token,
                                        "time": time.time() - heartbeat_age})


class Liveness(Env):
    def test_live_worker_is_running_without_procs(self):
        folder = self.runs / ("a" * 32)
        self.write_worker(folder, os.getpid())
        self.assertEqual(server.PROCS, {})
        self.assertEqual(server.state(folder)["status"], "RUNNING")

    def test_stale_heartbeat_with_live_pid_is_stalled_not_dead(self):
        folder = self.runs / ("b" * 32)
        self.write_worker(folder, os.getpid(), heartbeat_age=60)
        st = server.state(folder)
        self.assertEqual(st["status"], "STALLED")
        self.assertIn("heartbeat stale", st["error"])

    def test_dead_pid_is_worker_lost(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"], creationflags=NO_WINDOW)
        dead.wait()
        folder = self.runs / ("c" * 32)
        self.write_worker(folder, dead.pid)
        st = server.state(folder)
        self.assertEqual(st["status"], "FAILED")
        self.assertIn("worker lost", st["error"])

    def test_heartbeat_from_another_worker_is_not_live(self):
        folder = self.runs / ("d" * 32)
        self.write_worker(folder, os.getpid(), token="x" * 32, heartbeat_token="y" * 32, heartbeat_age=60)
        self.assertEqual(server.state(folder)["status"], "STALLED")

    def test_receipt_wins_once_pid_is_gone(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"], creationflags=NO_WINDOW)
        dead.wait()
        folder = self.runs / ("e" * 32)
        self.write_worker(folder, dead.pid, heartbeat_age=60)
        rw.write(folder / "receipt.json", {"status": "VERIFIED"})
        self.assertEqual(server.state(folder)["status"], "VERIFIED")

    def test_receipt_does_not_finish_a_session_while_its_pid_runs(self):
        folder = self.runs / ("3" * 32)
        self.write_worker(folder, os.getpid(), heartbeat_age=60)
        rw.write(folder / "receipt.json", {"status": "VERIFIED"})
        self.assertEqual(server.state(folder)["status"], "STALLED")

    def test_no_worker_json_is_running_inside_grace_then_failed(self):
        folder = self.runs / ("f" * 32)
        folder.mkdir()
        rw.write(folder / "recipe.json", {"id": "fake"})  # the start time is recipe.json's
        self.assertEqual(server.state(folder)["status"], "RUNNING")
        old = time.time() - 600
        os.utime(folder / "recipe.json", (old, old))
        st = server.state(folder)
        self.assertEqual(st["status"], "FAILED")
        self.assertIn("worker never started", st["error"])

    def test_busy_limit_counts_live_folders_after_restart(self):
        folder = self.runs / ("1" * 32)
        self.write_worker(folder, os.getpid())
        with mock.patch.object(server.subprocess, "run", side_effect=AssertionError("launched")):
            with self.assertRaisesRegex(ValueError, "worker busy"):
                server.start_session("fake", "ack")
        self.assertEqual(self.run_dirs(), ["1" * 32])


class Detach(Env):
    @unittest.skipUnless(os.name == "nt", "taskkill tree semantics")
    def test_worker_survives_killing_server_tree(self):
        host = self.tmp / "host.py"
        host.write_text(HOST % {"base": str(BASE), "tmp": str(self.tmp), "runs": str(self.runs),
                                "fake": str(self.fake)}, encoding="utf-8")
        p = subprocess.Popen([sys.executable, "-B", str(host)], creationflags=NO_WINDOW, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: kill_tree(p.pid))
        sid = p.stdout.readline().strip()
        self.assertRegex(sid, r"^[0-9a-f]{32}$", p.stderr.read() if p.poll() else "")
        folder = self.runs / sid
        deadline = time.monotonic() + 20
        while not (folder / "worker.json").exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        worker_pid = json.loads((folder / "worker.json").read_text(encoding="utf-8"))["pid"]
        self.addCleanup(lambda: kill_tree(worker_pid))
        kill_tree(p.pid)
        time.sleep(2)
        self.assertTrue(pid_alive(worker_pid), "worker died with the server tree")
        self.assertEqual(server.state(folder)["status"], "RUNNING")
        (folder / "FINISH").touch()
        deadline = time.monotonic() + 20
        while server.state(folder)["status"] == "RUNNING" and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertEqual(server.state(folder)["status"], "VERIFIED")

    @unittest.skipUnless(os.name == "nt", "taskkill semantics")
    def test_killed_worker_is_worker_lost_within_25s(self):
        folder = self.runs / ("2" * 32)
        self.assertEqual(server.start_session("fake", "ack")["status"], "RUNNING")
        sid = self.run_dirs()[-1]
        folder = self.runs / sid
        deadline = time.monotonic() + 20
        while not (folder / "worker.json").exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        worker_pid = json.loads((folder / "worker.json").read_text(encoding="utf-8"))["pid"]
        self.addCleanup(lambda: kill_tree(worker_pid))
        kill_tree(worker_pid)
        t0 = time.monotonic()
        st = server.state(folder)
        while st["status"] == "RUNNING" and time.monotonic() - t0 < 25:
            time.sleep(0.5)
            st = server.state(folder)
        self.assertEqual(st["status"], "FAILED", st)
        self.assertIn("worker lost", st["error"])
        self.assertLess(time.monotonic() - t0, 25)


class Stall(Env):
    """Pid alive but heartbeat stale: STALLED (busy, never reported dead). Beyond the cap: FAILED and not busy."""
    def test_alive_pid_with_stale_heartbeat_is_stalled_and_busy(self):
        folder = self.runs / ("5" * 32)
        self.write_worker(folder, os.getpid(), heartbeat_age=60)
        self.assertEqual(server.state(folder)["status"], "STALLED")
        self.assertEqual(server.active_count(), 1)
        with self.assertRaisesRegex(ValueError, "worker busy"):
            server.start_session("fake", "ack")

    def test_beyond_cap_is_failed_and_not_busy(self):
        folder = self.runs / ("6" * 32)
        self.write_worker(folder, os.getpid(), heartbeat_age=1300)
        st = server.state(folder)
        self.assertEqual(st["status"], "FAILED")
        self.assertIn("treated as unrelated", st["error"])
        self.assertEqual(server.active_count(), 0)

    def test_decisions_refused_while_stalled(self):
        folder = self.runs / ("8" * 32)
        self.write_worker(folder, os.getpid(), heartbeat_age=60)
        rw.write(folder / "pending.json", {"request_id": 1, "task": "t", "available_commands": []})
        (folder / "bridge").mkdir()
        with self.assertRaisesRegex(ValueError, "worker stalled"):
            server.submit_decision(folder.name, 1, "final", text="x")
        self.assertFalse((folder / "bridge" / "response-1.json").exists())

    def test_cancel_on_stalled_terminates_matching_worker(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], creationflags=NO_WINDOW)
        self.addCleanup(child.kill)
        folder = self.runs / ("7" * 32)
        self.write_worker(folder, child.pid, token="t" * 32, heartbeat_age=60)
        res = server.cancel_session(folder.name)
        self.assertTrue(res["accepted"])
        self.assertIn("terminated", res["worker"])
        self.assertTrue((folder / "CANCEL").exists())
        child.wait(timeout=15)
        self.assertIsNotNone(child.returncode)
        st = server.state(folder)
        self.assertEqual(st["status"], "CANCELLED")
        self.assertEqual(st["error"], "cancelled while stalled; worker pid %d terminated" % child.pid)
        self.assertEqual(server.active_count(), 0)

    def test_cancel_on_stalled_does_not_kill_on_token_mismatch(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], creationflags=NO_WINDOW)
        self.addCleanup(child.kill)
        folder = self.runs / ("9" * 32)
        self.write_worker(folder, child.pid, token="t" * 32, heartbeat_token="u" * 32, heartbeat_age=60)
        res = server.cancel_session(folder.name)
        self.assertTrue(res["accepted"])
        self.assertIn("not terminated", res["worker"])
        self.assertIsNone(child.poll())


class FinishWindow(Env):
    """A finished worker that is still alive for a moment must not make the next start look busy."""
    def linger_script(self, seconds):
        path = self.tmp / ("linger_%d.py" % seconds)
        path.write_text(FAKE_LINGER.replace("LINGER", str(seconds)), encoding="utf-8")
        server.WORKER_SCRIPT = path
        return path

    def wait_receipt(self, sid):
        deadline = time.monotonic() + 20
        while not (self.runs / sid / "receipt.json").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue((self.runs / sid / "receipt.json").exists())

    def pid_of(self, sid):
        f = self.runs / sid / "worker.json"
        deadline = time.monotonic() + 20
        while not f.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        return json.loads(f.read_text(encoding="utf-8"))["pid"]

    def test_start_waits_for_a_lingering_finished_worker(self):
        self.linger_script(2)
        first = server.start_session("fake", "ack")["session_id"]
        self.addCleanup(lambda: kill_tree(self.pid_of(first)))
        self.wait_receipt(first)
        t0 = time.monotonic()
        second = server.start_session("fake", "ack")
        self.addCleanup(lambda: kill_tree(self.pid_of(second["session_id"])))
        self.assertEqual(second["status"], "RUNNING")
        self.assertFalse(pid_alive(self.pid_of(first)))
        self.assertLess(time.monotonic() - t0, 10)

    def test_start_refused_when_finished_worker_lingers_past_the_wait(self):
        self.linger_script(30)
        first = server.start_session("fake", "ack")["session_id"]
        self.addCleanup(lambda: kill_tree(self.pid_of(first)))
        self.wait_receipt(first)
        t0 = time.monotonic()
        with self.assertRaisesRegex(ValueError, "worker busy"):
            server.start_session("fake", "ack")
        self.assertGreaterEqual(time.monotonic() - t0, 9)


class FinishedWorker(Env):
    """A worker that wrote receipt.json and then a final heartbeat with finished true is done, even if its pid lingers."""
    def finished_folder(self, pid, token="t" * 32, hb_token=None, hb_age=0.0, finished=True):
        folder = self.runs / ("e" * 32)
        self.write_worker(folder, pid, token=token, heartbeat_age=hb_age, heartbeat_token=hb_token)
        if finished:
            rw.write(folder / "heartbeat", {"token": hb_token or token, "time": time.time() - hb_age, "finished": True})
        rw.write(folder / "receipt.json", {"status": "VERIFIED"})
        return folder

    def test_finished_receipt_with_live_pid_is_final_and_not_busy(self):
        folder = self.finished_folder(os.getpid())
        self.assertEqual(server.state(folder)["status"], "VERIFIED")
        self.assertEqual(server.active_count(), 0)

    def test_immediate_start_succeeds_after_finished_worker_with_live_pid(self):
        self.finished_folder(os.getpid())
        started = server.start_session("fake", "ack")
        self.addCleanup(lambda: kill_tree(self.pid_of(started["session_id"])))
        self.assertEqual(started["status"], "RUNNING")

    def test_reused_pid_is_not_the_worker(self):
        """Windows reuses pids: a live pid created after worker.json's start belongs to someone else."""
        folder = self.runs / ("d" * 32)
        self.write_worker(folder, os.getpid(), heartbeat_age=0)
        rw.write(folder / "worker.json", {"pid": os.getpid(), "token": "t" * 32, "started": time.time(),
                                          "created": rw.process_created_epoch(os.getpid()) - 10_000})
        rw.write(folder / "receipt.json", {"status": "VERIFIED"})
        self.assertEqual(server.state(folder)["status"], "VERIFIED")
        self.assertEqual(server.active_count(), 0)

    def test_receipt_without_finished_flag_and_stale_heartbeat_is_stalled(self):
        folder = self.finished_folder(os.getpid(), finished=False, hb_age=60)
        self.assertEqual(server.state(folder)["status"], "STALLED")

    def test_finished_flag_with_other_token_is_not_final(self):
        folder = self.finished_folder(os.getpid(), hb_token="x" * 32, hb_age=60)
        self.assertEqual(server.state(folder)["status"], "STALLED")

    def pid_of(self, sid):
        f = self.runs / sid / "worker.json"
        deadline = time.monotonic() + 20
        while not f.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        return json.loads(f.read_text(encoding="utf-8"))["pid"]


class FinishedHeartbeat(unittest.TestCase):
    """The worker's last heartbeat carries finished true and nothing rewrites it after the receipt."""
    def test_finish_writes_flag_and_stops_beats(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        with mock.patch.object(rw, "HEARTBEAT_S", 0.2):
            stop, thread = rw.start_heartbeat(root, "tok" * 10)
            rw.write(root / "receipt.json", {"status": "VERIFIED"})
            rw.finish_heartbeat(root, "tok" * 10, stop, thread)
            final = json.loads((root / "heartbeat").read_text(encoding="utf-8"))
            self.assertTrue(final["finished"])
            self.assertEqual(final["token"], "tok" * 10)
            time.sleep(0.6)
            self.assertEqual(json.loads((root / "heartbeat").read_text(encoding="utf-8")), final)


class StartedAt(Env):
    def test_old_recipe_with_fresh_folder_mtime_is_not_starting(self):
        folder = self.runs / ("4" * 32)
        folder.mkdir()
        rw.write(folder / "recipe.json", {"id": "fake"})
        old = time.time() - 600
        os.utime(folder / "recipe.json", (old, old))
        rw.write(folder / "touched.json", {})  # folder mtime is now fresh
        st = server.state(folder)
        self.assertEqual(st["status"], "FAILED", st)
        self.assertIn("worker never started", st["error"])
        self.assertEqual(server.active_count(), 0)


class NoConsoleWindows(unittest.TestCase):
    """Brian's screen: no relay process may open a visible console window. Every subprocess call must pass creationflags
    (hidden console via CREATE_NO_WINDOW), and the detached-console flag must not appear in code (checked on the AST,
    so comments and docstrings do not count)."""
    MARKER = "DETACHED" + "_PROCESS"

    # Owner-pinned trusted scripts (recipes pin their sha256): they are not edited, so their subprocess calls are not
    # changed either. Their calls run as children of a worker, which has a hidden console, so they open no window.
    PINNED = {
        "owner_check.py": "a27335f5cdefce7b742d3c3f9f2144fb399ce34c620f9f475309bc0eb4d0bb13",
        "verify_harness2.py": "80a72edbf03e3f77a6563858e3f9ecbc3183b3fa256617872d2e277382286697",
    }

    def test_every_subprocess_call_passes_creationflags(self):
        bad = []
        for f in sorted(list(BASE.glob("*.py")) + list((BASE / "tests").glob("*.py"))):
            text = f.read_bytes()
            if f.name in self.PINNED:
                self.assertEqual(hashlib.sha256(text).hexdigest(), self.PINNED[f.name], f.name + " is pinned")
                continue
            tree = ast.parse(text.decode("utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
                        and node.func.attr in ("run", "Popen", "call", "check_call", "check_output")):
                    if not any(k.arg == "creationflags" for k in node.keywords):
                        bad.append("%s:%d no creationflags" % (f.name, node.lineno))
                named = ((isinstance(node, ast.Name) and node.id == self.MARKER)
                         or (isinstance(node, ast.Attribute) and node.attr == self.MARKER)
                         or (isinstance(node, ast.Constant) and node.value == self.MARKER))
                if named:
                    bad.append("%s:%d uses the detached-console flag" % (f.name, node.lineno))
        self.assertEqual(bad, [])


class Heartbeat(unittest.TestCase):
    def test_heartbeat_interval_and_staleness(self):
        self.assertLessEqual(rw.HEARTBEAT_S, 5)
        self.assertEqual(rw.STALE_S, 20)

    def test_heartbeat_file_carries_token_and_time(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        rw.start_heartbeat(root, "tok" * 10)
        time.sleep(0.3)
        hb = json.loads((root / "heartbeat").read_text(encoding="utf-8"))
        self.assertEqual(hb["token"], "tok" * 10)
        self.assertLess(time.time() - hb["time"], 2)


class RequestId(Env):
    def start(self, rid=None):
        if rid is None:
            return server.start_session("fake", "ack")
        return server.start_session("fake", "ack", request_id=rid)

    def finish(self, sid):
        (self.runs / sid / "FINISH").touch()
        deadline = time.monotonic() + 20
        while server.state(self.runs / sid)["status"] == "RUNNING" and time.monotonic() < deadline:
            time.sleep(0.2)

    def test_same_request_id_is_one_session(self):
        first = self.start("req-1")
        self.addCleanup(lambda: self.finish(first["session_id"]))
        second = self.start("req-1")
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["session_id"], first["session_id"])
        self.assertEqual(len(self.run_dirs()), 1)

    def test_different_request_ids_are_two_sessions(self):
        first = self.start("req-1")
        self.finish(first["session_id"])
        second = self.start("req-2")
        self.addCleanup(lambda: self.finish(second["session_id"]))
        self.assertNotEqual(first["session_id"], second["session_id"])
        self.assertNotIn("duplicate", second)
        self.assertEqual(len(self.run_dirs()), 2)

    def test_without_request_id_behaviour_unchanged(self):
        first = self.start()
        self.addCleanup(lambda: self.finish(first["session_id"]))
        with self.assertRaisesRegex(ValueError, "worker busy"):
            self.start()

    def test_invalid_request_id_refused(self):
        # ".." and "." are legal (the id is hashed, never used as a path); these are not.
        for bad in ["a b", "x" * 81, "x/y", "é", "a\n", "x;rm", "a/../b"]:
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "request id"):
                    self.start(bad)
        self.assertEqual(self.run_dirs(), [])

    @unittest.skipUnless(os.name == "nt", "process race on Windows")
    def test_exclusive_create_race_across_two_processes(self):
        starter = self.tmp / "start_once.py"
        starter.write_text(START_ONCE % {"base": str(BASE), "tmp": str(self.tmp),
                                         "runs": str(self.runs), "fake": str(self.fake)},
                           encoding="utf-8")
        procs = [subprocess.Popen([sys.executable, "-B", str(starter), "race-1"], creationflags=NO_WINDOW,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for _ in range(2)]
        outs = []
        for p in procs:
            out, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err)
            outs.append(json.loads(out.strip().splitlines()[-1]))
        self.addCleanup(lambda: self.finish(outs[0]["session_id"]))
        self.assertEqual(outs[0]["session_id"], outs[1]["session_id"])
        self.assertEqual(sum(1 for o in outs if o.get("duplicate")), 1)
        self.assertEqual(len(self.run_dirs()), 1)


if __name__ == "__main__":
    unittest.main()
