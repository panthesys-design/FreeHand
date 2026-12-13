# Brainworks domain hooks — qualification candidate

Based on draft PR #2 (head bf17c7bb), not an independent production release. The gate now requires every owner check in the spec and runs every owner check on done/accept, even if a stale or forged spec omits one. Snapshot hashes stream every file, including >2 MB artifacts. Pre-spec git branch mutation is refused. Launch checks script writability too.

## Configure one isolated owner policy per project and task

Run `python contrib/taskgate/domain_profile.py manifest.json` to validate the manifest without changing any configuration. For installation specify three distinct, new directories through FREEHAND_HOME, TASKGATE_HOME, TASKGATE_STATE, then add `--apply`. Install and harden under an owner account; run Freehand as a restricted worker with only the intended workspace writable. No shared home, agent-editable check scripts, or credentials in the project. Use WSL2/Linux for Freehand itself. Do not use --allow-writable for qualification.

Manifest schema: domain (coding, animation, hearth), doctrine object with pe/code_aid/domain_skill paths relative to the manifest or absolute, protect list of project-relative paths, checks object with exact names below and owner-approved command strings. All three canonical files must exist. Commands must be independent, task-specific validators. This installer deliberately does not invent the paths or substitute echo/true for actual checks.

| Domain | Mandatory check | Required evidence |
|---|---|---|
| coding | skill_usage | version/hash and trace of required workflow execution |
| coding | unit | owner-controlled targeted tests |
| coding | regression | existing baseline regression plus diff/behavior assertions |
| animation | skill_usage | actual Sprite Building skill version/hash, step receipts tied to source and outputs |
| animation | joint_geometry | overlap/gaps, pivot registration, deformation and foot locking where applicable |
| animation | vision_review | independent vision validation of rendered frames and contact sheet, not a text-only guess |
| animation | export | expected frame count, alpha, canvas, atlas, timing and engine import |
| hearth | skill_usage | QA/Workbench execution receipt with version/hash |
| hearth | source_identity | exact OEM, model, variant, fuel and manual page/source hash |
| hearth | diagram_vision | independent visual examination of relevant diagrams/tables, including unresolved callouts |
| hearth | qa | structured records, units, provenance, missing fields and conflicts |
| hearth | safety_review | owner-approved safety checks and explicit manual review for installation/venting conclusions |

Use protected paths for skill sources, source manuals, test fixtures, acceptance scripts and original artwork. Keep validator code and evidence signing outside the writable workspace. Owner must explicitly specify in-scope outputs. A missing verifier is a blocker; do not use a dummy PASS. For safety-critical Hearth outputs require a manual AC as well; NEEDS_REVIEW cannot be auto-accepted. Never use these hooks to authorize installation advice, sales, supplier contact or deployment.

## Qualification order

1. Coding: one isolated known-failing fixture, prove pre-spec denial and test failure on an incomplete patch; prove pass only after all checks.
2. Animation: one bounded joint-repair case; prove missing skill trace and missing vision review each fail independently; verify exact before/after artifacts and render; no batch until accepted.
3. Hearth: one known manual/variant; deliberately omit diagram evidence and supply a mismatched source; both must fail. Review extraction with human owner before any safety-critical conclusion.
4. Repeat through the real Freehand headless path and then the existing authorized relay/adapter. Record actual model/provider, exit, check results, hashes, usage and duration. Do not call a scripted provider a real-model pass.

## Residual limitations

Taskgate is a lexical command gate, not a sandbox; agent-writable state can be forged. External owner-controlled verification and OS isolation are required. A model can still choose inappropriate criteria even when all check names are present. The profile installer validates configuration shape; it does not itself implement the domain-specific validators, or authenticate model-generated receipts. Full-file hashing can be slow; cap workspace size using bounded worktrees. No live domain activation or provider use is implied.
