"""Offline tests of the owner-side holdout comparator using real subprocess verifiers.
No model, Harness² scheduler, Freehand CLI or OS isolation is exercised here.
"""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "contrib" / "harness2"))
from governed_cycle import candidate_changes, check_doctrine, digest, fingerprint, qualify_holdouts, verify_run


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

    def test_verifier_changed_is_not_trusted(self):
        rd = self.adapter.execute("hold1", self.candidate, "tampered")
        self.verifier.write_text("raise SystemExit(0)")
        with self.assertRaisesRegex(ValueError, "untrusted verifier"):
            verify_run(rd, "hold1", self.verifier, self.vhash)


if __name__ == "__main__":
    unittest.main()
