import contextlib
import io
import json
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
        self.next_reply = reply({"version": "V9", "pe_ack": "ACK1", "canonical": "CANON TEXT"})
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
        self.assertEqual(args, {"recipe_id": "my_recipe", "pe_ack": "ACK1"})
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
        kill.assert_called_once()
        self.assertEqual(kill.call_args[0][0], 555)
        self.assertFalse((self.tmp / relay_chat.PID_FILE).exists())

    def test_stop_without_pid_file_signals_nothing(self):
        with mock.patch.object(relay_chat.os, "kill") as kill:
            code, _ = self.go("stop")
        self.assertEqual(code, 0)
        kill.assert_not_called()

    def test_no_args_prints_howto(self):
        code, out = self.go()
        self.assertEqual(code, 0)
        self.assertIn(relay_chat.HOWTO, out)
        self.assertEqual(self.runs, [])


if __name__ == "__main__":
    unittest.main()
