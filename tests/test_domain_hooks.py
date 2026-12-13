"""Offline regressions for the Brainworks domain hooks (stdlib unittest)."""
import importlib.util
import tempfile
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

if __name__ == "__main__":
    unittest.main()
