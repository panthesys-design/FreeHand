"""Offline regressions for the Brainworks domain hooks (stdlib unittest)."""
import importlib.util
import tempfile
import subprocess
import sys
import os
import json
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "contrib" / "taskgate"
def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

gate = load("taskgate")
profiles = load("domain_profile")

class DomainHookTests(unittest.TestCase):
    def test_large_same_size_change(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "asset.png"
            p.write_bytes(b"a" * 2100000)
            before = gate.tree_snapshot(d)
            p.write_bytes(b"b" * 2100000)
            self.assertEqual(gate.changed_files(before, gate.tree_snapshot(d)), ["asset.png"])

    def test_required_check_cannot_be_omitted(self):
        text = """Goal: Produce a report with one verified record
In scope: report.json
Out of scope: tests
Assumptions: none
AC-001: Produce a report
Given: a source record
When: the report runs
Then: report.json exists
Must not: alter tests
Verify: unit"""
        _, errors = gate.check_spec(text, {"checks": {"unit": "x", "regression": "y"}})
        self.assertTrue(any("missing acceptance criteria" in e and "regression" in e for e in errors))

    def test_evaluate_runs_all_owner_checks(self):
        with tempfile.TemporaryDirectory() as d:
            state = {"status": "passed", "baseline": {}, "sha256": "spec",
                     "spec": {"in_scope": ["report.json"], "acs": [{"verify": "unit"}]}}
            policy = {"checks": {"unit": "unit-cmd", "regression": "regression-cmd"}, "policy_sha256": "policy"}
            with patch.object(gate, "need_spec_state", return_value=(Path(d), state)), patch.object(
                gate, "run_check", side_effect=lambda cmd, *_: {"exit": int(cmd == "regression-cmd")}
            ) as check:
                result = gate.evaluate("session", d, policy)
            self.assertEqual(check.call_count, 2)
            self.assertEqual(result["verdict"], "FAIL")
            self.assertEqual(set(result["checks"]), {"unit", "regression"})

    def test_git_branch_is_not_read_only(self):
        self.assertFalse(gate.simple_read_only("git branch new-branch"))
        self.assertTrue(gate.simple_read_only("git status"))

    def test_profiles_require_all_checks_and_distinct_doctrine(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            for p in ("pe.md", "code.md", "skill.md"):
                (base / p).write_text(p)
            for domain, names in profiles.REQUIRED.items():
                with self.subTest(domain=domain):
                    manifest = {"domain": domain, "checks": {n: "owner-command" for n in names},
                                "doctrine": {"pe": "pe.md", "code_aid": "code.md", "domain_skill": "skill.md"},
                                "protect": ["tests"]}
                    args = profiles.init_args(manifest, base)
                    self.assertEqual(args.count("--check"), len(names))
                    self.assertEqual(args.count("--doctrine"), 3)
                    manifest["checks"].pop("skill_usage")
                    with self.assertRaises(ValueError):
                        profiles.init_args(manifest, base)

    def test_cli_gate_lifecycle(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            project = root / "project"
            project.mkdir()
            checker = root / "owner_check.py"
            checker.write_text("from pathlib import Path\nimport sys\nassert Path('report.json').read_text() == sys.argv[1]\n")
            env = dict(os.environ, FREEHAND_HOME=str(root / "fh"), TASKGATE_HOME=str(root / "gate"),
                       TASKGATE_STATE=str(root / "state"), FREEHAND_SESSION="domain-test")
            def run(*args, data=None):
                return subprocess.run([sys.executable, str(ROOT / "taskgate.py"), *args], cwd=project,
                                      env=env, input=data, text=True, capture_output=True)
            command = f'"{sys.executable}" "{checker}" verified'
            init = run("init", "--check", f"unit={command}", "--check", f"regression={command}")
            self.assertEqual(init.returncode, 0, init.stderr)
            event = json.dumps({"event": "pre_bash", "command": "echo bad > report.json",
                                "cwd": str(project), "session": "domain-test"})
            self.assertEqual(run("hook", data=event).returncode, 2)
            spec = """Goal: Produce a report with one verified record
In scope: report.json
Out of scope: owner checks
Assumptions: none
AC-001: Produce the report
Given: one source record
When: the report runs
Then: report.json contains "verified"
Must not: alter owner checks
Verify: unit
AC-002: Check the report again
Given: one source record
When: the regression runs
Then: report.json contains "verified"
Must not: alter owner checks
Verify: regression"""
            draft = run("draft", data=spec)
            self.assertEqual(draft.returncode, 0, draft.stdout + draft.stderr)
            self.assertEqual(run("hook", data=event).returncode, 0)
            (project / "report.json").write_text("incorrect")
            fail = run("done")
            self.assertIn("VERDICT: FAIL", fail.stdout)
            self.assertNotEqual(fail.returncode, 0)
            (project / "report.json").write_text("verified")
            passed = run("done")
            self.assertIn("VERDICT: PASS", passed.stdout)
            self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
            (project / "outside.txt").write_text("outside")
            self.assertIn("changed outside scope", run("done").stdout)

if __name__ == "__main__":
    unittest.main()
