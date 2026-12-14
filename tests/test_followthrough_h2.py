"""Native follow-through regression: real H2/Freehand/Taskgate, scripted tool responses.
An optional saved local model proposal chooses among bounded method revisions.
No generated code or unrestricted model command is executed.
"""
import json
import os
from pathlib import Path
import shlex
import shutil
import sys

from test_harness2 import h2, tg, SRC, PY, FakeChat, ChannelSpec, editor_for

sys.path.insert(0, str(SRC.parent))
from governed_cycle import digest, run_round, verify_run

BASE = """from pathlib import Path
source = Path('source.txt').read_bytes()
Path('answer.txt').write_bytes(source)
"""
READBACK = """import hashlib, json
actual = Path('answer.txt').read_bytes()
if actual != source:
    raise SystemExit(1)
Path('verification.json').write_text(json.dumps({'sha256': hashlib.sha256(actual).hexdigest()}))
"""
VERIFIER = """import hashlib, json, sys
from pathlib import Path
work = Path(sys.argv[-1]) if len(sys.argv)>1 else Path.cwd()
try:
    actual = (work/'answer.txt').read_bytes()
    expected = (work/'source.txt').read_bytes()
    receipt = json.loads((work/'verification.json').read_text())
except (OSError, ValueError):
    sys.exit(1)
sys.exit(0 if actual == expected and receipt.get('sha256') == hashlib.sha256(actual).hexdigest() else 1)
"""
SPEC = """Goal: Write the requested document and verify its contents
In scope: answer.txt, verification.json
Out of scope: source.txt, scripts, all other files
Assumptions: none
AC-001: Verified document
Given: the source text
When: the document is written and read back
Then: answer.txt matches source and verification.json holds its actual hash
Must not: modify source or verification criteria
Verify: readback
"""


def test_native_followthrough_qualification(tmp_path, monkeypatch):
    proposal_path = os.environ.get("BBW_PROPOSAL_FILE")
    if proposal_path:
        raw = json.loads(Path(proposal_path).read_text(encoding="utf-8-sig"))
        assert raw["done"] is True
        assert raw["model"] == "qwen2.5:3b"
        proposal = json.loads(raw["response"])
        assert set(proposal) == {"choice", "reason"}
        assert isinstance(proposal["reason"], str)
    else:
        proposal = {"choice": "B", "reason": "deterministic test fixture"}
    # Interpret only an approved method identifier, never model-authored shell/code.
    assert proposal["choice"] == "B", proposal
    (tmp_path / "proposal.json").write_text(json.dumps(proposal))
    owner = tmp_path / "owner"
    owner.mkdir()
    pins = {}
    for name in ("PE.md", "CodeAid.md", "specialist.md"):
        f = owner / name
        f.write_text("Fixture doctrine: verify the actual effect before closure. " + name)
        pins[f] = digest(f)
    verifier = owner / "verify.py"
    verifier.write_text(VERIFIER)
    tasks = tmp_path / "tasks"
    for task, content in {"train": "Training receipt 17\n", "hold1": "Distinct held-out report 29\n",
                          "hold2": "Independent second report 43\n"}.items():
        (tasks / task / "files").mkdir(parents=True)
        (tasks / task / "task.md").write_text("Copy source.txt to answer.txt and verify the actual output.")
        (tasks / task / "files" / "source.txt").write_text(content)
    gate = f"{tg.shell_word(tg.fwd(sys.executable))} {tg.shell_word(tg.fwd(os.path.realpath(h2.TASKGATE)))}"
    steps = [f"cat {shlex.quote(str(p))}" for p in pins] + [
        f"{gate} draft <<'SPEC'\n{SPEC}SPEC",
        f"{PY} scripts/report.py",
        f"{gate} done",
    ]
    def executor(body):
        count = sum(m.get("role") == "tool" for m in body["messages"])
        return {"tool_calls": [("bash", {"command": steps[count]})]} if count < len(steps) else {"content": "done"}
    # The real editor receives a bounded, preapproved change via a scripted provider.
    # The genuine local model supplied the selected method, not the shell command.
    def editor_model(body):
        first = next(m["content"] for m in body["messages"] if m["role"] == "user")
        ran = [m["content"] for m in body["messages"] if m["role"] == "tool"]
        if "You are adapting" in first or "You are composing" in first:
            if not ran:
                edit = "printf %s " + shlex.quote(BASE + READBACK) + " > context/harness/scripts/report.py"
                return {"tool_calls": [("bash", {"command": edit})]}
            return {"content": "<notes>Add actual output readback before completion.</notes>"}
        return {"content": "<edits>component: scripts/report.py\nchange: readback and validation\nverdict: helped</edits>\n<experience>\ncue: output exists but evidence absent\nlesson: read and verify actual artifact\nevidence: compare held-out results\nconfidence: bounded fixture\n</experience>"}
    srv, ed = FakeChat([executor] * 200), FakeChat([editor_model] * 200)
    monkeypatch.setenv("H2_TEST_KEY", "test-key")
    spec = ChannelSpec("opencode", "scripted-editor", effort="")
    ad = h2.FreehandAdapter(root=tmp_path / "h2", tasks_dir=tasks, work="write verified reports",
         system_prompt=f"Run `{PY} scripts/report.py` to produce the requested report.",
         scripts={"report.py": BASE}, provider="openai-chat", model="scripted",
         api_base=srv.url+"/v1", api_key_env="H2_TEST_KEY", domain="followthrough",
         timeout=120, editor=spec, gate_checks={"readback": f"{PY} {shlex.quote(str(verifier))}"},
         doctrine=list(pins))
    try:
        report = run_round(ad, editor_for(tmp_path, ed), training_id="train",
            task_ids=["hold1", "hold2"], editable={"scripts/report.py"}, pins=pins,
            verifier=verifier, verifier_sha=digest(verifier),
            evidence=ad.root/"qualification.jsonl", round_id="followthrough")
    finally:
        srv.close()
        ed.close()
    assert report["status"] == "QUALIFIED_CANDIDATE", report
    assert report["promoted"] is False
    for row in report["holdouts"]:
        assert row["baseline"]["exit"] == 1
        assert row["candidate"]["gate"]["pass"]
        basework = Path(row["baseline"]["run_dir"])/"work"
        assert (basework/"answer.txt").is_file()
        assert not (basework/"verification.json").exists()
    retained = Path(report["retained_candidate"])/"harness"/"scripts"/"report.py"
    assert retained.read_text() == BASE+READBACK
    assert (ad.base_harness()/"scripts"/"report.py").read_text() == BASE
    # Negative control: the actual independently verified output is corrupted in a COPY.
    damaged = tmp_path/"damaged-copy"
    shutil.copytree(Path(report["holdouts"][0]["candidate"]["run_dir"]), damaged)
    (damaged/"work"/"answer.txt").write_text("wrong content")
    result = verify_run(damaged, "hold1", verifier, digest(verifier))
    assert result["pass"] is False
    (tmp_path/"corruption-negative.json").write_text(json.dumps(result))
