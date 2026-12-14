# Guarded Harness² learning cycle — qualification candidate

## Intent

Preserve Claude's existing Freehand/Harness² adapter and the domain Taskgate changes.
Do not make the editor a new governing authority or create a parallel task scheduler.
This is a lab-only integration; no production relay recipe or plugin update is implied.

- PE retains pursuit, economic and closure authority.
- Code Aid governs engineering method and change/release discipline.
- The domain specialist and owner acceptance checks govern actual work.
- Freehand executes the bounded rollout; Taskgate enforces the task specification and
  records doctrine reads, scope and mandatory checks.
- Harness² proposes, composes, selects and reflects on edits to the **editable harness**.
- The guarded cycle prevents unapproved edits from entering a rollout, recomputes
  output verification and Taskgate checks, and compares baseline/candidate on separate
  tasks. Raw model lessons remain quarantined. A qualified candidate is not deployment.

## Use the existing interfaces

`contrib/harness2/governed_cycle.py:run_round` invokes Harness²'s actual
`run_task` with one reference rollout, one agg mode, a quarantined Library and
the existing FreehandAdapter/FreehandProposer. It does not modify upstream Harness².

Construct a **fresh POSIX lab** using the existing adapter instructions in README.md.
Use an owner-supplied task corpus (one training task and one or two distinct holdouts),
the current verified PE/Code Aid and applicable specialist pins, an exact edit-path
allowlist, and a trusted deterministic verifier outside the lab.

Example shape (parameters deliberately not filled with credentials or dummy checks):

```python
from governed_cycle import run_round

report = run_round(
    adapter, proposer,
    training_id="training",
    task_ids=["hold1", "hold2"],
    editable={"skills/method/SKILL.md"},
    pins=owner_doctrine_sha256s,
    verifier=owner_verifier_path,
    verifier_sha=owner_verifier_sha256,
    evidence=lab / "round-evidence.jsonl",
    round_id="h2-pilot-01",
)
```

Adapter must have nonempty owner-defined gate_checks and exact doctrine paths matching
pins, no shared home, and no existing executions/runs. The verifier is invoked with
task_id and actual work directory; exit 0 = measured pass, exit 1 = measured defect,
2+ = infrastructure or invalid fixture. Verifiers must be read-only and not import
untrusted code unless an independently isolated environment is in place.

The pilot is bounded to eight sequential rollout invocations and five editor sessions
with retries capped to one; this is a coarse runaway limit, **not model-token, dollar
or wall-clock metering**. Use an approved local/zero-spend provider for live qualification.

Successful qualification requires candidate pass on every holdout and a genuine
measured improvement over baseline on at least one; crash/timeout is not improvement.
The training result must also pass independent verification and Taskgate re-evaluation.
The report does not authorize a merge or automatically promote the candidate.

A qualifying candidate is retained under `qualified-candidate/harness` with the
comparison record. The model's unreviewed experience stays in `unverified-library`.
Use that candidate as the baseline of a subsequent isolated round only after the
owner/controller accepts its limited scope and provenance. Revalidate doctrine and
candidate hashes. No auto-merge, no canonical edits, no automatic live promotion.

## Actual tests

At commit a05f621bf39be894fac2072ba7b754f177feb2c8, SophiaStation isolated checkout
`C:\Brainworks\FreeHand-governed-h2-20261213`:
- `python -B tests/test_governed_h2_cycle.py -v` — 14 passed.
- `python -B tests/test_domain_hooks.py -v` — 6 passed.
- Both exit codes 0, captured in `%TEMP%\freehand-governed-h2-20261213-v4.txt`.

The comparison uses a deterministic replay adapter and real subprocess verifier.
The Taskgate recomputation test invokes the actual Taskgate CLI: no doctrine reads
rejects; recorded reads + correct artifact passes; changed artifact rejects. Other
tests exercise failure on out-of-scope edit, changed doctrine/verifier, false worker
receipt, interrupted runtime, regression, duplicate round, reused training fixture
and editor budget. Earlier test runs failed on invalid fixture goal length and Windows
path quoting; corrected fixtures without relaxing the gate. Logs v2 and v3 retained.

## Limits and next acceptance

This has NOT run the real Harness² scheduler/editor with a live model or Freehand CLI.
The adapter interface was inspected against upstream Harness²
6868817518876de8fd170c6a8354daca273b6191. Pin that upstream checkout and qualify its
actual behavior; do not imply the inspected version was installed or tested.

SophiaStation has no WSL distro; Desktop91 and Ben did not expose a usable distro in
read-only WSL probes. Native Windows Freehand CLI and Harness² POSIX locking remain
blockers. The Linux chat container could not resolve GitHub. The existing Windows
HTTP relay exposes only approved recipes, not this scheduler or arbitrary editor work.

Taskgate's same-user state is not tamper-resistant. A worker can potentially alter
unprotected state, see nominal holdouts, or bypass lexical restrictions. Before real
model self-editing, isolate the editor/rollout and verifier using actual OS ownership,
separate read-only canonical/acceptance inputs, no unapproved external calls, and
controller-owned logs. Scope checks do not prove semantic obedience. No claim of
mechanical PE enforcement in ordinary Chat.

Next acceptance: run the inherited Harness² fake-provider tests under POSIX and then
one real, bounded self-edit round on a recurring Brainworks omission (write without
readback or a skipped required verification). Keep the baseline failing artifact,
actual editor diff, holdout outcomes, independent gates and candidate receipt.
Prove a later independent assignment consumes the qualified edit and avoids the
failure; reject a rule-weakening and regression candidate. No changes to active Sprite
Working or production Freehand until this is demonstrated.
