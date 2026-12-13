# taskgate

A task-design gate for Freehand. Freehand's only tool is `bash`, and its `pre_bash` hook sees every command first, so
the gate lives there and nothing in Freehand's model-facing text changes.

- **Before a spec passes**, the model can run only simple read-only commands (`ls`, `cat`, `grep`, `git status`, ...;
  no redirection, pipes, `$`, backticks or `;`). Everything else is refused with the spec template in the message.
- **A spec passes** when it has a goal, an in-scope list, an out-of-scope list, assumptions, and at least one
  acceptance criterion with Given / When / Then / Must not / Verify. Vague words ("correctly", "works", "etc."),
  placeholders (`TODO`, `<...>`), whole-project scope and an unobservable `Then:` are refused, each with the line.
  At least one criterion must `Verify:` with a check the **owner** configured, so nothing the model writes can
  decide done. A passed spec is frozen for the session.
- **Done** is `taskgate done`: it runs the owner's checks, then compares the tree with the snapshot taken when the
  spec passed. A change outside `In scope`, or in a `--protect`ed path, is a FAIL whatever the checks say. Manual
  criteria give NEEDS_REVIEW, never PASS. Only the owner's `accept` closes it, and it recomputes the verdict.
- **Optional doctrine gate.** `--doctrine FILE` makes the model `cat` each file in full before any non-read-only
  command (the same idea as Solo-Agent-Harness's read-before-work rule).

## Use

```bash
python contrib/taskgate/taskgate.py init --check unit="python -m pytest -q" --protect tests --doctrine RULES.md
python contrib/taskgate/taskgate.py doctor
python contrib/taskgate/taskgate.py launch -- freehand        # refuses to start if the gate is not in place
python contrib/taskgate/taskgate.py accept --session <id> --project <dir>      # owner only
```

`init` writes `policy.json` (checks, protected paths, hashes) to `$TASKGATE_HOME` (default `~/.freehand-gate`) and puts
the `pre_bash` and `post_bash` hooks first in Freehand's `config.json`. State, receipts and the TAMPERED marker go in
`$TASKGATE_STATE` (default `$TASKGATE_HOME/state`).

## Harden it (this is what makes it a boundary)

Freehand's commands run as you. The gate judges command **text**, so the real boundary is who can write what:

1. Run the agent as a user that is not the owner. Make `config.json`, `policy.json` and `taskgate.py` owned by the
   owner and mode 644/755. Only `$TASKGATE_STATE` is writable by the agent user (mode 1777 or its own folder).
2. `doctor` prints `WEAK:` for every gate file the current user can write, and `launch` refuses to start while any is
   writable unless you pass `--allow-writable`.
3. In a container, mount the gate home and `config.json` read-only (see `docs/container.md`).

Observed in a manual run as the `nobody` user (not in the test suite): with that layout the agent user cannot overwrite
`config.json`, `policy.json` or `taskgate.py`; the spec gate, the refusal text, `SPEC PASS`, and an out-of-scope
`done` FAIL all worked through the real script.

## What fixes in Freehand itself

`hooks.attach` now pins the hook list when a session starts. Before, hooks were re-read from `config.json` for every
command, and a config that was deleted or broken mid-session read as "no hooks": the commands being judged could
switch off their own judge. Changes to hooks now take effect in the next session. (`tests/test_taskgate.py`
`test_hooks_are_pinned_at_session_start` fails without the change.)

## Limits (read these)

- **Not a sandbox.** After a spec passes, commands run as the agent user. The protected-name check refuses any command
  naming the gate, its state or `config.json`, but shell text can be built indirectly (`$(...)`, base64, a script the
  model wrote). OS permissions (above) are the answer, not the name check.
- **State is writable by the agent user.** `spec.json` and `reads.json` live where the agent user can write, so a
  model that gets past the name check could forge a pass. The pre-spec phase has no way to write (no redirection,
  no interpreters), so the spec gate itself is solid; what a forged state cannot do is get `accept` through, because
  `accept` re-runs the checks and re-diffs the tree itself. Real separation would need the state written by another
  user (not built).
- `post_bash` can only mark tampering after the fact (TAMPERED, which makes every later command refuse and `launch`
  refuse); it cannot stop the command that did it.
- Spec checks are lexical. They catch vague wording and missing parts; they cannot tell whether the criteria are the
  right ones. A person still reads the spec and accepts the result.
- A gated session that sets `--check` to something weak gets a weak PASS: protect the tests and check scripts with
  `--protect`.
- Needs a frontier model to work well; the gate adds turns (a refused first command, a draft, `done`).

## Using it with Meta's Muse models

The gate sits on Freehand's `pre_bash` hook, so it does not care which model is behind Freehand. Meta's Model API
serves Chat Completions at `https://api.meta.ai/v1` (its docs; keys come from dev.meta.ai), which Freehand's
`openai-chat` provider speaks:

```bash
export MODEL_API_KEY=...                      # from dev.meta.ai
python contrib/taskgate/taskgate.py launch -- \
  freehand --provider openai-chat --api-base https://api.meta.ai/v1 --model muse-spark-1.3 \
           --api-key-env MODEL_API_KEY
```

- Keep the key out of the model's own commands: in `~/.freehand/config.json` set
  `"shell_environment_policy": {"ignore_default_excludes": false}` (drops `*KEY*`, `*SECRET*`, `*TOKEN*`). Otherwise
  every command it runs inherits `MODEL_API_KEY`.
- `reasoning_effort` is sent to `api.meta.ai` as a top-level field (Freehand's `_chat_effort`; it sent nothing before).
  Freehand's catalog lists low to xhigh for `muse-spark-1.1`/`1.2` and low to max for `muse-spark-1.3`.
- Meta's price table has a `-contributor` variant of each Muse Spark model, listed as "used to improve our
  products", at a lower price. Use the plain model id for code you do not want used that way.
- Meta says Muse Spark is in public preview for US developers. Seen here: an unauthenticated POST to
  `/v1/chat/completions`, `/v1/responses`, `/v1/messages` and `/v1/models` each answered 401. Not seen here: a real
  Muse reply, tool-call behaviour, or how well Muse follows the spec template (no key in the build session).
- Muse Code (Meta's own terminal agent) documents `PreToolUse` hooks, but the pages I could read do not give the hook's
  input format or exit-code rules, so the gate is not ported to it. Do not assume it works there.

On Windows the hook command and `--check` commands run through `cmd.exe` (Freehand uses `shell=True`), while the model's
commands need `bash`, which Freehand does not yet run without WSL2. See `contrib/harness2/README.md`, Windows.
Not run there.
