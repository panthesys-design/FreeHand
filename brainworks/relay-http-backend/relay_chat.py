"""Plain-word front end for the local relay MCP backend (no JSON typed by the caller)."""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
HOST, PORT = "127.0.0.1", 18769
WAIT_SECONDS = 20
PID_FILE = ".relay-chat-server.pid"
LOG_FILE = "relay-chat-server.log"

HOWTO = """HOW TO USE THIS RELAY
These are the owner's PE rules and they govern the work. Run `pe` first and read the output in full.
Then `recipes`. Then `start <recipe_id> <PE_ACK>`.
Loop: `pending <session_id>`, then `cmd <session_id> <request_id> <command_id>` or
`final <session_id> <request_id> <text...>`, always with the real request id from `pending`.
Finish with `receipt <session_id>` and report only what the receipt shows.
Only approved command ids exist - there is no shell route.
Other commands: status, cancel, stop."""


class RelayError(Exception):
    pass


def relay_python():
    override = os.environ.get("BRAINWORKS_RELAY_PYTHON")
    if override:
        return override
    venv = (Path.home() / "Brainworks-Freehand-Relay-Plugin" / ".venv"
            / "Scripts" / "python.exe")
    return str(venv) if venv.is_file() else sys.executable


def port_open():
    try:
        with socket.create_connection((HOST, PORT), timeout=1):
            return True
    except OSError:
        return False


def ensure_server():
    if port_open():
        return
    flags = 0
    for name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
        flags |= getattr(subprocess, name, 0)
    with open(BASE / LOG_FILE, "ab") as log:
        proc = subprocess.Popen(
            [relay_python(), "-B", str(BASE / "server.py"), "--http"],
            cwd=str(BASE), stdout=log, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, creationflags=flags)
    (BASE / PID_FILE).write_text(str(proc.pid), encoding="utf-8")
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if port_open():
            return
        time.sleep(0.5)
    raise RelayError("server did not start listening on %s:%s within %s s; see %s"
                     % (HOST, PORT, WAIT_SECONDS, BASE / LOG_FILE))


def call_tool(tool, args=None):
    ensure_server()
    argv = [relay_python(), "-B", str(BASE / "client.py"), tool, json.dumps(args or {})]
    env = dict(os.environ, PYTHONUTF8="1")
    proc = subprocess.run(argv, cwd=str(BASE), env=env, capture_output=True,
                          stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if proc.returncode != 0 or not lines:
        raise RelayError("client failed (exit %s): %s"
                         % (proc.returncode, ((proc.stderr or "") + (proc.stdout or "")).strip()))
    try:
        reply = json.loads(lines[-1])
    except ValueError:
        raise RelayError("client gave non-JSON output: " + lines[-1])
    result = unwrap(reply.get("result"))
    if reply.get("is_error"):
        raise RelayError("tool error: " + (result if isinstance(result, str)
                                           else json.dumps(result, ensure_ascii=False)))
    return result


def unwrap(result):
    """The client returns either the tool's dict or a list of text items holding it as JSON."""
    if isinstance(result, list) and result and isinstance(result[0], dict) and "text" in result[0]:
        text = result[0]["text"]
        try:
            result = json.loads(text)
        except ValueError:
            return text
    if isinstance(result, dict) and set(result) == {"result"}:
        result = result["result"]
    return result


def show(obj):
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def stop_server():
    pid_path = BASE / PID_FILE
    if not pid_path.is_file():
        print("no recorded server pid; nothing to stop")
        return
    pid = int(pid_path.read_text(encoding="utf-8").strip())
    try:
        if os.name == "nt":  # the venv launcher spawns the real server as a child
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=True)
        else:
            os.kill(pid, 15)
        (BASE / ".local-test-token").unlink(missing_ok=True)
        print("stopped server pid %s" % pid)
    except (OSError, subprocess.CalledProcessError) as exc:
        print("could not signal pid %s (%s); it may already be gone" % (pid, exc))
    pid_path.unlink()


def run(argv):
    cmd, rest = (argv[0], argv[1:]) if argv else ("help", [])
    need = {"start": 2, "pending": 1, "cmd": 3, "final": 3, "status": 1,
            "receipt": 1, "cancel": 1}
    if cmd in need and len(rest) < need[cmd]:
        raise RelayError("usage error: `%s` needs %d argument(s); run `help`" % (cmd, need[cmd]))
    if cmd == "pe":
        r = call_tool("pe_rules")
        print("PE VERSION: %s" % r["version"])
        print("PE_ACK: %s" % r["pe_ack"])
        print(HOWTO)
        print(r["canonical"])
    elif cmd == "recipes":
        for rec in call_tool("list_recipes")["recipes"]:
            ids = [c["id"] if isinstance(c, dict) else str(c) for c in rec["commands"]]
            print("%s\n  task: %s\n  commands: %s" % (rec["id"], rec["task"], ", ".join(ids)))
    elif cmd == "start":
        r = call_tool("start_session", {"recipe_id": rest[0], "pe_ack": rest[1]})
        print("SESSION: %s" % r["session_id"])
    elif cmd == "pending":
        show(call_tool("read_pending_request", {"session_id": rest[0]}))
    elif cmd == "cmd":
        show(call_tool("submit_decision", {"session_id": rest[0], "request_id": int(rest[1]),
                                           "kind": "command", "command_id": rest[2]}))
    elif cmd == "final":
        show(call_tool("submit_decision", {"session_id": rest[0], "request_id": int(rest[1]),
                                           "kind": "final", "text": " ".join(rest[2:])}))
    elif cmd in ("status", "receipt", "cancel"):
        tool = {"status": "session_status", "receipt": "get_receipt",
                "cancel": "cancel_session"}[cmd]
        show(call_tool(tool, {"session_id": rest[0]}))
    elif cmd == "stop":
        stop_server()
    elif cmd == "help":
        print(HOWTO)
    else:
        raise RelayError("unknown command %r; run `help`" % cmd)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        run(sys.argv[1:] if argv is None else argv)
    except (RelayError, ValueError) as exc:
        print("ERROR: %s" % exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
