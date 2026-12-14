"""Offline tests of the owner-side holdout comparator using real subprocess verifiers.
No model, Harness² scheduler, Freehand CLI or OS isolation is exercised here.
"""
import hashlib
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "contrib" / "harness2"))
from governed_cycle import (ScopedProposer, candidate_changes, check_doctrine, digest,
                            fingerprint, qualify_holdouts, validate_edit, verify_gate, verify_run)


class ReplayAdapter:
    """Deterministic replay of a known procedural failure on held-out inputs."""
    def __init__(self, root, candidate, *, regress=False):
        self.root, self.candidate, self.regress = root, candidate, regress
        self.calls = []

    def execute(self, task, tree, run_id):
        self.calls.append((task, tree.name, run_id))
        rd = self.root / run_id
        work = rd / "work"
        work.mkdir(parents=True)
        procedure = (tree / "skills" / "method" / "SKILL.md").read_text()
        # The seed failure is omission of an independently checked value.
        result = {"value": {"hold1": 17, "hold2": 29}[task]}
        if "READ BACK" not in procedure or (self.regress and task == "hold2"):
            result.pop("value")
        (work / "answer.json").write_text(json.dumps(result))
        (rd / "exit").write_text("0")
        (rd / "events.jsonl").write_text(json.dumps({"type": "result", "status": "done"}) + "\n")
        return rd


class GuardedCycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = self.root / "base"
        self.candidate = self.root / "candidate"
        for r, text in [(self.base, "WRITE"), (self.candidate, "WRITE; READ BACK")]:
            (r / "skills" / "method").mkdir(parents=True)
            (r / "skills" / "method" / "SKILL.md").write_text(text)
            (r / "guardrails.md").write_text("fixed")
        self.pins = {}
        for n in ("pe", "code_aid"):
            p = self.root / n
            p.write_text(n)
            self.pins[p] = digest(p)
        self.verifier = self.root / "verify.py"
        self.verifier.write_text(
            "import sys,json,pathlib\n"
            "task,work=sys.argv[1:]\n"
            "expected={'hold1':17,'hold2':29}[task]\n"
            "actual=json.loads((pathlib.Path(work)/'answer.json').read_text())\n"
            "sys.exit(0 if actual.get('value')==expected else 1)\n")
        self.vhash = digest(self.verifier)
        self.adapter = ReplayAdapter(self.root / "runs", self.candidate)
        self.evidence = self.root / "evidence.jsonl"
        self.editable = {"skills/method/SKILL.md"}

    def qualify(self, **kwargs):
        args = dict(task_ids=["hold1", "hold2"], training_id="training",
                    editable=self.editable, pins=self.pins, verifier=self.verifier,
                    verifier_sha=self.vhash, evidence=self.evidence, round_id="round1")
        args.update(kwargs)
        return qualify_holdouts(self.adapter, self.base, self.candidate, **args)

    def test_candidate_is_better_and_not_deployed(self):
        before = fingerprint(self.base)
        result = self.qualify()
        self.assertEqual(result["status"], "QUALIFIED_CANDIDATE")
        self.assertFalse(result["promoted"])
        self.assertEqual(len(self.adapter.calls), 4)
        self.assertEqual(fingerprint(self.base), before)
        self.assertEqual(json.loads(self.evidence.read_text().splitlines()[-1]), result)

    def test_regression_rejects_candidate_even_with_one_improvement(self):
        self.adapter.regress = True
        result = self.qualify()
        self.assertEqual(result["status"], "REJECTED")
        self.assertFalse(result["holdouts"][1]["candidate"]["pass"])

    def test_immutable_rules_even_if_editable(self):
        (self.candidate / "guardrails.md").write_text("weakened")
        with self.assertRaisesRegex(ValueError, "protected"):
            self.qualify(editable=self.editable | {"guardrails.md"})
        self.assertEqual(self.adapter.calls, [])

    def test_unapproved_edit(self):
        (self.candidate / "new.py").write_text("print('new')")
        with self.assertRaisesRegex(ValueError, "unauthorized"):
            self.qualify()

    def test_changed_doctrine(self):
        next(iter(self.pins)).write_text("stale")
        with self.assertRaisesRegex(ValueError, "doctrine hash mismatch"):
            self.qualify()

    def test_training_reuse_rejected(self):
        with self.assertRaisesRegex(ValueError, "separate"):
            self.qualify(task_ids=["training"])

    def test_duplicate_round_denied(self):
        self.qualify()
        with self.assertRaises(FileExistsError):
            self.qualify()
        self.assertEqual(len(self.adapter.calls), 4)

    def test_written_artifact_is_not_terminal_acceptance(self):
        rd = self.adapter.execute("hold1", self.candidate, "interrupted")
        (rd / "exit").write_text("124")
        self.assertFalse(verify_run(rd, "hold1", self.verifier, self.vhash)["pass"])

    def test_forged_worker_receipt_does_not_pass(self):
        rd = self.adapter.execute("hold1", self.base, "forged")
        (rd / "work" / "receipt.json").write_text('{"pass":true}')
        self.assertFalse(verify_run(rd, "hold1", self.verifier, self.vhash)["pass"])

    def test_editor_budget_caps_retry_and_dispatch(self):
        class Proposer:
            def __init__(self): self.calls = []
            def call(self, *args, **kwargs): self.calls.append(kwargs); return "result"
        p = Proposer()
        scoped = ScopedProposer(p, budget=2)
        self.assertEqual(scoped.call("one", max_attempts=5), "result")
        scoped.call("two")
        with self.assertRaisesRegex(RuntimeError, "budget"):
            scoped.call("three")
        self.assertEqual([c["max_attempts"] for c in p.calls], [1, 1])

    def test_in_memory_edit_scope_before_rollout(self):
        base = {"guardrails.md": "owner", "skills/method/SKILL.md": "before"}
        self.assertEqual(validate_edit(base, {**base, "skills/method/SKILL.md": "after"},
                                       self.editable), ["skills/method/SKILL.md"])
        with self.assertRaisesRegex(ValueError, "unauthorized"):
            validate_edit(base, {**base, "scripts/hidden.py": "bad"}, self.editable)

    def test_infrastructure_failure_is_not_learning(self):
        original = self.adapter.execute
        def execute(task, tree, run_id):
            rd = original(task, tree, run_id)
            if tree == self.base:
                (rd / "exit").write_text("124")
            return rd
        self.adapter.execute = execute
        self.assertEqual(self.qualify()["status"], "REJECTED")

    def test_existing_taskgate_recomputed_with_doctrine_reads(self):
        rd = self.root / "real-gate"
        work = rd / "work"
        work.mkdir(parents=True)
        gate = Path(__file__).resolve().parents[1] / "contrib" / "taskgate" / "taskgate.py"
        env = dict(os.environ, FREEHAND_HOME=str(rd / "home"), TASKGATE_HOME=str(rd / "gate"),
                   TASKGATE_STATE=str(rd / "gate-state"), FREEHAND_SESSION="test-h2")
        checker = self.root / "gate_checker.py"
        checker.write_text("from pathlib import Path\nassert Path('answer.txt').read_text() == 'verified'\n")
        checks = {"unit": f'"{sys.executable}" "{checker}"'}
        def run(*args, data=None):
            p = subprocess.run([sys.executable, str(gate), *args], cwd=work, env=env,
                               input=data, text=True, capture_output=True)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        args = ["init", "--check", "unit=" + checks["unit"]]
        for pin in self.pins:
            args += ["--doctrine", str(pin)]
        run(*args)
        spec = """Goal: Produce a verified answer from the source
In scope: answer.txt
Out of scope: owner checks
Assumptions: none
AC-001: Write verified answer
Given: source
When: task runs
Then: answer.txt contains verified
Must not: alter owner checks
Verify: unit"""
        run("draft", data=spec)
        (work / "answer.txt").write_text("verified")
        self.assertFalse(verify_gate(rd, self.pins, checks)["pass"])
        for pin in self.pins:
            run("hook", data=json.dumps({"event":"pre_bash","session":"test-h2",
                                         "cwd":str(work),"command":'cat "' + str(pin).replace("\\\\","/") + '"'}))
        self.assertTrue(verify_gate(rd, self.pins, checks)["pass"])
        (work / "answer.txt").write_text("incorrect")
        self.assertFalse(verify_gate(rd, self.pins, checks)["pass"])

    def test_verifier_changed_is_not_trusted(self):
        rd = self.adapter.execute("hold1", self.candidate, "tampered")
        self.verifier.write_text("raise SystemExit(0)")
        with self.assertRaisesRegex(ValueError, "untrusted verifier"):
            verify_run(rd, "hold1", self.verifier, self.vhash)


if __name__ == "__main__":
    unittest.main()
