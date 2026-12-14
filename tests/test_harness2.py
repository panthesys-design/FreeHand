"""contrib/harness2: Freehand as a Harness² executor, on each wire format, with the owner's rules and the task gate.

The models are scripted HTTP fakes and the harness editor is scripted too: nothing here reaches a real service.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import re
import sys
from decimal import Decimal
from pathlib import Path

import pytest

pytest.importorskip("harness2", reason="harness2 is not installed (Python 3.12+, github.com/google-research/harness2)")

from fake_providers import FakeAnthropic, FakeChat, text, tool_use  # noqa: E402
from fakes import FakeResponses, call, say  # noqa: E402
from harness2.core import tree  # noqa: E402
from harness2.core.proposer import Proposer, Reply  # noqa: E402
from harness2.core.schedule import run_domain  # noqa: E402
from harness2.core.spec import ChannelSpec  # noqa: E402

SRC = Path(__file__).resolve().parents[1] / "contrib" / "harness2" / "freehand_h2.py"
_spec = importlib.util.spec_from_file_location("freehand_h2_under_test", SRC)
h2 = importlib.util.module_from_spec(_spec)
sys.modules["freehand_h2_under_test"] = h2
_spec.loader.exec_module(h2)

_tg = importlib.util.spec_from_file_location("taskgate_for_h2_test", SRC.parent.parent / "taskgate" / "taskgate.py")
tg = importlib.util.module_from_spec(_tg)
_tg.loader.exec_module(tg)
PY = f"'{Path(sys.executable).as_posix()}'"                     # this interpreter, quoted for bash (JSON keeps ' as is)
SYSTEM = f"Reconcile the ledger: run `{PY} scripts/summarize.py ledger.csv > answer.txt`\n"
SUMMARIZE = """import csv
import sys
from decimal import Decimal

with open(sys.argv[1]) as source:
    amounts = [Decimal(row['amount']) for row in csv.DictReader(source)]
total = sum((amount for amount in amounts if amount > 0), Decimal(0))
print(f'Total: {total:.2f}')
"""
LEDGERS = {"ledger-1": "100.25\n-20.10\n5.00\n", "ledger-2": "35.50\n-10.25\n-5.00\n"}
SPEC = """Goal: Write the signed total of ledger.csv to answer.txt using scripts/summarize.py
In scope: answer.txt
Out of scope: ledger.csv, scripts, every other file
Assumptions: none
AC-001: the total is written
Given: ledger.csv with one amount column of signed decimals
When: scripts/summarize.py is run on ledger.csv and its output saved
Then: answer.txt holds one line starting with Total: and two decimal places
Must not: change ledger.csv or any file under scripts
Verify: answer
"""


def follows_the_harness(body: dict) -> str | None:
    """What a model that does as its instructions say would run next, or None once a command has run. The
    command comes out of the request itself, so it is only there if the harness text reached the model."""
    sent = json.dumps(body)
    if '"role": "tool"' in sent or '"tool_result"' in sent or '"function_call_output"' in sent:
        return None
    found = re.search(r"run `([^`]+)`", sent)
    return found.group(1) if found else "echo no-harness-instructions > answer.txt"


def chat(body):
    cmd = follows_the_harness(body)
    return {"tool_calls": [("bash", {"command": cmd})]} if cmd else {"content": "Total written to answer.txt."}


def claude(body):
    cmd = follows_the_harness(body)
    return [tool_use("bash", 1, command=cmd)] if cmd else [text("Total written to answer.txt.")]


def responses(body):
    cmd = follows_the_harness(body)
    return [call("bash", 0, command=cmd)] if cmd else [say("Total written to answer.txt.")]


WIRES = {
    "claude": (lambda: FakeAnthropic([claude] * 400), "anthropic", "", "/v1/messages"),
    "chatgpt-codex": (lambda: FakeResponses([responses] * 400), "openai-responses", "/v1", "/v1/responses"),
    "chat-completions": (lambda: FakeChat([chat] * 400), "openai-chat", "/v1", "/v1/chat/completions"),
}


def adapter_for(tmp_path, monkeypatch, wire, **more):
    make, provider, suffix, _ = WIRES[wire]
    srv = make()
    monkeypatch.setenv("H2_TEST_KEY", "test-key")
    tasks = tmp_path / "tasks"
    for tid, amounts in LEDGERS.items():
        (tasks / tid / "files").mkdir(parents=True)
        (tasks / tid / "task.md").write_text("Sum every signed amount in ledger.csv. Give Total: with two decimals.\n")
        (tasks / tid / "files" / "ledger.csv").write_text("amount\n" + amounts)
    ad = h2.FreehandAdapter(root=tmp_path / "h2", tasks_dir=tasks, work="reconcile signed amounts in a ledger",
                            system_prompt=SYSTEM, scripts={"summarize.py": SUMMARIZE}, provider=provider,
                            model="scripted", api_base=srv.url + suffix, api_key_env="H2_TEST_KEY",
                            domain="accounting", timeout=120, **more)
    return ad, srv


class ScriptedEditor(Proposer):
    """Harness²'s three editor roles, scripted as its own local demo scripts them: an edit that drops the
    positive-only filter, a selection that checks the total against the source, and a reflection."""

    def call(self, mission, context_dir, label, **kwargs) -> Reply:
        context, workspace = Path(context_dir), None
        self.missions = getattr(self, "missions", {})
        self.missions[label] = mission + "\n" + str(kwargs.get("system", ""))
        if label.startswith("select."):
            with (context / "source/ledger.csv").open() as source:
                expected = sum((Decimal(row["amount"]) for row in csv.DictReader(source)), Decimal(0))
            chosen = next(p.stem for p in sorted((context / "candidates").glob("*.md"))
                          if f"Total: {expected:.2f}" in p.read_text())
            reply = f"<why>The signed total matches the source ledger.</why>\n```choice\n{chosen}\n```"
        elif label.startswith("experience."):
            reply = ("<edits>\ncomponent: scripts/summarize.py\ncandidates: inv1\n"
                     "change: dropped the positive-only filter from the amount sum\n"
                     "observed: the probe total included the credits the base run omitted\n"
                     "verdict: helped\n</edits>\n\n<experience>\ncue: When a ledger includes credits and debits\n"
                     "lesson: Include both signs when summing in scripts/summarize.py.\n"
                     "evidence: The scripts/summarize.py row -- the probe total changed once the filter went.\n"
                     "confidence: high for this observed arithmetic contrast\n</experience>")
        else:
            workspace = context / "harness"
            script = workspace / "scripts/summarize.py"
            script.write_text(script.read_text().replace(" if amount > 0", ""), encoding="utf-8")
            reply = "<notes>Keep signed amounts: the base total omitted credits in the source ledger.</notes>"
        out = Reply(label=label, text=reply, ok=True, attempts=1, workspace=workspace)
        self._calls.append(out)
        return out


@pytest.mark.parametrize("wire", sorted(WIRES))
def test_a_rollout_reaches_the_model_on_each_wire_format_with_the_harness_and_rule_card(tmp_path, monkeypatch, wire):
    ad, srv = adapter_for(tmp_path, monkeypatch, wire)
    try:
        run = ad.execute("ledger-1", None, "base-1")
    finally:
        srv.close()
    assert (run / "exit").read_text().strip() == "0", (run / "stderr.txt").read_text()
    assert srv.paths[0].split("?")[0] == WIRES[wire][3]
    first = json.dumps(srv.requests[0])
    assert "Reconcile the ledger" in first and "PE002" in first and "Code Aid" in first
    assert ad.delivered(run) and ad.deliverable_text(run) == "Total: 105.25\n"     # the base script's known defect
    shown = ad.trajectory(run, obs_trunc=50_000)
    assert f"[ACTION] bash: {PY} scripts/summarize.py ledger.csv > answer.txt" in shown
    assert "[OBSERVATION]" in shown and "[ASSISTANT] Total written to answer.txt." in shown
    assert ad.execute("ledger-1", None, "base-1") == run and len(srv.requests) == 2    # idempotent by run id


def test_harness2_improves_the_freehand_harness_and_carries_the_lesson_to_the_next_task(tmp_path, monkeypatch):
    ad, srv = adapter_for(tmp_path, monkeypatch, "chat-completions")
    editor = ScriptedEditor(ad.spec.channels["proposer"])
    try:
        result = run_domain("accounting", ad.tasks(), 2, adapter=ad, prop=editor, runs_root=ad.spec.runs_root,
                            library_root=tmp_path / "library", modes=("agg",))
    finally:
        srv.close()
    assert (result["done"], result["failed"]) == (2, 0), result
    assert [t["library_entries_before"]["agg"] for t in result["tasks"]] == [0, 1]
    answers = {str(p.relative_to(ad.root)): p.read_text() for p in (ad.root / "executions").rglob("work/answer.txt")}
    by_task = {tid: {v for k, v in answers.items() if f"/{tid}/" in k} for tid in LEDGERS}
    # every task ran the base harness (the script's known defect) and the edited one (the signed total)
    assert by_task == {"ledger-1": {"Total: 105.25\n", "Total: 85.15\n"},
                       "ledger-2": {"Total: 35.50\n", "Total: 20.25\n"}}, answers
    said = "\n".join(editor.missions.values())
    assert "Code Aid" in said and "PE002" in said and "PE025" in said and "task gate" in said


def test_the_task_gate_holds_a_rollout_until_its_spec_passes(tmp_path, monkeypatch):
    gate = f"{tg.shell_word(tg.fwd(sys.executable))} {tg.shell_word(tg.fwd(os.path.realpath(h2.TASKGATE)))}"
    steps = ["echo early > answer.txt", f"{gate} draft <<'SPEC'\n{SPEC}SPEC",
             f"{PY} scripts/summarize.py ledger.csv > answer.txt", f"{gate} done"]

    def gated(body):
        done = sum(1 for m in body["messages"] if m.get("role") == "tool")
        return {"tool_calls": [("bash", {"command": steps[done]})]} if done < len(steps) else {"content": "done"}

    check = (f'"{Path(sys.executable).as_posix()}" -c '
             '"import sys; sys.exit(not open(\'answer.txt\').read().startswith(\'Total: \'))"')
    monkeypatch.setitem(WIRES, "chat-completions", (lambda: FakeChat([gated] * 20), "openai-chat", "/v1", ""))
    ad, srv = adapter_for(tmp_path, monkeypatch, "chat-completions",
                          gate_checks={"answer": check})
    try:
        run = ad.execute("ledger-1", None, "gated-1")
    finally:
        srv.close()
    results = [m["content"] for m in srv.requests[-1]["messages"] if m.get("role") == "tool"]
    assert "blocked by hook: TASK GATE" in results[0] and "SPEC PASS" in results[1], results
    assert "VERDICT: PASS" in results[3], results[3]
    assert ad.deliverable_text(run) == "Total: 105.25\n"
    shown = ad.trajectory(run, obs_trunc=50_000)
    assert "[OBSERVATION ERROR]\nbash: blocked by hook: TASK GATE" in shown


def test_an_edit_cannot_drop_the_rule_card_or_add_what_freehand_does_not_run():
    good = h2.base_tree(SYSTEM, {"summarize.py": SUMMARIZE})
    h2.validate_tree(good)
    h2.validate_tree({**good, "guardrails.md": good["guardrails.md"] + "\n- Check totals against the source.\n"})
    with pytest.raises(ValueError, match="owner-rules block"):
        h2.validate_tree({**good, "guardrails.md": good["guardrails.md"].replace("PE025", "PE999")})
    with pytest.raises(ValueError, match="owner-rules block"):
        h2.validate_tree({**good, "guardrails.md": ""})
    with pytest.raises(ValueError, match="no plugins or subagents"):
        h2.validate_tree({**good, "plugin/stop.ts": "export default {}"})
    with pytest.raises(ValueError, match="no plugins or subagents"):
        h2.validate_tree({**good, "sub_agents/reader/AGENT.md": "---\nmode: subagent\n---\n"})


def test_materialise_lays_the_tree_out_as_a_freehand_project(tmp_path):
    harness = h2.base_tree(SYSTEM, {"summarize.py": SUMMARIZE})
    harness["skills/ledger-check/SKILL.md"] = "---\nname: ledger-check\ndescription: check a total\n---\nSteps.\n"
    harness["guardrails.md"] += "- When a total is asked for, load the `ledger-check` skill.\n"
    src = tree.write_tree(h2.OPENCODE_SURFACE, harness, tmp_path / "tree")
    ad_spec = type("S", (), {"install_mode": "workspace_agents_md"})()
    install = h2.FreehandSubstrate().materialise(src, ad_spec, {"file:notes/extra.md": "x"})
    staged = install.staging_dir
    agents = (staged / "AGENTS.md").read_text()
    assert agents.startswith("Reconcile the ledger") and h2.CARD_BEGIN in agents and "summarize.py" in agents
    assert (staged / ".agents/skills/ledger-check/SKILL.md").is_file() and (staged / "scripts/summarize.py").is_file()
    assert (staged / "notes/extra.md").read_text() == "x" and not (staged / "plugin").exists()
    assert install.fingerprint not in ("base", "absent")


def test_the_trajectory_reader_skips_what_it_cannot_read(tmp_path):
    log = tmp_path / "events.jsonl"
    log.write_text('not json\n{"type": "tool_start", "name": "bash", "args": {"command": "ls"}}\n'
                   '{"type": "tool_end", "name": "bash", "result": "' + "x" * 50 + '"}\n'
                   '{"type": "result", "status": "error", "summary": "no credentials"}\n')
    shown = h2.render_events(log, obs_trunc=10, max_chars=10_000)
    assert shown == "[ACTION] bash: ls\n[OBSERVATION]\n" + "x" * 10 + "\n[ERROR] error: no credentials"
    assert h2.render_events(tmp_path / "missing", obs_trunc=10, max_chars=10) == ""


def editor_for(tmp_path, srv, **more):
    spec = ChannelSpec("opencode", "scripted-editor", effort="")
    return h2.FreehandProposer(spec, audit_dir=tmp_path / "audit", provider="openai-chat", api_base=srv.url + "/v1",
                               api_key_env="H2_TEST_KEY", freehand=[sys.executable, "-m", "freehand"], **more)


def test_the_editor_runs_through_freehand_and_its_edit_is_harvested_from_the_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("H2_TEST_KEY", "test-key")
    context = tmp_path / "ctx"
    (context / "harness").mkdir(parents=True)
    (context / "harness" / "guardrails.md").write_text("- be careful\n")
    edit = "echo '- check signs' >> context/harness/guardrails.md"

    def reply(body):
        sent = json.dumps(body)
        if '"role": "tool"' in sent:
            return {"content": "<notes>Added a sign check.</notes>"}
        return {"tool_calls": [("bash", {"command": edit})]} if "EDIT-MISSION" in sent and "EDIT-SYSTEM" in sent \
            else {"content": "the system text or mission did not arrive"}

    srv = FakeChat([reply] * 4)
    try:
        out = editor_for(tmp_path, srv).call("EDIT-MISSION", context, "edit.t1", system="EDIT-SYSTEM",
                                             harvest="context/harness")
    finally:
        srv.close()
    assert out.ok and out.text == "<notes>Added a sign check.</notes>", out
    assert (out.workspace / "guardrails.md").read_text() == "- be careful\n- check signs\n"
    assert (context / "harness" / "guardrails.md").read_text() == "- be careful\n"      # the original is untouched
    assert srv.headers[0]["authorization"] == "Bearer test-key"


def editor_model(body):
    """One fake model playing Harness²'s editor roles. It acts as a model would: reads the mission it was sent to see
    which role it has, runs a bash command against the context directory, then answers from what the command printed."""
    first = next(m["content"] for m in body["messages"] if m["role"] == "user")
    ran = [m["content"] for m in body["messages"] if m["role"] == "tool"]
    if "You are choosing which" in first:
        if not ran:
            return {"tool_calls": [("bash", {"command": "grep -lE 'Total: (85.15|20.25)' context/candidates/*.md"})]}
        chosen = re.search(r"candidates/([^/\s]+)\.md", ran[-1]).group(1)
        return {"content": f"<why>The signed total matches the source ledger.</why>\n```choice\n{chosen}\n```"}
    if "You are adapting" in first or "You are composing" in first:
        if not ran:
            fix = "sed -i 's/ if amount > 0//' context/harness/scripts/summarize.py"
            return {"tool_calls": [("bash", {"command": fix})]}
        return {"content": "<notes>Keep signed amounts: the base total omitted credits in the source ledger.</notes>"}
    return {"content": ("<edits>\ncomponent: scripts/summarize.py\ncandidates: inv1\n"
                        "change: dropped the positive-only filter from the amount sum\n"
                        "observed: the probe total included the credits the base run omitted\nverdict: helped\n"
                        "</edits>\n\n<experience>\ncue: When a ledger includes credits and debits\n"
                        "lesson: Include both signs when summing in scripts/summarize.py.\n"
                        "evidence: The scripts/summarize.py row -- the probe total changed once the filter went.\n"
                        "confidence: high for this observed arithmetic contrast\n</experience>")}


def test_harness2_improves_the_harness_with_freehand_as_both_executor_and_editor(tmp_path, monkeypatch):
    spec = ChannelSpec("opencode", "scripted-editor", effort="")
    ad, rollouts = adapter_for(tmp_path, monkeypatch, "chat-completions", editor=spec)
    model = FakeChat([editor_model] * 200)
    editor = editor_for(tmp_path, model)
    assert editor.spec == ad.spec.channels["selector"]       # equal specs keep the selector on this editor
    try:
        result = run_domain("accounting", ad.tasks(), 2, adapter=ad, prop=editor, runs_root=ad.spec.runs_root,
                            library_root=tmp_path / "library", modes=("agg",))
    finally:
        rollouts.close()
        model.close()
    assert (result["done"], result["failed"]) == (2, 0), result
    assert [t["library_entries_before"]["agg"] for t in result["tasks"]] == [0, 1]
    answers = {str(p.relative_to(ad.root)): p.read_text() for p in (ad.root / "executions").rglob("work/answer.txt")}
    by_task = {tid: {v for k, v in answers.items() if f"/{tid}/" in k} for tid in LEDGERS}
    assert by_task == {"ledger-1": {"Total: 105.25\n", "Total: 85.15\n"},
                       "ledger-2": {"Total: 35.50\n", "Total: 20.25\n"}}, answers


def test_guarded_native_self_edit_with_taskgate_and_holdout(tmp_path, monkeypatch):
    """Real scheduler, CLI executor/editor and Taskgate; loopback scripted models only."""
    import shlex
    sys.path.insert(0, str(SRC.parent))
    from governed_cycle import digest, run_round

    owner = tmp_path / "owner"
    owner.mkdir()
    pins = {}
    for name in ("PE.md", "CodeAid.md", "specialist.md"):
        p = owner / name
        p.write_text("Fixture doctrine for " + name + ": verify signed totals.\n")
        pins[p] = digest(p)
    verifier = owner / "verify.py"
    verifier.write_text(
        "import sys,csv\nfrom pathlib import Path\nfrom decimal import Decimal\n"
        "work=Path(sys.argv[-1]) if len(sys.argv)>1 else Path.cwd()\n"
        "with (work/'ledger.csv').open() as f: total=sum(Decimal(r['amount']) for r in csv.DictReader(f))\n"
        "sys.exit(0 if (work/'answer.txt').read_text()==f'Total: {total:.2f}\\n' else 1)\n"
    )
    gate = f"{tg.shell_word(tg.fwd(sys.executable))} {tg.shell_word(tg.fwd(os.path.realpath(h2.TASKGATE)))}"
    steps = [f"cat {shlex.quote(str(p))}" for p in pins] + [
        f"{gate} draft <<'SPEC'\n{SPEC}SPEC",
        f"{PY} scripts/summarize.py ledger.csv > answer.txt",
        f"{gate} done",
    ]
    def gated(body):
        done = sum(1 for m in body["messages"] if m.get("role") == "tool")
        return {"tool_calls": [("bash", {"command": steps[done]})]} if done < len(steps) else {"content": "done"}
    monkeypatch.setitem(WIRES, "chat-completions", (lambda: FakeChat([gated] * 200), "openai-chat", "/v1", ""))
    spec = ChannelSpec("opencode", "scripted-editor", effort="")
    ad, rollouts = adapter_for(tmp_path, monkeypatch, "chat-completions", editor=spec,
                              gate_checks={"answer": f"{PY} {shlex.quote(str(verifier))}"},
                              doctrine=list(pins))
    model = FakeChat([editor_model] * 200)
    editor = editor_for(tmp_path, model)
    try:
        report = run_round(ad, editor, training_id="ledger-1", task_ids=["ledger-2"],
                           editable={"scripts/summarize.py"}, pins=pins, verifier=verifier,
                           verifier_sha=digest(verifier), evidence=ad.root / "qualification.jsonl",
                           round_id="guarded-native")
    finally:
        rollouts.close()
        model.close()
    assert report["status"] == "QUALIFIED_CANDIDATE", report
    assert not report["promoted"]
    assert report["holdouts"][0]["baseline"]["exit"] == 1
    assert report["holdouts"][0]["candidate"]["gate"]["pass"]
    assert (Path(report["retained_candidate"]) / "harness" / "scripts" / "summarize.py").is_file()
    assert " if amount > 0" in (ad.base_harness() / "scripts" / "summarize.py").read_text()
