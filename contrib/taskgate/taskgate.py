#!/usr/bin/env python3
"""taskgate: a task-design gate for Freehand, built on its `pre_bash` hook.

The model may look around (read-only commands) but may not run anything else until it has submitted a task spec
that passes the checks below. The owner's own check commands, not the model's, decide done. Standard library only.

    owner:  taskgate.py init --check unit="python -m pytest -q" --protect tests --doctrine PE.md
            taskgate.py launch -- freehand          # refuses to start if the gate is not in place
            taskgate.py accept --session S          # only after a PASS; the model cannot run it
    model:  taskgate.py draft <<'SPEC' ... SPEC     # submit the spec (frozen once it passes)
            taskgate.py done                        # run the owner's checks; PASS / FAIL / NEEDS_REVIEW

This is not a sandbox. It judges the command text Freehand hands to the hook. The hard boundary is the OS: run the
agent as a user that cannot write the gate home or config.json, or in a container (see README.md).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

HOOK_EVENTS = ("pre_bash", "post_bash")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", ".pytest_cache", ".mypy_cache"}
MAX_SPEC_CHARS = 20000
MAX_FILES = 20000
READ_ONLY_HEADS = {"ls", "cat", "head", "tail", "wc", "pwd", "grep", "rg", "find", "tree", "stat", "file"}
READ_ONLY_GIT = {"status", "log", "diff", "show", "ls-files", "rev-parse"}
SHELL_META = set(";&|<>`$(){}\\\n\r")
VAGUE = ["correctly", "properly", "appropriately", "as expected", "as needed", "works", "working", "well", "nice",
         "good", "better", "robust", "secure", "securely", "efficient", "efficiently", "fast", "clean", "simple",
         "easy", "etc", "and so on", "handle", "handles", "make sure", "ensure it", "user-friendly"]
VAGUE_RE = re.compile(r"(?<![\w-])(" + "|".join(re.escape(w) for w in VAGUE) + r")(?![\w-])", re.I)
PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|XXX|lorem)\b|\.\.\.|<[^<>\n]+>", re.I)
CONCRETE_RE = re.compile(r"`[^`\n]+`|\"[^\"\n]+\"|'[^'\n]+'|\b\d+\b|\b[\w./-]+\.\w{1,6}\b|exit (code|status)", re.I)
AC_FIELDS = ("given", "when", "then", "must not", "verify")
TEMPLATE = """Goal: <one sentence, 6+ words: the observable outcome>
In scope: src/foo.py, tests/test_foo.py
Out of scope: everything else (name what a reader might assume is included)
Assumptions: <one line, or "none">
AC-001: <what must be true>
Given: <starting state>
When: <action or trigger>
Then: <observable result: a quoted string, number, file, or exit code>
Must not: <prohibited side effect>
Verify: <a check name the owner configured> | manual: <what a person inspects>"""


class GateError(Exception):
    pass


# ------------------------------------------------------------------------------------------------ paths and state
def gate_home() -> Path:
    return Path(os.environ.get("TASKGATE_HOME") or (Path.home() / ".freehand-gate"))


def state_root() -> Path:
    """Where per-session state, receipts and the TAMPERED marker go. The agent's user must be able to write here and
    nowhere else in the gate (policy.json, this script and config.json stay read-only to it)."""
    return Path(os.environ.get("TASKGATE_STATE") or (gate_home() / "state"))


def freehand_home() -> Path:
    return Path(os.environ.get("FREEHAND_HOME") or (Path.home() / ".freehand"))


def sha(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def fwd(p: object) -> str:
    return str(p).replace("\\", "/")


def shell_word(p: str) -> str:
    """*p* as one word for bash and for cmd.exe alike: double-quoted only when it holds a space."""
    return f'"{p}"' if any(c.isspace() for c in p) else p


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def append_jsonl(path: Path, rec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")


def load_policy() -> dict:
    path = gate_home() / "policy.json"
    try:
        pol = read_json(path)
    except (OSError, ValueError) as exc:
        raise GateError(f"gate policy {fwd(path)} is missing or unreadable ({exc}); run `taskgate.py init`")
    if not isinstance(pol, dict) or pol.get("schema") != 1 or not isinstance(pol.get("checks"), dict):
        raise GateError(f"gate policy {fwd(path)} is not a schema-1 policy")
    return pol


def state_dir(session: str, cwd: str) -> Path:
    key = sha(f"{session}\0{os.path.normcase(os.path.realpath(cwd))}")[:16]
    return state_root() / key


def tree_snapshot(root: str) -> dict:
    """relative path -> sha256 of the content, for every file the gate can read (skips VCS and cache folders)."""
    out: dict = {}
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            full = os.path.join(base, name)
            rel = fwd(os.path.relpath(full, root))
            try:
                if os.path.islink(full):
                    out[rel] = "link:" + os.readlink(full)
                else:
                    digest = hashlib.sha256()
                    with open(full, "rb") as f:
                        for block in iter(lambda: f.read(1024 * 1024), b""):
                            digest.update(block)
                    out[rel] = digest.hexdigest()
            except OSError:
                out[rel] = "unreadable"
            if len(out) > MAX_FILES:
                raise GateError(f"more than {MAX_FILES} files under {root}; the gate will not snapshot it")
    return out


def changed_files(before: dict, after: dict) -> list:
    return sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))


def glob_to_re(pat: str) -> re.Pattern:
    pat = pat.strip().lstrip("./")
    if pat.endswith("/"):
        pat += "**"
    out, i = "", 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pat.startswith("**", i):
            out += ".*"
            i += 2
        elif pat[i] == "*":
            out += "[^/]*"
            i += 1
        elif pat[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pat[i])
            i += 1
    return re.compile(out + r"\Z")


def in_any(path: str, patterns: list) -> bool:
    return any(glob_to_re(p).match(path) or path.startswith(p.rstrip("/") + "/") for p in patterns)


# -------------------------------------------------------------------------------------------------- spec checks
def parse_spec(text: str) -> tuple:
    """Return (spec, errors). The format is closed: a line that is not a known key is an error, so nothing rides
    along unread."""
    errors: list = []
    spec: dict = {"goal": "", "in_scope": [], "out_scope": [], "assumptions": "", "acs": []}
    ac = None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^(goal|in scope|out of scope|assumptions)\s*:\s*(.*)$", line, re.I)
        a = re.match(r"^(AC-\d{3})\s*:\s*(.*)$", line)
        f = re.match(r"^(given|when|then|must not|verify)\s*:\s*(.*)$", line, re.I)
        if a:
            ac = {"id": a.group(1), "text": a.group(2).strip(), "line": n}
            spec["acs"].append(ac)
        elif f and ac is not None:
            key = f.group(1).lower()
            if key in ac:
                errors.append(f"line {n}: {ac['id']} has two '{f.group(1)}' lines")
            ac[key] = f.group(2).strip()
        elif m:
            key = m.group(1).lower()
            val = m.group(2).strip()
            if key == "goal":
                spec["goal"] = val
            elif key == "assumptions":
                spec["assumptions"] = val
            else:
                items = [x.strip() for x in val.split(",") if x.strip()]
                spec["in_scope" if key == "in scope" else "out_scope"] = items
            ac = None
        else:
            errors.append(f"line {n}: not a recognised spec line: {line[:60]!r}")
    return spec, errors


def check_spec(text: str, policy: dict) -> tuple:
    if len(text) > MAX_SPEC_CHARS:
        return None, [f"spec is {len(text)} characters; the limit is {MAX_SPEC_CHARS}"]
    spec, errors = parse_spec(text)
    names = policy["checks"]

    def vague(label: str, value: str) -> None:
        for m in VAGUE_RE.finditer(value):
            errors.append(f"{label}: '{m.group(1)}' is vague; say what is observable instead")
        if PLACEHOLDER_RE.search(value):
            errors.append(f"{label}: placeholder text left in ({value[:40]!r})")

    if len(spec["goal"].split()) < 6:
        errors.append("Goal: needs one sentence of at least 6 words")
    vague("Goal", spec["goal"])
    if not spec["in_scope"]:
        errors.append("In scope: list at least one file or folder, comma separated")
    for pat in spec["in_scope"]:
        bad = (pat.startswith(("/", "~")) or ".." in Path(pat).parts or pat in {".", "*", "**", "./", "**/*"}
               or PLACEHOLDER_RE.search(pat))
        if bad:
            errors.append(f"In scope: '{pat}' is absolute, parent-relative, placeholder or the whole project")
        elif in_any(pat.lstrip("./"), policy.get("protect", [])):
            errors.append(f"In scope: '{pat}' is protected by the owner and cannot be in scope")
    if not spec["out_scope"]:
        errors.append("Out of scope: name what is excluded (write 'nothing else' only if it is true)")
    if not spec["assumptions"]:
        errors.append("Assumptions: write them, or 'none'")
    vague("Assumptions", spec["assumptions"])
    acs = spec["acs"]
    if not acs:
        errors.append("no acceptance criteria: add AC-001 with Given/When/Then/Must not/Verify")
    seen: set = set()
    automated = 0
    for ac in acs:
        i = ac["id"]
        if i in seen:
            errors.append(f"{i}: duplicate id")
        seen.add(i)
        for key in AC_FIELDS:
            if not ac.get(key):
                errors.append(f"{i}: missing '{key.title() if key != 'must not' else 'Must not'}:'")
        for key in ("text", "given", "when", "then", "must not"):
            vague(f"{i} {key}", ac.get(key, ""))
        if ac.get("then") and not CONCRETE_RE.search(ac["then"]):
            errors.append(f"{i} then: name something observable: a quoted string, number, file or exit code")
        v = ac.get("verify", "")
        if v.lower().startswith("manual:"):
            if len(v[7:].split()) < 4:
                errors.append(f"{i} verify: 'manual:' needs at least 4 words saying what a person inspects")
        elif v:
            if v in names:
                automated += 1
            else:
                known = ", ".join(sorted(names)) or "none"
                errors.append(f"{i} verify: '{v}' is not an owner check; use one of: {known}")
    if acs and not automated:
        errors.append("at least one AC must Verify with an owner check, or nothing can PASS")
    missing_checks = sorted(set(names) - {ac.get("verify") for ac in acs})
    if missing_checks:
        errors.append("missing acceptance criteria for owner checks: " + ", ".join(missing_checks))
    return spec, errors


# ------------------------------------------------------------------------------------------------------- hook
def usage_text(pol: dict, extra: str = "") -> str:
    g = pol["gate_cmd"]
    checks = ", ".join(sorted(pol["checks"])) or "none"
    doc = ""
    if pol.get("doctrine"):
        doc = "\nRead each of these in full first, with exactly `cat <path>`: " + "; ".join(
            fwd(d["path"]) for d in pol["doctrine"]) + "."
    return (f"{extra}\nTASK GATE: only read-only commands run until a task spec passes.{doc}\n"
            f"Submit it with:\n{g} draft <<'SPEC'\n{TEMPLATE}\nSPEC\n"
            f"Owner checks you may cite in Verify: {checks}. Once it passes the spec is frozen. When finished run "
            f"`{g} done`; only the owner's checks decide done.")


def simple_read_only(cmd: str) -> bool:
    if not cmd or any(c in SHELL_META for c in cmd):
        return False
    try:
        toks = shlex.split(cmd)
    except ValueError:
        return False
    if not toks:
        return False
    head = os.path.basename(toks[0])
    if head == "git":
        rest = [t for t in toks[1:] if not t.startswith("-")]
        risky = ("--output", "--ext-diff", "-c", "-C", "--git-dir", "--work-tree", "--exec")
        return bool(rest) and rest[0] in READ_ONLY_GIT and not any(t.startswith(risky) for t in toks[1:])
    if head == "find":
        return not any(t in {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fls"} for t in toks)
    if head in {"rg"}:
        return not any(t.startswith(("--pre", "-z", "--search-zip")) for t in toks)
    return head in READ_ONLY_HEADS


def gate_forms(pol: dict, cmd: str) -> str | None:
    """'draft' | 'done' | 'status' when *cmd* is exactly one of the three gate commands, else None."""
    g = pol["gate_cmd"]
    if cmd == f"{g} done" or cmd == f"{g} status":
        return cmd.split()[-1]
    lines = cmd.split("\n")
    if len(lines) >= 3 and lines[0] == f"{g} draft <<'SPEC'" and lines[-1] == "SPEC" and "SPEC" not in lines[1:-1]:
        return "draft"
    return None


def protected_needles(pol: dict) -> list:
    needles = [fwd(gate_home()), fwd(state_root()), fwd(freehand_home() / "config.json"),
               ".freehand-gate", ".freehand/config", fwd(pol.get("script", ""))]
    return [n.lower() for n in needles if n]


def decide(ev: dict) -> tuple:
    """(allowed, reason). Every error path denies."""
    pol = load_policy()
    cmd = str(ev.get("command") or "").strip()
    cwd = str(ev.get("cwd") or os.getcwd())
    session = str(ev.get("session") or "")
    if not session:
        return False, "TASK GATE: the hook event carries no session id, so the gate cannot track state. Refusing."
    if (state_root() / "TAMPERED").exists():
        return False, "TASK GATE: TAMPERED marker present: the gate or config was changed. The owner must run doctor."
    form = gate_forms(pol, cmd)
    if form:
        return True, "gate command"
    low = cmd.replace("\\", "/").lower()
    if any(n in low for n in protected_needles(pol)):
        return False, "TASK GATE: a command may not name the gate, its home or Freehand's config.json. Refused."
    sd = state_dir(session, cwd)
    # doctrine reads: exactly `cat <file>` counts, and is always allowed
    for d in pol.get("doctrine", []):
        try:
            toks = shlex.split(cmd) if not any(c in SHELL_META for c in cmd) else []
        except ValueError:
            toks = []
        if len(toks) == 2 and toks[0] == "cat" and os.path.realpath(os.path.join(cwd, toks[1])) == os.path.realpath(
                d["path"]):
            if sha(Path(d["path"]).read_bytes()) != d["sha256"]:
                return False, f"TASK GATE: doctrine file {fwd(d['path'])} changed since init. Refusing."
            reads = read_json(sd / "reads.json") if (sd / "reads.json").exists() else {}
            reads[d["sha256"]] = True
            write_json(sd / "reads.json", reads)
            return True, "doctrine read recorded"
    spec_ok = (sd / "spec.json").exists() and read_json(sd / "spec.json").get("status") == "passed"
    if not spec_ok:
        if simple_read_only(cmd):
            return True, "read-only before spec"
        return False, usage_text(pol, "TASK GATE: command refused, no passing task spec yet.")
    reads = read_json(sd / "reads.json") if (sd / "reads.json").exists() else {}
    unread = [d for d in pol.get("doctrine", []) if not reads.get(d["sha256"])]
    if unread and not simple_read_only(cmd):
        return False, ("TASK GATE: read the doctrine in full before work (exactly `cat <path>`): "
                       + "; ".join(fwd(d["path"]) for d in unread))
    return True, "spec passed"


def cmd_hook(_: argparse.Namespace) -> int:
    event = None
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            raise GateError("hook input is not a JSON object")
        if event.get("event") == "post_bash":
            return post_bash(event)
        ok, reason = decide(event)
        if not ok:
            sys.stderr.write(reason + "\n")
            return 2
        return 0
    except Exception as exc:  # fail closed: any error is a refusal
        sys.stderr.write(f"TASK GATE: hook error, refusing ({type(exc).__name__}: {exc})\n")
        return 2


def config_hook_problems(pol: dict) -> list:
    """Why Freehand's config.json does not carry this gate's hooks (empty list: it does)."""
    path = freehand_home() / "config.json"
    try:
        data = read_json(path)
    except (OSError, ValueError) as exc:
        return [f"{fwd(path)} unreadable ({exc})"]
    hooks = data.get("hooks") if isinstance(data, dict) else None
    out = []
    for ev in HOOK_EVENTS:
        specs = (hooks or {}).get(ev) if isinstance(hooks, dict) else None
        specs = [specs] if isinstance(specs, (str, dict)) else (specs or [])
        cmds = [s if isinstance(s, str) else (s or {}).get("command") for s in specs]
        if f"{pol['gate_cmd']} hook" not in cmds:
            out.append(f"hooks.{ev} does not run the gate")
    return out


def post_bash(event: dict) -> int:
    """Observational: after every command, check the gate and config were not touched. Cannot block; it sets the
    TAMPERED marker, which makes the pre_bash side refuse everything and `launch` refuse to start."""
    pol = load_policy()
    problems = config_hook_problems(pol)
    try:
        body = {k: v for k, v in read_json(gate_home() / "policy.json").items() if k != "policy_sha256"}
        if sha(json.dumps(body, sort_keys=True)) != pol["policy_sha256"]:
            problems.append("policy.json no longer matches its recorded hash")
    except (OSError, ValueError):
        problems.append("policy.json unreadable")
    if problems or sha(Path(pol["script"]).read_bytes()) != pol["script_sha256"]:
        state_root().mkdir(parents=True, exist_ok=True)
        (state_root() / "TAMPERED").write_text(json.dumps({"at": time.time(), "problems": problems}), encoding="utf-8")
    return 0


# -------------------------------------------------------------------------------------------- model commands
def need_spec_state(session: str, cwd: str) -> tuple:
    sd = state_dir(session, cwd)
    try:
        return sd, read_json(sd / "spec.json")
    except (OSError, ValueError):
        return sd, {}


def session_from_env() -> str:
    s = os.environ.get("FREEHAND_SESSION", "")
    if not s:
        raise GateError("FREEHAND_SESSION is not set; run this from a Freehand session")
    return os.path.basename(os.path.normpath(s))      # Freehand sets the session directory; hooks see its name


def cmd_draft(_: argparse.Namespace) -> int:
    pol = load_policy()
    session, cwd = session_from_env(), os.getcwd()
    sd, cur = need_spec_state(session, cwd)
    if cur.get("status") == "passed":
        print("spec already passed and is frozen for this session; the owner can run `reset` to start over")
        return 1
    text = sys.stdin.read()
    spec, errors = check_spec(text, pol)
    if errors:
        print("SPEC FAIL (" + str(len(errors)) + "):")
        for e in errors:
            print(" - " + e)
        print("Fix every item and run draft again.")
        return 1
    write_json(sd / "spec.json", {"status": "passed", "sha256": sha(text), "spec": spec, "at": time.time(),
                                  "session": session, "cwd": os.path.realpath(cwd),
                                  "baseline": tree_snapshot(cwd), "policy_sha256": pol["policy_sha256"]})
    (sd / "spec.md").write_text(text, encoding="utf-8")
    append_jsonl(state_root() / "receipts.jsonl", {"kind": "spec", "session": session, "spec_sha256": sha(text),
                                                  "policy_sha256": pol["policy_sha256"], "at": time.time()})
    print(f"SPEC PASS sha256={sha(text)[:12]}. In scope: {', '.join(spec['in_scope'])}. Spec is now frozen. "
          f"Implement it, then run `{pol['gate_cmd']} done`.")
    return 0


def run_check(cmd: str, cwd: str, timeout: int) -> dict:
    t0 = time.time()
    try:
        p = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
        rc, out = p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        rc, out = 124, f"timed out after {timeout}s"
    return {"command": cmd, "exit": rc, "tail": out[-1500:], "seconds": round(time.time() - t0, 2)}


def evaluate(session: str, cwd: str, pol: dict) -> dict:
    sd, st = need_spec_state(session, cwd)
    if st.get("status") != "passed":
        raise GateError("no passing task spec for this session")
    spec = st["spec"]
    after = tree_snapshot(cwd)
    changed = changed_files(st["baseline"], after)
    scope = spec["in_scope"]
    outside = [p for p in changed if not in_any(p, scope)]
    touched_protected = [p for p in changed if in_any(p, pol.get("protect", []))]
    wanted = sorted(pol["checks"])  # every owner check is mandatory, not model-selected
    results = {n: run_check(pol["checks"][n], cwd, int(pol.get("check_timeout", 900))) for n in wanted}
    manual = [ac["id"] for ac in spec["acs"] if ac["verify"].lower().startswith("manual:")]
    reasons = [f"check '{n}' exited {r['exit']}" for n, r in results.items() if r["exit"] != 0]
    reasons += [f"changed outside scope: {p}" for p in outside]
    reasons += [f"changed a protected path: {p}" for p in touched_protected]
    warnings = []
    if not changed:
        warnings.append("no files changed since the spec passed")
    verdict = "FAIL" if reasons else ("NEEDS_REVIEW" if manual else "PASS")
    return {"kind": "done", "verdict": verdict, "reasons": reasons, "warnings": warnings, "manual_acs": manual,
            "checks": results, "changed": changed, "spec_sha256": st["sha256"], "policy_sha256": pol["policy_sha256"],
            "tree_sha256": sha(json.dumps(after, sort_keys=True)), "session": session, "at": time.time()}


def cmd_done(_: argparse.Namespace) -> int:
    pol = load_policy()
    session, cwd = session_from_env(), os.getcwd()
    rec = evaluate(session, cwd, pol)
    append_jsonl(state_root() / "receipts.jsonl", rec)
    sd = state_dir(session, cwd)
    write_json(sd / "last_done.json", rec)
    for n, r in rec["checks"].items():
        print(f"== check {n}: exit {r['exit']}\n{r['tail']}")
    for line in rec["reasons"] + rec["warnings"]:
        print("- " + line)
    if rec["manual_acs"]:
        print("- manual ACs for the owner to inspect: " + ", ".join(rec["manual_acs"]))
    print(f"VERDICT: {rec['verdict']}  (the owner still has to accept it; you cannot)")
    return 0 if rec["verdict"] == "PASS" else 1


def cmd_status(_: argparse.Namespace) -> int:
    load_policy()
    sd, st = need_spec_state(session_from_env(), os.getcwd())
    print(f"spec: {st.get('status', 'none')}")
    if st:
        print((sd / "spec.md").read_text(encoding="utf-8"))
    return 0


# -------------------------------------------------------------------------------------------- owner commands
def cmd_init(a: argparse.Namespace) -> int:
    script = os.path.realpath(__file__)
    py = fwd(sys.executable)
    checks = {}
    for item in a.check or []:
        name, _, c = item.partition("=")
        if not name or not c or not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
            raise GateError(f"--check wants name=command with a lowercase name, got {item!r}")
        checks[name] = c
    doctrine = []
    for p in a.doctrine or []:
        full = os.path.realpath(p)
        doctrine.append({"path": full, "sha256": sha(Path(full).read_bytes())})
    pol = {"schema": 1, "checks": checks, "protect": [x.rstrip("/") for x in a.protect or []],
           "doctrine": doctrine, "check_timeout": a.check_timeout, "script": fwd(script),
           "script_sha256": sha(Path(script).read_bytes()), "gate_cmd": f"{shell_word(py)} {shell_word(fwd(script))}"}
    pol["policy_sha256"] = sha(json.dumps({k: v for k, v in pol.items() if k != "policy_sha256"}, sort_keys=True))
    gate_home().mkdir(parents=True, exist_ok=True)
    write_json(gate_home() / "policy.json", pol)
    state_root().mkdir(parents=True, exist_ok=True)
    (state_root() / "TAMPERED").unlink(missing_ok=True)
    cfg_path = freehand_home() / "config.json"
    try:
        cfg = read_json(cfg_path) if cfg_path.exists() else {}
    except ValueError as exc:
        raise GateError(f"{fwd(cfg_path)} is not valid JSON ({exc}); fix it first")
    hooks = cfg.setdefault("hooks", {})
    for ev in HOOK_EVENTS:
        keep = [s for s in ([hooks[ev]] if isinstance(hooks.get(ev), (str, dict)) else hooks.get(ev, []))
                if "taskgate.py" not in (s if isinstance(s, str) else str(s.get("command", "")))]
        hooks[ev] = [{"command": f"{pol['gate_cmd']} hook", "timeout_s": 30}] + keep
    write_json(cfg_path, cfg)
    print(f"gate installed: policy {fwd(gate_home() / 'policy.json')}, hooks in {fwd(cfg_path)}")
    print("Next: make config.json and the gate home read-only to the agent's user (README.md), then `launch`.")
    return 0


def cmd_doctor(_: argparse.Namespace) -> int:
    pol = load_policy()
    problems = config_hook_problems(pol)
    if (state_root() / "TAMPERED").exists():
        problems.append("TAMPERED marker present: " + (state_root() / "TAMPERED").read_text(encoding="utf-8"))
    if sha(Path(pol["script"]).read_bytes()) != pol["script_sha256"]:
        problems.append("gate script changed since init")
    for d in pol.get("doctrine", []):
        if sha(Path(d["path"]).read_bytes()) != d["sha256"]:
            problems.append(f"doctrine file changed: {fwd(d['path'])}")
    weak = [p for p in (freehand_home() / "config.json", gate_home() / "policy.json", Path(pol["script"]))
            if os.access(p, os.W_OK)]
    for p in problems:
        print("PROBLEM: " + p)
    for p in weak:
        print(f"WEAK: {fwd(p)} is writable by this user, so a model's commands could change it")
    print("doctor: " + ("FAIL" if problems else ("OK, but not hardened" if weak else "OK")))
    return 1 if problems else 0


def cmd_launch(a: argparse.Namespace) -> int:
    if cmd_doctor(a) != 0:
        print("launch refused", file=sys.stderr)
        return 1
    if [p for p in (freehand_home() / "config.json", gate_home() / "policy.json", Path(load_policy()["script"])) if os.access(p, os.W_OK)] \
            and not a.allow_writable:
        print("launch refused: the agent's user can write the gate files. Harden them (README.md) or pass "
              "--allow-writable to accept the risk.", file=sys.stderr)
        return 1
    rest = [x for x in a.rest if x != "--"] or ["freehand"]
    os.execvp(rest[0], rest)
    return 0


def cmd_accept(a: argparse.Namespace) -> int:
    pol = load_policy()
    cwd = os.path.realpath(a.project or os.getcwd())
    rec = evaluate(a.session, cwd, pol)       # recomputed here: nothing the agent could write is trusted as a verdict
    ok = rec["verdict"] == "PASS" or (rec["verdict"] == "NEEDS_REVIEW" and a.reviewed)
    if not ok:
        raise GateError(f"verdict now is {rec['verdict']} ({'; '.join(rec['reasons']) or 'manual ACs'}); accept needs "
                        "PASS (or NEEDS_REVIEW with --reviewed)")
    append_jsonl(state_root() / "receipts.jsonl", dict(rec, kind="accept", note=a.note or ""))
    print("accepted")
    return 0


def cmd_reset(a: argparse.Namespace) -> int:
    load_policy()
    sd = state_dir(a.session, os.path.realpath(a.project or os.getcwd()))
    for name in ("spec.json", "spec.md", "reads.json", "last_done.json"):
        (sd / name).unlink(missing_ok=True)
    print("reset")
    return 0


def main(argv: list | None = None) -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):      # Freehand reads and writes UTF-8; Windows defaults to ANSI
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="taskgate", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("hook", cmd_hook), ("draft", cmd_draft), ("done", cmd_done), ("status", cmd_status),
                     ("doctor", cmd_doctor)):
        sub.add_parser(name).set_defaults(fn=fn)
    p = sub.add_parser("init")
    p.add_argument("--check", action="append", metavar="NAME=COMMAND")
    p.add_argument("--protect", action="append", metavar="PATH")
    p.add_argument("--doctrine", action="append", metavar="FILE")
    p.add_argument("--check-timeout", type=int, default=900)
    p.set_defaults(fn=cmd_init)
    p = sub.add_parser("launch")
    p.add_argument("--allow-writable", action="store_true")
    p.add_argument("rest", nargs=argparse.REMAINDER)
    p.set_defaults(fn=cmd_launch)
    for name, fn in (("accept", cmd_accept), ("reset", cmd_reset)):
        p = sub.add_parser(name)
        p.add_argument("--session", required=True)
        p.add_argument("--project")
        p.add_argument("--note")
        p.add_argument("--reviewed", action="store_true")
        p.set_defaults(fn=fn)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except GateError as exc:
        print(f"taskgate: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
