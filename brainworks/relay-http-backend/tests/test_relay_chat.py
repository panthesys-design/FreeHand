import hashlib
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import relay_chat  # noqa: E402


def reply(result, is_error=False):
    out = json.dumps({"is_error": is_error, "result": result})
    return subprocess.CompletedProcess([], 0, stdout=out + "\n", stderr="")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.listening = True
        self.runs = []
        self.next_reply = reply({})
        for target, new in [
            (relay_chat, {"BASE": self.tmp, "WAIT_SECONDS": 0.05}),
        ]:
            for k, v in new.items():
                p = mock.patch.object(target, k, v)
                p.start()
                self.addCleanup(p.stop)
        for name, fn in [("port_open", lambda: self.listening),
                         ("run", self.fake_run)]:
            tgt = relay_chat if name == "port_open" else relay_chat.subprocess
            p = mock.patch.object(tgt, name, fn)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(relay_chat.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.dict("os.environ", {"BRAINWORKS_RELAY_PYTHON": "PY"})
        p.start()
        self.addCleanup(p.stop)

    def fake_run(self, argv, **kw):
        self.runs.append((argv, kw))
        return self.next_reply

    def go(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = relay_chat.main(list(argv))
        return code, buf.getvalue()

    def sent(self):
        argv, _ = self.runs[-1]
        return argv[3], json.loads(argv[4])


class Tests(Base):
    def test_pe(self):
        self.next_reply = reply({"version": "V9", "pe_ack": "ACK1", "canonical": "CANON TEXT", "canonical_sha256": "0" * 64, "code_aid": {"version": "0.2.1", "release_id": "CA-0.2.1-r0002", "canonical_sha256": "4b650e5c4785025dee7bd65e3c5c527356717d7a1c0bfef5b4ada8ca1e9cbe17", "canonical": "CA"}})
        code, out = self.go("pe")
        self.assertEqual(code, 0)
        self.assertIn("PE VERSION: V9", out)
        self.assertIn("PE_ACK: ACK1", out)
        self.assertIn(relay_chat.HOWTO, out)
        self.assertIn("CANON TEXT", out)
        self.assertLess(out.index("PE_ACK"), out.index(relay_chat.HOWTO))
        self.assertLess(out.index(relay_chat.HOWTO), out.index("CANON TEXT"))

    def test_start_json_is_one_argv_element(self):
        self.next_reply = reply({"session_id": "abc"})
        code, out = self.go("start", "my_recipe", "ACK1")
        self.assertEqual(code, 0)
        self.assertIn("abc", out)
        tool, args = self.sent()
        self.assertEqual(tool, "start_session")
        # request_id is generated per invocation (new in relay restart work); the PE ack gate is unchanged.
        self.assertEqual({k: v for k, v in args.items() if k != "request_id"},
                         {"recipe_id": "my_recipe", "pe_ack": "ACK1"})
        self.assertRegex(args["request_id"], r"^[A-Za-z0-9_.:-]{1,80}$")
        argv, kw = self.runs[-1]
        self.assertEqual(len(argv), 5)
        self.assertNotIn("shell", kw)
        self.assertEqual(kw["env"]["PYTHONUTF8"], "1")

    def test_cmd_int_request_id(self):
        self.go("cmd", "sid", "7", "run_x")
        tool, args = self.sent()
        self.assertEqual(tool, "submit_decision")
        self.assertEqual(args, {"session_id": "sid", "request_id": 7,
                                "kind": "command", "command_id": "run_x"})
        self.assertIsInstance(args["request_id"], int)

    def test_final_joins_words(self):
        self.go("final", "sid", "3", "all", "done", "ok")
        _, args = self.sent()
        self.assertEqual(args["kind"], "final")
        self.assertEqual(args["request_id"], 3)
        self.assertEqual(args["text"], "all done ok")

    def test_is_error_exit_1(self):
        self.next_reply = reply("boom text", is_error=True)
        code, out = self.go("status", "sid")
        self.assertEqual(code, 1)
        self.assertIn("boom text", out)

    def test_not_listening_starts_server(self):
        self.listening = False
        opened = []

        def fake_popen(argv, **kw):
            opened.append((argv, kw))
            self.listening = True
            return mock.Mock(pid=4242)

        with mock.patch.object(relay_chat.subprocess, "Popen", fake_popen):
            code, _ = self.go("status", "sid")
        self.assertEqual(code, 0)
        self.assertEqual(len(opened), 1)
        argv, kw = opened[0]
        self.assertEqual(argv[1:], ["-B", str(self.tmp / "server.py"), "--http"])
        self.assertEqual(kw["cwd"], str(self.tmp))
        self.assertEqual((self.tmp / relay_chat.PID_FILE).read_text(), "4242")

    def test_already_listening_no_popen(self):
        with mock.patch.object(relay_chat.subprocess, "Popen") as popen:
            code, _ = self.go("status", "sid")
        self.assertEqual(code, 0)
        popen.assert_not_called()

    def test_port_never_opens(self):
        self.listening = False
        with mock.patch.object(relay_chat.subprocess, "Popen",
                               return_value=mock.Mock(pid=1)):
            code, out = self.go("status", "sid")
        self.assertEqual(code, 1)
        self.assertIn("did not start listening", out)
        self.assertEqual(self.runs, [])

    def test_stop_only_recorded_pid(self):
        (self.tmp / relay_chat.PID_FILE).write_text("555")
        with mock.patch.object(relay_chat.os, "kill") as kill:
            code, _ = self.go("stop")
        self.assertEqual(code, 0)
        if os.name == "nt":
            kill.assert_not_called()
            self.assertEqual([argv for argv, _ in self.runs], [["taskkill", "/PID", "555", "/T", "/F"]])
        else:
            kill.assert_called_once()
            self.assertEqual(kill.call_args[0][0], 555)
        self.assertFalse((self.tmp / relay_chat.PID_FILE).exists())

    def test_stop_without_pid_file_signals_nothing(self):
        with mock.patch.object(relay_chat.os, "kill") as kill:
            code, _ = self.go("stop")
        self.assertEqual(code, 0)
        kill.assert_not_called()
        self.assertEqual(self.runs, [])

    def test_no_args_prints_howto(self):
        code, out = self.go()
        self.assertEqual(code, 0)
        self.assertIn(relay_chat.HOWTO, out)
        self.assertEqual(self.runs, [])


class Recovery(Base):
    def last_output(self):
        return (self.tmp / relay_chat.OUTPUT_FILE).read_text(encoding="utf-8")

    def test_output_file_written(self):
        self.next_reply = reply({"status": "STARTING"})
        code, out = self.go("pending", "sid")
        text = self.last_output()
        self.assertEqual(text.splitlines()[0], "COMMAND: pending sid")
        self.assertIn("STARTING", text)

    def test_output_file_has_error(self):
        self.next_reply = reply("boom", is_error=True)
        code, _ = self.go("status", "sid")
        self.assertEqual(code, 1)
        self.assertIn("ERROR: tool error: boom", self.last_output())

    def test_output_file_overwritten(self):
        self.go("help")
        self.go("stop")
        self.assertTrue(self.last_output().startswith("COMMAND: stop"))
        self.assertNotIn("HOW TO USE", self.last_output())

    def test_pe_body_not_in_file(self):
        self.next_reply = reply({"version": "V9", "pe_ack": "ACK1", "canonical": "CANON TEXT", "canonical_sha256": "0" * 64, "code_aid": {"version": "0.2.1", "release_id": "CA-0.2.1-r0002", "canonical_sha256": "4b650e5c4785025dee7bd65e3c5c527356717d7a1c0bfef5b4ada8ca1e9cbe17", "canonical": "CA"}})
        _, out = self.go("pe")
        self.assertIn("CANON TEXT", out)
        text = self.last_output()
        self.assertNotIn("CANON TEXT", text)
        self.assertIn("PE VERSION: V9", text)
        self.assertIn("PE_ACK: ACK1", text)
        self.assertIn(relay_chat.HOWTO, text)
        self.assertIn("stdout only", text)

    def test_start_writes_last_session(self):
        self.next_reply = reply({"session_id": "abc123"})
        self.go("start", "r", "ACK")
        self.assertEqual((self.tmp / relay_chat.LAST_SESSION_FILE).read_text(), "abc123")

    def test_start_generates_and_prints_request_id(self):
        self.next_reply = reply({"session_id": "abc", "status": "RUNNING"})
        code, out = self.go("start", "r", "ACK")
        self.assertEqual(code, 0)
        _, args = self.sent()
        self.assertRegex(args["request_id"], r"^[A-Za-z0-9_.:-]{1,80}$")
        self.assertIn("REQUEST_ID: " + args["request_id"], out)
        self.assertIn("start r ACK " + args["request_id"], out)

    def test_start_passes_given_request_id(self):
        self.next_reply = reply({"session_id": "abc", "status": "RUNNING"})
        code, out = self.go("start", "r", "ACK", "REQ-A")
        self.assertEqual(code, 0)
        _, args = self.sent()
        self.assertEqual(args["request_id"], "REQ-A")
        self.assertIn("REQUEST_ID: REQ-A", out)

    def test_start_duplicate_is_reported(self):
        self.next_reply = reply({"session_id": "abc", "status": "VERIFIED", "duplicate": True})
        code, out = self.go("start", "r", "ACK", "REQ-A")
        self.assertEqual(code, 0)
        self.assertIn("DUPLICATE: yes", out)
        self.assertIn("SESSION: abc", out)
        self.assertIn("STATUS: VERIFIED", out)

    def test_usage_text_mentions_request_id(self):
        self.assertIn("[request_id]", relay_chat.HOWTO)

    def test_last_via_file(self):
        (self.tmp / relay_chat.LAST_SESSION_FILE).write_text("fromfile")
        self.next_reply = reply({"status": "RUNNING"})
        code, out = self.go("last")
        self.assertEqual(code, 0)
        self.assertIn("SESSION: fromfile", out)
        self.assertIn(relay_chat.LAST_SESSION_FILE, out)
        tool, args = self.sent()
        self.assertEqual((tool, args), ("session_status", {"session_id": "fromfile"}))

    def test_last_via_runs_fallback(self):
        runs = self.tmp / "runs"
        for name, mtime in (("old", 1000), ("new", 2000)):
            d = runs / name
            d.mkdir(parents=True)
            os.utime(d, (mtime, mtime))
        self.next_reply = reply({"status": "RUNNING"})
        code, out = self.go("last")
        self.assertEqual(code, 0)
        self.assertIn("SESSION: new", out)
        self.assertIn("runs", out)
        self.assertEqual(self.sent()[1], {"session_id": "new"})

    def test_last_nothing_is_error(self):
        code, out = self.go("last")
        self.assertEqual(code, 1)
        self.assertIn("ERROR: no last session", out)
        self.assertEqual(self.runs, [])

    def test_last_as_session_id(self):
        (self.tmp / relay_chat.LAST_SESSION_FILE).write_text("sidX")
        for cmd in (("pending", "last"), ("status", "last"), ("receipt", "last"),
                    ("cancel", "last"), ("wait", "last", "1"),
                    ("cmd", "last", "4", "run_x"), ("final", "last", "4", "done")):
            self.next_reply = reply({"status": "WAITING_FOR_CHAT_DECISION"})
            self.go(*cmd)
            self.assertEqual(self.sent()[1]["session_id"], "sidX", cmd)


class WaitAndReasons(Base):
    def replies(self, *results):
        it = iter(results)
        p = mock.patch.object(relay_chat.subprocess, "run", lambda argv, **kw: reply(next(it)))
        p.start()
        self.addCleanup(p.stop)

    def test_wait_success(self):
        self.replies({"status": "STARTING"}, {"status": "EXECUTING"},
                     {"status": "WAITING_FOR_CHAT_DECISION", "request_id": 2})
        code, out = self.go("wait", "sid", "10")
        self.assertEqual(code, 0)
        self.assertIn("WAITING_FOR_CHAT_DECISION", out)
        self.assertNotIn("STOP_REASON", out)

    def test_wait_timeout(self):
        self.replies(*[{"status": "EXECUTING"}] * 10)
        clock = iter([0, 1, 2, 3, 4, 5, 6])
        with mock.patch.object(relay_chat.time, "monotonic", lambda: next(clock)):
            code, out = self.go("wait", "sid", "3")
        self.assertEqual(code, 1)
        self.assertIn("EXECUTING", out)
        self.assertIn("STOP_REASON: STILL_EXECUTING_AFTER_3S", out)

    def test_wait_cap_and_default(self):
        self.replies({"status": "STARTING"})
        clock = iter([0, 1000])
        with mock.patch.object(relay_chat.time, "monotonic", lambda: next(clock)):
            _, out = self.go("wait", "sid", "9999")
        self.assertIn("AFTER_120S", out)
        self.replies({"status": "STARTING"})
        clock = iter([0, 1000])
        with mock.patch.object(relay_chat.time, "monotonic", lambda: next(clock)):
            _, out = self.go("wait", "sid")
        self.assertIn("AFTER_40S", out)

    def test_wait_terminal_status_has_reason(self):
        self.replies({"status": "ORPHANED", "cancel_requested": False})
        _, out = self.go("wait", "sid")
        self.assertIn("STOP_REASON: ORPHANED_AFTER_SERVER_RESTART", out)

    def reason_of(self, cmd, result):
        self.replies(result)
        _, out = self.go(cmd, "sid")
        lines = [ln for ln in out.splitlines() if ln.startswith("STOP_REASON")]
        return lines[0][len("STOP_REASON: "):] if lines else None

    def test_reason_mapping(self):
        cases = [
            ({"status": "FAILED", "runtime_exit": 1, "error": "worker exited without receipt"},
             "WORKER_EXITED_WITHOUT_RECEIPT"),
            ({"status": "ORPHANED", "cancel_requested": False}, "ORPHANED_AFTER_SERVER_RESTART"),
            ({"status": "RUNNING", "cancel_requested": True}, "CANCEL_REQUESTED"),
            ({"status": "CANCELLED", "runtime_exit": 0}, "CANCELLED"),
            ({"status": "INCOMPLETE", "runtime_exit": 0}, "CANNOT_VERIFY"),
            ({"status": "FAILED", "error": "ValueError: x"}, "WORKER_ERROR"),
            ({"status": "RUNNING", "cancel_requested": False}, None),
            ({"status": "STARTING"}, None),
            ({"status": "WAITING_FOR_CHAT_DECISION", "request_id": 1}, None),
            ({"status": "VERIFIED"}, None),
        ]
        for result, want in cases:
            for cmd in ("status", "pending"):
                self.assertEqual(self.reason_of(cmd, result), want, (cmd, result))

    def test_stalled_reason(self):
        self.assertEqual(self.reason_of("status", {"status": "STALLED", "error": "x"}), "WORKER_STALLED")

    def test_receipt_wrapper(self):
        self.assertEqual(self.reason_of("receipt", {"session_id": "s", "receipt": {"status": "INCOMPLETE"}}),
                         "CANNOT_VERIFY")
        self.assertIsNone(self.reason_of("receipt", {"session_id": "s", "receipt": {"status": "VERIFIED"}}))

    def test_reason_is_final_line(self):
        self.replies({"status": "INCOMPLETE"})
        _, out = self.go("status", "sid")
        self.assertEqual(out.strip().splitlines()[-1], "STOP_REASON: CANNOT_VERIFY")

    def test_pe_start_error_text_kept(self):
        p = mock.patch.object(relay_chat, "call_tool", side_effect=relay_chat.RelayError(
            "tool error: PE rules not loaded in this conversation"))
        p.start()
        self.addCleanup(p.stop)
        code, out = self.go("start", "r", "bad")
        self.assertEqual(code, 1)
        self.assertIn("ERROR: tool error: PE rules not loaded in this conversation", out)


class Selfcheck(Base):
    ACK = "a" * 64

    def setUp(self):
        super().setUp()
        self.skills = self.tmp / "skills"
        write_file = self.skills / "x"
        write_file.mkdir(parents=True)
        (write_file / "SKILL.md").write_text("tdd skill", encoding="utf-8")
        p = mock.patch.object(relay_chat, "probe_skill", lambda: ("tdd", "x/SKILL.md", self.skills))
        p.start()
        self.addCleanup(p.stop)

    def tools(self, gate_open=False):
        calls = []

        def fake(tool, args=None):
            calls.append((tool, args))
            if tool == "pe_rules":
                return {"version": "V1", "pe_ack": self.ACK, "canonical": "x", "canonical_sha256": "0" * 64, "code_aid": {"version": "0.2.1", "release_id": "CA-0.2.1-r0002", "canonical_sha256": "4b650e5c4785025dee7bd65e3c5c527356717d7a1c0bfef5b4ada8ca1e9cbe17", "canonical": "CA"}}
            if tool == "list_recipes":
                return {"recipes": [{"id": "r1", "task": "t", "commands": []}]}
            if tool == "search_skills":
                return {"results": [{"skill_id": "x/SKILL.md", "name": "tdd"}]}
            if tool == "read_skill":
                return {"sha256": hashlib.sha256((self.skills / "x" / "SKILL.md").read_bytes()).hexdigest()}
            if tool == "start_session":
                if gate_open:
                    return {"session_id": "leak", "status": "RUNNING"}
                raise relay_chat.RelayError("tool error: PE rules not loaded in this conversation")
            return {}
        p = mock.patch.object(relay_chat, "call_tool", fake)
        p.start()
        self.addCleanup(p.stop)
        return calls

    def test_pass(self):
        calls = self.tools()
        code, out = self.go("selfcheck")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("PASS ("), 6)  # a, a2 (Code Aid), b, c, d, e (skills)
        self.assertIn("PASS (a2: pe_rules carries Code Aid", out)
        self.assertIn("SELFCHECK: PASS", out)
        self.assertEqual(calls[2], ("start_session", {"recipe_id": "r1", "pe_ack": "0" * 64}))
        self.assertIn("SELFCHECK: PASS", (self.tmp / relay_chat.OUTPUT_FILE).read_text())

    def test_fail_when_gate_lets_start_through(self):
        calls = self.tools(gate_open=True)
        code, out = self.go("selfcheck")
        self.assertEqual(code, 1)
        self.assertIn("FAIL (c:", out)
        self.assertIn("SELFCHECK: FAIL", out)
        self.assertIn(("cancel_session", {"session_id": "leak"}), calls)

    def test_fail_on_bad_ack_and_no_recipes(self):
        def fake(tool, args=None):
            if tool == "pe_rules":
                return {"version": "V1", "pe_ack": "short"}
            return {"recipes": []}
        with mock.patch.object(relay_chat, "call_tool", fake):
            code, out = self.go("selfcheck")
        self.assertEqual(code, 1)
        self.assertIn("FAIL (a:", out)
        self.assertIn("FAIL (b:", out)
        self.assertIn("SELFCHECK: FAIL", out)


if __name__ == "__main__":
    unittest.main()
