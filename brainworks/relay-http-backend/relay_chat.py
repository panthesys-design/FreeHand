"""Plain-word front end for the local relay MCP backend (no JSON typed by the caller)."""
import hashlib
import json
import os
import re
import secrets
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
OUTPUT_FILE = "relay-chat-last-output.txt"
LAST_SESSION_FILE = ".relay-chat-last-session"
WAIT_DEFAULT, WAIT_CAP = 40, 120
OUT = []  # lines destined for OUTPUT_FILE, reset per command

HOWTO = """HOW TO USE THIS RELAY
These are the owner's PE rules and they govern the work. Run `pe` first and read the output in full.
Then `recipes`. Then `start <recipe_id> <PE_ACK> [request_id]`.
If the request_id is omitted one is generated and printed as REQUEST_ID. If unsure whether a start went through, run the same start again with that REQUEST_ID: it returns the existing session (DUPLICATE: yes) instead of starting new work.
Loop: `pending <session_id>` (or `wait <session_id> [seconds]` to poll until it changes), then `cmd <session_id> <request_id> <command_id>` or
`final <session_id> <request_id> <text...>`, always with the real request id from `pending`.
Finish with `receipt <session_id>` and report only what the receipt shows.
For a work recipe use write last <request_id> <file_id> --file <path> for an editable file.
Only approved command ids exist - there is no shell route.
A session id can be written `last` (the newest session). `last` alone shows it and its status.
`selfcheck` tests the PE gate without running a recipe. If an output is lost, re-read
relay-chat-last-output.txt in this folder (the `pe` file omits the long rules body).
A STOP_REASON line means the session is not running normally; report it as is.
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
    for name in ("CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):  # never DETACHED_PROCESS: it gives children a visible console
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
    argv = [relay_python(), "-B", str(BASE / "client.py"), tool]
    # File bodies can exceed Windows command line limits. client.py also accepts JSON on stdin.
    payload = json.dumps(args or {})
    if (args or {}).get("kind") == "write":
        transport = {"input": payload}
    else:
        argv.append(payload)
        transport = {"stdin": subprocess.DEVNULL}
    env = dict(os.environ, PYTHONUTF8="1")
    proc = subprocess.run(argv, cwd=str(BASE), env=env, capture_output=True,
                          encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **transport)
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


def emit(text, to_file=True):
    print(text)
    if to_file:
        OUT.append(str(text))


def show(obj):
    emit(json.dumps(obj, indent=2, ensure_ascii=False))


def save_output(argv):
    try:
        (BASE / OUTPUT_FILE).write_text(
            "\n".join(["COMMAND: " + " ".join(argv)] + OUT) + "\n", encoding="utf-8")
    except OSError:
        pass  # recovery aid only; never fail the command over it


def newest_run():
    runs = BASE / "runs"
    dirs = [d for d in runs.iterdir() if d.is_dir()] if runs.is_dir() else []
    return max(dirs, key=lambda d: d.stat().st_mtime).name if dirs else None


def last_session():
    """Return (session_id, source) for the most recent session."""
    f = BASE / LAST_SESSION_FILE
    if f.is_file() and f.read_text(encoding="utf-8").strip():
        return f.read_text(encoding="utf-8").strip(), LAST_SESSION_FILE
    newest = newest_run()
    if newest:
        return newest, "newest directory in runs"
    raise RelayError("no last session: %s is missing and runs/ is empty" % LAST_SESSION_FILE)


def sid_of(word):
    return last_session()[0] if word == "last" else word


def stop_reason(obj):
    """Fixed word for a session that is not running normally, from server.py state()."""
    if isinstance(obj, dict) and isinstance(obj.get("receipt"), dict):  # get_receipt wrapper
        obj = obj["receipt"]
    if not isinstance(obj, dict):
        return None
    if obj.get("stop_reason") == "DECISION_TIMEOUT":  # relay_worker.py decision_timeout_receipt
        return "DECISION_TIMEOUT"
    status = obj.get("status")
    if status == "ORPHANED":  # server.py:32, no worker process known after a server restart
        return "ORPHANED_AFTER_SERVER_RESTART"
    if status == "RUNNING" and obj.get("cancel_requested"):  # server.py:32
        return "CANCEL_REQUESTED"
    if status == "FAILED" and obj.get("error") == "worker exited without receipt":  # older server output
        return "WORKER_EXITED_WITHOUT_RECEIPT"
    if status == "FAILED" and str(obj.get("error", "")).startswith("worker lost"):  # server.py worker_live
        return "WORKER_LOST"
    if status == "FAILED" and str(obj.get("error", "")).startswith("worker never started"):  # server.py state()
        return "WORKER_NEVER_STARTED"
    if status == "FAILED" and str(obj.get("error", "")).startswith("worker did not start"):  # server.py launch_worker
        return "WORKER_DID_NOT_START"
    if status == "STALLED":  # server.py state(): worker pid still running, heartbeat stale
        return "WORKER_STALLED"
    if status == "CANCELLED":  # receipt written by relay_worker.py:87
        return "CANCELLED"
    if status in ("VERIFIED", "ACCEPTED_PENDING_OWNER_REVIEW", "RUNNING", "STARTING", "EXECUTING",
                  "WAITING_FOR_CHAT_DECISION"):
        return None
    if status == "FAILED":  # receipt from a worker exception; its "error" field says what broke
        return "WORKER_ERROR"
    if status:  # INCOMPLETE: finished but not VERIFIED
        return "CANNOT_VERIFY"
    return None


def show_with_reason(obj):
    show(obj)
    reason = stop_reason(obj)
    if reason:
        emit("STOP_REASON: " + reason)
    elif receipt_status(obj) == "ACCEPTED_PENDING_OWNER_REVIEW":
        emit("NOTE: mechanical checks passed; owner review pending (not owner-approved)")


def receipt_status(obj):
    if isinstance(obj, dict) and isinstance(obj.get("receipt"), dict):  # get_receipt wrapper
        obj = obj["receipt"]
    return obj.get("status") if isinstance(obj, dict) else None


def wait_for(sid, seconds):
    n = max(1, min(int(seconds), WAIT_CAP))
    deadline = time.monotonic() + n
    while True:
        try:
            r = call_tool("read_pending_request", {"session_id": sid})
        except RelayError as exc:
            if "not used for general-work" not in str(exc):
                raise
            # General-work run: no chat decisions; the outcome is its status until the receipt exists.
            r = call_tool("session_status", {"session_id": sid})
            if not (isinstance(r, dict) and r.get("status") in ("RUNNING", "STALLED")):
                show_with_reason(r)
                return 0
            if time.monotonic() >= deadline:
                show(r)
                emit("STOP_REASON: STILL_EXECUTING_AFTER_%dS" % n)
                return 1
            time.sleep(1)
            continue
        if not (isinstance(r, dict) and r.get("status") in ("STARTING", "EXECUTING")):
            show_with_reason(r)
            return 0
        if time.monotonic() >= deadline:
            show(r)
            emit("STOP_REASON: STILL_EXECUTING_AFTER_%dS" % n)
            return 1
        time.sleep(1)


def selfcheck():
    """Control check of the PE gate; no recipe is run."""
    ok = True

    def report(passed, text):
        nonlocal ok
        ok = ok and passed
        emit("%s (%s)" % ("PASS" if passed else "FAIL", text))

    try:
        r = call_tool("pe_rules")
        ca = r.get("code_aid") or {}
        good = bool(r.get("version")) and bool(re.fullmatch(r"[0-9a-f]{64}", str(r.get("pe_ack"))))
        report(good, "a: pe_rules returns a version and a 64-hex pe_ack")
        report(bool(ca.get("release_id")) and bool(re.fullmatch(r"[0-9a-f]{64}", str(ca.get("canonical_sha256")))),
               "a2: pe_rules carries Code Aid (%s)" % ca.get("release_id"))
    except (RelayError, AttributeError) as exc:
        report(False, "a: pe_rules failed: %s" % exc)
    recipes = []
    try:
        recipes = call_tool("list_recipes")["recipes"]
        report(len(recipes) >= 1, "b: list_recipes returns %d recipe(s)" % len(recipes))
    except (RelayError, KeyError, TypeError) as exc:
        report(False, "b: list_recipes failed: %s" % exc)
    if not recipes:
        report(False, "c: no recipe to test the gate with")
    else:
        try:
            r = call_tool("start_session", {"recipe_id": recipes[0]["id"], "pe_ack": "0" * 64})
            sid = r.get("session_id") if isinstance(r, dict) else None
            if sid:
                try:
                    call_tool("cancel_session", {"session_id": sid})
                except RelayError:
                    pass
            report(False, "c: start with a bad pe_ack was NOT refused (session %s)" % sid)
        except RelayError as exc:
            report("PE rules not loaded" in str(exc), "c: bad pe_ack refused: %s" % exc)
    try:
        word, sk_path, root = probe_skill()
        found = call_tool("search_skills", {"query": word})["results"]
        report(len(found) >= 1, "d: search_skills finds %r from INDEX.md (%d result(s))" % (word, len(found)))
        sid = found[0]["skill_id"]
        got = call_tool("read_skill", {"skill_id": sid})
        local = hashlib.sha256((root / sid).read_bytes()).hexdigest()
        report(got["sha256"] == local, "e: read_skill returns %s with matching sha256" % sid)
    except (RelayError, OSError, ValueError, KeyError, IndexError) as exc:
        report(False, "d/e: skills check failed: %s" % exc)
    emit("SELFCHECK: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def stop_server():
    # Stops only the recorded server tree. Workers are started detached (server.py launch_worker),
    # so they are not in this tree and keep running; a restarted server finds them from their run folders.
    pid_path = BASE / PID_FILE
    if not pid_path.is_file():
        emit("no recorded server pid; nothing to stop")
        return
    pid = int(pid_path.read_text(encoding="utf-8").strip())
    try:
        if os.name == "nt":  # the venv launcher spawns the real server as a child
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            os.kill(pid, 15)
        (BASE / ".local-test-token").unlink(missing_ok=True)
        emit("stopped server pid %s" % pid)
    except (OSError, subprocess.CalledProcessError) as exc:
        emit("could not signal pid %s (%s); it may already be gone" % (pid, exc))
    pid_path.unlink()


USAGE = """USAGE (skills are read-only; follow PE and Code Aid from pe_rules):
  skills <words...>                 search the skill library; prints skill_id, name, tags, description
  skill <skill_id>                  read the skill's SKILL.md (tags, sha256, text)
  skill <skill_id> <file>           read a text file in that skill's folder
  skill <skill_id> --files          list the files in that skill's folder
  work "<task>" <checks.json> [source|-] [request_id]
                                    general work: Haiku does it in a run folder; the relay runs your checks
                                    and a second Haiku review. Results stay in the run folder."""


def skills_table(rows):
    """Compact table lines: header, then one line per skill (skill_id, name, tags, one-line description)."""
    lines = ["%-60s %-30s %-28s %s" % ("SKILL_ID", "NAME", "TAGS", "DESCRIPTION")]
    for r in rows:
        desc = " ".join(str(r.get("description", "")).split())[:110]
        tags = ", ".join(r.get("tags") or []) or "-"
        mark = "  (MISSING)" if r.get("missing") else ""
        lines.append("%-60s %-30s %-28s %s%s" % (r["skill_id"], str(r.get("name", ""))[:30], tags[:28], desc, mark))
    return lines


def skills_root_for_check():
    cfg = BASE / "machine.json"
    try:
        v = json.loads(cfg.read_text(encoding="utf-8-sig")).get("skills_root")
    except (OSError, ValueError):
        v = None
    return Path(v) if v else Path("C:/Brainworks/Skills")


def probe_skill():
    """A word and a skill_id taken from the real INDEX.md at run time (first line that is not DUPLICATE)."""
    root = skills_root_for_check()
    for line in (root / "INDEX.md").read_text(encoding="utf-8", errors="replace").splitlines():
        if " | " not in line or "[DUPLICATE]" in line.split(" | ", 1)[0]:
            continue
        name = line.split(" [", 1)[0].split(" | ", 1)[0].strip()
        words = re.findall(r"[A-Za-z0-9]{3,}", name)
        path = line.rsplit(" | ", 1)[-1].strip()
        if words and path.endswith("SKILL.md"):
            return words[0], path, root
    raise RelayError("no usable line in %s" % (root / "INDEX.md"))


def run(argv):
    cmd, rest = (argv[0], argv[1:]) if argv else ("help", [])
    if cmd == "skills":
        if not rest:
            raise RelayError("usage error: `skills` needs at least one word; run `help`")
        r = call_tool("search_skills", {"query": " ".join(rest)})
        for line in skills_table(r["results"]):
            emit(line)
        emit("COUNT: %d (showing %d)" % (r["count"], len(r["results"])))
        emit("NOTE: " + r["note"])
        emit("REMINDER: " + r["reminder"])
        return 0
    if cmd == "skill":
        if not rest:
            raise RelayError("usage error: `skill` needs a skill_id; run `help`")
        if len(rest) > 1 and rest[1] == "--files":
            r = call_tool("read_skill", {"skill_id": rest[0], "file": ""})
            for f in r["files"]:
                emit(f)
            emit("REMINDER: " + r["reminder"])
            return 0
        args = {"skill_id": rest[0]} if len(rest) == 1 else {"skill_id": rest[0], "file": rest[1]}
        r = call_tool("read_skill", args)
        emit("SKILL_ID: %s" % r["skill_id"])
        emit("FILE: %s" % r["file"])
        emit("TAGS: %s" % (", ".join(r["tags"]) or "-"))
        emit("SHA256: %s" % r["sha256"])
        emit(r["text"], to_file=False)
        emit("REMINDER: " + r["reminder"])
        return 0
    need = {"work": 2, "start": 2, "pending": 1, "cmd": 3, "final": 3, "status": 1,
            "write": 5, "receipt": 1, "cancel": 1, "wait": 1}
    if cmd in need and len(rest) < need[cmd]:
        raise RelayError("usage error: `%s` needs %d argument(s); run `help`" % (cmd, need[cmd]))
    if cmd in ("pending", "cmd", "write", "final", "status", "receipt", "cancel", "wait"):
        rest = [sid_of(rest[0])] + rest[1:]
    if cmd == "pe":
        r = call_tool("pe_rules")
        emit("PE VERSION: %s sha256=%s" % (r["version"], r["canonical_sha256"]))
        ca = r["code_aid"]
        emit("CODE_AID VERSION: %s release=%s sha256=%s" % (ca["version"], ca["release_id"], ca["canonical_sha256"]))
        emit("PE_ACK: %s" % r["pe_ack"])
        emit(HOWTO)
        emit(r["canonical"], to_file=False)
        OUT.append("(the canonical PE rules body was printed to stdout only, not saved here)")
    elif cmd == "recipes":
        for rec in call_tool("list_recipes")["recipes"]:
            ids = [c["id"] if isinstance(c, dict) else str(c) for c in rec["commands"]]
            emit("%s\n  task: %s\n  commands: %s" % (rec["id"], rec["task"], ", ".join(ids)))
            emit("  kind: " + rec.get("kind", "check"))
            if rec.get("domain"):
                emit("  domain: " + rec["domain"])
            if rec.get("skill"):
                skill = rec["skill"]
                emit("  skill: %s (%s) sha256 %s" % (skill.get("name", ""), skill["file"], skill["sha256"]))
            if rec.get("done_when"):
                emit("  done_when: " + rec["done_when"])
    elif cmd == "work":
        # work "<task>" <checks-json-file> [source|-] [request_id]: a general-work run (Haiku does it, the relay checks and reviews it).
        task, checks_file = rest[0], rest[1]
        source = rest[2] if len(rest) > 2 and rest[2] != "-" else ""
        rid = rest[3] if len(rest) > 3 else secrets.token_hex(8)
        try:
            checks = json.loads(Path(checks_file).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise RelayError("checks file unreadable (%s): %s" % (checks_file, exc))
        pe_ack = call_tool("pe_rules")["pe_ack"]
        r = call_tool("start_work", {"pe_ack": pe_ack, "task": task, "checks": checks, "source": source, "request_id": rid})
        (BASE / LAST_SESSION_FILE).write_text(r["session_id"], encoding="utf-8")
        emit("SESSION: %s" % r["session_id"])
        emit("REQUEST_ID: %s" % rid)
        if r.get("duplicate"):
            emit("DUPLICATE: yes (same request id; nothing new was started)")
        emit("STATUS: %s" % r.get("status"))
        emit("Results stay in the run folder (work/). Nothing is copied back to the source; copy results out yourself.")
    elif cmd == "start":
        rid = rest[2] if len(rest) > 2 else secrets.token_hex(8)
        r = call_tool("start_session", {"recipe_id": rest[0], "pe_ack": rest[1], "request_id": rid})
        (BASE / LAST_SESSION_FILE).write_text(r["session_id"], encoding="utf-8")
        emit("SESSION: %s" % r["session_id"])
        emit("REQUEST_ID: %s" % rid)
        if r.get("duplicate"):
            emit("DUPLICATE: yes (same recipe and request id; nothing new was started)")
        emit("STATUS: %s" % r.get("status"))
        reason = stop_reason(r)
        if reason:
            emit("STOP_REASON: " + reason)
        emit("If unsure whether this start went through, run: start %s %s %s" % (rest[0], rest[1], rid))
    elif cmd == "last":
        sid, source = last_session()
        emit("SESSION: %s\nSOURCE: %s" % (sid, source))
        show_with_reason(call_tool("session_status", {"session_id": sid}))
    elif cmd == "pending":
        show_with_reason(call_tool("read_pending_request", {"session_id": rest[0]}))
    elif cmd == "wait":
        return wait_for(rest[0], rest[1] if len(rest) > 1 else WAIT_DEFAULT)
    elif cmd == "selfcheck":
        return selfcheck()
    elif cmd == "cmd":
        show(call_tool("submit_decision", {"session_id": rest[0], "request_id": int(rest[1]),
                                           "kind": "command", "command_id": rest[2]}))
    elif cmd == "write":
        if len(rest) != 5 or rest[3] != "--file":
            raise RelayError("usage: write last <request_id> <file_id> --file <path>")
        with Path(rest[4]).open(encoding="utf-8-sig") as source:
            text = source.read(60001)
        if not 1 <= len(text) <= 60000:
            raise RelayError("write text must be 1..60000 characters")
        show(call_tool("submit_decision", {"session_id": rest[0], "request_id": int(rest[1]),
                                           "kind": "write", "file_id": rest[2], "text": text}))
    elif cmd == "final":
        show(call_tool("submit_decision", {"session_id": rest[0], "request_id": int(rest[1]),
                                           "kind": "final", "text": " ".join(rest[2:])}))
    elif cmd in ("status", "receipt", "cancel"):
        tool = {"status": "session_status", "receipt": "get_receipt",
                "cancel": "cancel_session"}[cmd]
        result = call_tool(tool, {"session_id": rest[0]})
        if cmd == "cancel":
            show(result)
        else:
            show_with_reason(result)
    elif cmd == "stop":
        stop_server()
    elif cmd == "help":
        emit(HOWTO)
        emit(USAGE)
    else:
        raise RelayError("unknown command %r; run `help`" % cmd)
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    argv = sys.argv[1:] if argv is None else argv
    del OUT[:]
    code = 0
    try:
        code = run(argv)
    except (RelayError, ValueError, OSError) as exc:
        emit("ERROR: %s" % exc)
        code = 1
    save_output(argv)
    return code


if __name__ == "__main__":
    sys.exit(main())
