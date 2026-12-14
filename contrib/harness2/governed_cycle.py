"""Owner-side qualification of a Harness² self-edit. Not an OS sandbox or a production installer.

The existing Harness² editor generates a candidate. This module keeps its learning
library in a disposable round and only qualifies the resulting tree after a
separate, owner-defined holdout exercise. No canonical or live config is edited.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
from typing import Mapping


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint(root: Path) -> str:
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        raise ValueError("missing or linked tree")
    entries = {}
    for p in sorted(root.rglob("*")):
        if p.is_symlink():
            raise ValueError("symlink in tree")
        if p.is_file():
            entries[p.relative_to(root).as_posix()] = digest(p)
        elif not p.is_dir():
            raise ValueError("unsupported tree entry")
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()


def check_doctrine(pins: Mapping[Path, str]) -> None:
    if len(pins) < 2:
        raise ValueError("pin PE and Code Aid, plus applicable specialist")
    for p, expected in pins.items():
        p = Path(p)
        if not re.fullmatch(r"[a-fA-F0-9]{64}", expected) or digest(p) != expected.lower():
            raise ValueError(f"doctrine hash mismatch: {p}")


def validate_edit(base: Mapping[str, str], proposed: Mapping[str, str], editable: set[str]) -> list[str]:
    changed = sorted(k for k in base.keys() | proposed.keys() if base.get(k) != proposed.get(k))
    if not set(changed) <= editable:
        raise ValueError("unauthorized edit: " + ", ".join(changed))
    if any(k.startswith(("plugin/", "sub_agents/")) or k in {"guardrails.md", "systemprompt.md"} for k in changed):
        raise ValueError("protected harness authority changed")
    return changed


def candidate_changes(baseline: Path, candidate: Path, editable: set[str]) -> list[str]:
    """Exact owner-selected paths only; no new scripts, hooks or protected edits by default."""
    fingerprint(baseline)
    fingerprint(candidate)
    def files(root):
        return {p.relative_to(root).as_posix(): digest(p) for p in root.rglob("*") if p.is_file()}
    a, b = files(baseline), files(candidate)
    changed = validate_edit(a, b, editable)
    if not changed:
        raise ValueError("empty candidate")
    return changed


def verify_run(run_dir: Path, task_id: str, verifier: Path, verifier_sha: str, timeout: int = 60) -> dict:
    """Run the pinned owner verifier, never a model-supplied command or PASS receipt.

    The verifier receives task id and the actual work directory. It returns exit 0
    only if the requested effect is observed. It must live outside the rollout.
    """
    run_dir, verifier = Path(run_dir).resolve(), Path(verifier).resolve()
    if verifier.is_relative_to(run_dir) or digest(verifier) != verifier_sha.lower():
        raise ValueError("untrusted verifier")
    work = run_dir / "work"
    before = fingerprint(work)
    events = [json.loads(x) for x in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    terminal = [x for x in events if x.get("type") == "result"]
    if (run_dir / "exit").read_text().strip() != "0" or not terminal or terminal[-1].get("status") != "done":
        return {"pass": False, "reason": "runtime_not_done", "work_sha256": before}
    # No credentials passed into the verifier. The owner supplies a trusted script;
    # this does not isolate the worker from the OS and is not a sandbox.
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG") if k in os.environ}
    try:
        proc = subprocess.run([sys.executable, "-I", str(verifier), task_id, str(work)],
                              cwd=verifier.parent, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"pass": False, "reason": "verifier_timeout", "work_sha256": before}
    if before != fingerprint(work) or digest(verifier) != verifier_sha.lower():
        raise ValueError("artifact or verifier changed during verification")
    return {"pass": proc.returncode == 0, "exit": proc.returncode, "work_sha256": before,
            "verifier_sha256": verifier_sha.lower(), "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-4000:]}


def qualify_holdouts(adapter, baseline: Path, candidate: Path, *, task_ids: list[str],
                     training_id: str, editable: set[str], pins: Mapping[Path, str],
                     verifier: Path, verifier_sha: str, evidence: Path, round_id: str) -> dict:
    """Run both trees against the same unseen tasks. Preserve each run and decision.

    Requires isolated adapter roots and owner control of the verifier. At most two
    holdouts (four sequential rollouts) in this pilot. No automatic deployment.
    """
    if not re.fullmatch(r"[A-Za-z0-9_-]+", round_id):
        raise ValueError("unsafe round id")
    if not 1 <= len(task_ids) <= 2 or len(set(task_ids)) != len(task_ids) or training_id in task_ids:
        raise ValueError("one or two distinct holdouts, separate from training")
    if any(not re.fullmatch(r"[A-Za-z0-9_-]+", t) for t in task_ids):
        raise ValueError("unsafe task id")
    check_doctrine(pins)
    changed = candidate_changes(baseline, candidate, editable)
    hashes = {"baseline": fingerprint(baseline), "candidate": fingerprint(candidate)}
    evidence = Path(evidence)
    evidence.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents duplicate or resumed runs from silently reusing evidence.
    with evidence.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps({"status": "STARTED", "round": round_id, "trees": hashes}) + "\n")
    rows = []
    for i, task in enumerate(task_ids):
        row = {"task": task}
        for label, root in (("baseline", baseline), ("candidate", candidate)):
            check_doctrine(pins)
            if fingerprint(root) != hashes[label]:
                raise ValueError("tree changed since admission")
            rd = adapter.execute(task, root, f"{round_id}-{i}-{label}")
            row[label] = (adapter.verify(rd, task) if isinstance(adapter, ScopedAdapter)
                          else verify_run(rd, task, verifier, verifier_sha))
            row[label]["run_dir"] = str(rd)
            if fingerprint(root) != hashes[label]:
                raise ValueError("tree modified by rollout")
        rows.append(row)
        with evidence.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, sort_keys=True) + "\n")
    check_doctrine(pins)
    # Only a measured failure (exit 1), not a crash/timeout/infrastructure failure,
    # counts as a baseline defect. A verifier must reserve 2+ for infrastructure errors.
    comparable = all(row["baseline"].get("exit") in (0, 1) for row in rows)
    improved = comparable and any(row["baseline"].get("exit") == 1 and row["candidate"]["pass"] for row in rows)
    all_pass = all(row["candidate"]["pass"] for row in rows)
    report = {"status": "QUALIFIED_CANDIDATE" if improved and all_pass else "REJECTED",
              "round": round_id, "trees": hashes, "changes": changed, "holdouts": rows,
              "promoted": False}
    with evidence.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(report, sort_keys=True) + "\n")
    return report


class ScopedAdapter:
    """Wrap the existing FreehandAdapter for one round; H² still owns proposals.

    Do not allow a candidate edit to run merely because it was selected by an editor.
    This is scope checking, not protection against arbitrary same-user OS writes.
    """
    def __init__(self, adapter, base, editable, pins, verifier, verifier_sha, read_tree, budget=6):
        self.adapter, self.base, self.editable = adapter, dict(base), set(editable)
        self.pins, self.verifier, self.verifier_sha = pins, verifier, verifier_sha
        self.read_tree = read_tree
        self.budget = budget
        self.runs = {}
        self.lock = threading.Lock()

    def __getattr__(self, name):
        # Do not expose a batch execution route that bypasses the guard.
        if name == "execute_many":
            raise AttributeError(name)
        return getattr(self.adapter, name)

    def validate_tree(self, proposed):
        self.adapter.validate_tree(proposed)
        validate_edit(self.base, proposed, self.editable)

    def execute(self, task_id, harness_dir, run_id, **kwargs):
        check_doctrine(self.pins)
        self.validate_tree(self.read_tree(harness_dir or self.adapter.base_harness()))
        with self.lock:
            if run_id in self.runs or len(self.runs) >= self.budget:
                raise ValueError("duplicate or over-budget rollout")
            rd = Path(self.adapter.root) / "executions" / run_id
            if rd.exists():
                raise ValueError("existing rollout is not safe to overwrite")
            self.runs[run_id] = task_id
            return self.adapter.execute(task_id, harness_dir, run_id, **kwargs)

    def delivered(self, run_dir):
        # The upstream selector sees actual verified delivery, not merely file existence.
        run_dir = Path(run_dir)
        try:
            key = run_dir.relative_to(Path(self.adapter.root) / "executions").as_posix()
            return self.verify(run_dir, self.runs[key])["pass"]
        except (OSError, KeyError, ValueError):
            return False

    def verify(self, run_dir, task):
        result = verify_run(run_dir, task, self.verifier, self.verifier_sha)
        # A failed effect is already rejected. A successful effect must also have
        # a recomputed passing Taskgate verdict and recorded doctrine reads.
        if result["pass"]:
            result["gate"] = verify_gate(run_dir, self.pins, self.adapter.gate_checks)
            result["pass"] = result["gate"]["pass"]
        return result


def verify_gate(run_dir: Path, pins: Mapping[Path, str], checks: Mapping[str, str]) -> dict:
    """Re-evaluate the existing Taskgate, rather than accepting a worker's receipt."""
    rd = Path(run_dir).resolve()
    script = Path(__file__).resolve().parents[1] / "taskgate" / "taskgate.py"
    try:
        check_doctrine(pins)
        policy = json.loads((rd / "gate" / "policy.json").read_text(encoding="utf-8"))
        expected = {str(Path(p).resolve()): h.lower() for p, h in pins.items()}
        recorded = {str(Path(d["path"]).resolve()): d["sha256"] for d in policy["doctrine"]}
        if recorded != expected or policy["checks"] != dict(checks):
            raise ValueError("gate policy differs from owner pins")
        specs = list((rd / "gate-state").glob("*/spec.json"))
        if len(specs) != 1:
            raise ValueError("exactly one task specification required")
        spec = json.loads(specs[0].read_text(encoding="utf-8"))
        reads = json.loads((specs[0].parent / "reads.json").read_text(encoding="utf-8"))
        if not all(reads.get(h) is True for h in expected.values()):
            raise ValueError("missing doctrine read evidence")
        if spec["status"] != "passed" or Path(spec["cwd"]).resolve() != rd / "work":
            raise ValueError("wrong or unpassed spec")
        if spec["policy_sha256"] != policy["policy_sha256"]:
            raise ValueError("spec policy mismatch")
        env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG") if k in os.environ}
        env.update(FREEHAND_HOME=str(rd / "home"), TASKGATE_HOME=str(rd / "gate"),
                   TASKGATE_STATE=str(rd / "gate-state"), FREEHAND_SESSION=spec["session"])
        before = fingerprint(rd / "work")
        for command in ("doctor", "done"):
            p = subprocess.run([sys.executable, str(script), command], env=env, cwd=rd / "work",
                               timeout=120, capture_output=True, text=True)
            if p.returncode:
                return {"pass": False, "reason": command, "output": (p.stdout + p.stderr)[-4000:]}
        if fingerprint(rd / "work") != before:
            raise ValueError("gate checks mutated artifact")
        return {"pass": True, "output": p.stdout[-4000:]}
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        return {"pass": False, "reason": str(exc)}


class ScopedProposer:
    """Coarse editor-session safeguard; not token or spend metering."""
    def __init__(self, proposer, budget=5):
        self.proposer, self.budget, self.count = proposer, budget, 0
        self.lock = threading.Lock()

    def __getattr__(self, name):
        return getattr(self.proposer, name)

    def call(self, *args, **kwargs):
        with self.lock:
            if self.count >= self.budget:
                raise RuntimeError("editor session budget exhausted")
            self.count += 1
            kwargs["max_attempts"] = 1
            return self.proposer.call(*args, **kwargs)


def run_round(adapter, proposer, *, training_id: str, task_ids: list[str],
              editable: set[str], pins: Mapping[Path, str], verifier: Path,
              verifier_sha: str, evidence: Path, round_id: str) -> dict:
    """Existing Harness² self-editor -> candidate tree -> independent qualification.

    Caller constructs the isolated FreehandAdapter with mandatory Taskgate checks,
    exact doctrine paths and no shared home. Only POSIX runtime is supported.
    The editor's experience library is quarantined inside the fresh lab.
    A successful holdout comparison retains the exact tree and evidence in a
    separate qualified-candidate directory, never a canonical or live library.
    """
    from harness2.core.schedule import Namespace, run_task
    from harness2.core import tree, library
    if os.name != "posix" or adapter.home is not None:
        raise ValueError("requires isolated POSIX Freehand homes")
    if not adapter.gate_checks or {Path(p).resolve() for p in adapter.doctrine} != {Path(p).resolve() for p in pins}:
        raise ValueError("Taskgate and exact doctrine pins required")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", training_id) or not re.fullmatch(r"[A-Za-z0-9_-]+", round_id):
        raise ValueError("unsafe identifiers")
    check_doctrine(pins)
    if digest(Path(verifier)) != verifier_sha.lower():
        raise ValueError("untrusted verifier")
    if not 1 <= len(task_ids) <= 2 or training_id in task_ids or len(set(task_ids)) != len(task_ids):
        raise ValueError("separate one or two holdouts required")
    if not set(task_ids + [training_id]) <= set(adapter.tasks()):
        raise ValueError("unknown task")
    root = Path(adapter.root).resolve()
    if any(Path(p).resolve().is_relative_to(root) for p in [*pins, verifier]):
        raise ValueError("owner doctrine and verifier must be outside the lab")
    if evidence.exists() or root.joinpath("executions").exists() or root.joinpath("runs").exists():
        raise ValueError("fresh adapter root and evidence required")
    # Reserve this isolated round before any inference. A killed run must be reconciled,
    # never silently deleted/restarted.
    (root / "ROUND_STARTED").open("x").close()
    baseline = Path(adapter.base_harness())
    base_hash = fingerprint(baseline)
    surface = adapter.substrate.surface()
    def read_tree(p):
        fingerprint(Path(p))  # reject links before materialisation
        rejected = []
        result = tree.read_tree(surface, p, rejected=rejected)
        if rejected:
            raise ValueError("off-surface files: " + ", ".join(rejected))
        return result
    guarded = ScopedAdapter(adapter, read_tree(baseline), editable, pins, verifier, verifier_sha,
                            read_tree, budget=8)
    # Keep H²'s real reflection mechanism, but quarantine every unverified lesson.
    quarantine = library.Library(root=root / "unverified-library", domain=adapter.domain,
                                 surface=adapter.substrate.surface())
    bounded_proposer = ScopedProposer(proposer)
    res = run_task(training_id, 1, adapter=guarded, prop=bounded_proposer,
                   runs_root=adapter.spec.runs_root, modes=("agg",), tag=round_id,
                   selector_prop=bounded_proposer, library=quarantine)
    if fingerprint(baseline) != base_hash:
        raise ValueError("baseline changed during self-edit")
    sel = res.selections.get("agg", {})
    if not sel.get("ok") or not sel.get("chosen_label") or not sel.get("chosen_run_dir"):
        raise ValueError("Harness² did not select a candidate")
    label = sel["chosen_label"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError("unsafe selected label")
    selected = guarded.verify(Path(sel["chosen_run_dir"]), training_id)
    if not selected["pass"]:
        raise ValueError("selected training result failed independent verification")
    ns = Namespace(adapter.spec.name, adapter.substrate.name, "agg", 1, None, round_id)
    candidate = ns.task_dir(adapter.spec.runs_root, training_id) / "harnesses" / label
    selected_tree = read_tree(candidate)
    guarded.validate_tree(selected_tree)
    # H² may materialise standard README stubs; compare clean editable surfaces.
    clean = root / "comparison"
    tree.write_tree(surface, read_tree(baseline), clean / "baseline", stubs=False)
    tree.write_tree(surface, selected_tree, clean / "candidate", stubs=False)
    candidate = clean / "candidate"
    report = qualify_holdouts(guarded, clean / "baseline", candidate, task_ids=task_ids,
                              training_id=training_id, editable=editable, pins=pins, verifier=verifier,
                              verifier_sha=verifier_sha, evidence=evidence, round_id=round_id)
    if report["status"] == "QUALIFIED_CANDIDATE":
        retained = root / "qualified-candidate"
        retained.mkdir()
        shutil.copytree(candidate, retained / "harness")
        if fingerprint(retained / "harness") != report["trees"]["candidate"]:
            raise ValueError("retained tree hash mismatch")
        # Raw model reflection remains in quarantine; only the tested tree and
        # independently measured effects enter this candidate record.
        (retained / "qualification.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        if json.loads((retained / "qualification.json").read_text(encoding="utf-8")) != report:
            raise ValueError("retained receipt readback mismatch")
        report["retained_candidate"] = str(retained)
        with evidence.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(report, sort_keys=True) + "\n")
    return report
