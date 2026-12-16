# Freehand as a Harness² executor

[Harness²](https://github.com/google-research/harness2) improves an agent harness from what rollouts show, with no
answer key: editors propose changes, rollouts try them, a selector picks a result, and a reflector writes one lesson
into a library that the next task reads. Upstream it runs rollouts under OpenCode or Codex. `freehand_h2.py` runs
them under Freehand, and puts the owner's PE Drive and Code Aid rules where Harness² makes its decisions.

## What it adds

| Where | What | How it is held |
|---|---|---|
| The agent (every rollout) | A short rule card in `guardrails.md`: PE002, PE025, M10, M04, Code Aid | `validate_tree` rejects any edit that changes or drops the card |
| The editors and composer | Code Aid's order of work as "what good process looks like"; PE rules as the levers to reach for | `controller_prompts()` fills Harness²'s own prompt slots |
| The selector | M10 / PE025 / PE002 as the checks for picking a result | same |
| Every rollout (optional) | `contrib/taskgate`: no write until a task spec passes; canonical doctrine files must be read first | `gate_checks=` and `doctrine=` on the adapter |

The card is a reminder, not the doctrine. Code Aid says not to claim it is applied unless it was loaded, so the
loading is done by the gate: pass the canonical files as `doctrine=[...]` and the agent cannot work until it has
read them. No doctrine version is written into this code.

Freehand has one tool (bash), no plugins and no subagents. The tree schema is OpenCode's so Harness²'s prompts and
validators apply unchanged; a proposed `plugin/` or `sub_agents/` file is rejected with a message the editor sees.

## Use

```python
from harness2.core.proposer import Proposer
from harness2.core.schedule import run_domain
from harness2.core.spec import ChannelSpec
import freehand_h2 as h2

editor = ChannelSpec("opencode", "anthropic/<model id>")           # the model that edits the harness (see below)
adapter = h2.FreehandAdapter(
    root="runs/mine", tasks_dir="tasks",                          # tasks/<id>/task.md, tasks/<id>/files/
    work="what a practitioner needs done, in one line",
    system_prompt="Role and procedure for the agent.\n",
    provider="anthropic", model="<model id>", api_key_env="ANTHROPIC_API_KEY",
    gate_checks={"unit": "python -m pytest -q"},                  # optional: the task gate round every rollout
    doctrine=["PE_DRIVE_CANONICAL.md", "CODE_AID_CANONICAL.md"],  # optional: must be read before work
    editor=editor,
)
run_domain(adapter.domain, adapter.tasks(), 2, adapter=adapter, prop=Proposer(editor),
           runs_root=adapter.spec.runs_root, library_root="runs/mine/library", modes=("agg",))
```

The editor can be Freehand too, so one sign-in or key serves rollouts and editor. Harness²'s own editors
(`opencode`, `claude_cli`) cannot use a ChatGPT sign-in. `FreehandProposer` runs each editor session through
`freehand -p - --json` instead, keeping Harness²'s retries, cache, audit and harvest of edited files:

```python
editor = ChannelSpec("opencode", "<model id>")          # kind "opencode" only picks the transport that is replaced
fh = dict(provider="openai-responses", api_key_env="OPENAI_API_KEY",
          home=Path("<signed-in Freehand home>"))       # home: for a ChatGPT sign-in
adapter = h2.FreehandAdapter(..., editor=editor, **fh)  # same spec as the Proposer, or the selector reverts to OpenCode
prop = h2.FreehandProposer(editor, **fh)
```

The editor may also take `api_base=`, `freehand=` (the argv prefix) and the spec's `effort`. Freehand has no
system-prompt flag, so the system text goes ahead of the mission in the task.

Rollout providers are Freehand's: `anthropic` (Claude), `openai-responses` (OpenAI key; or a ChatGPT sign-in, for which pass
`home=` pointing at the signed-in Freehand home), `openai-chat` with `api_base` (Meta Muse, OpenRouter, local
servers), `copilot`. Each rollout leaves `executions/<run id>/` with `events.jsonl`, `work/`, `exit` and the
harness fingerprint.

## Windows

Native Windows does not work today, for three reasons outside this directory. Freehand's own `main` refuses to run on
`win32` (`src/freehand/cli.py:1169`: "requires POSIX bash"), and its bash tool needs POSIX `bash -lc`, `killpg` and
`SIGKILL` (`src/freehand/runtime/agent.py:1513-1541`). Harness² is marked POSIX-only and calls `fcntl.flock` in
`core/schedule.py:311` (`_write_summary`, reached by every `run_domain` task), which does not import on Windows.
Harness² also needs Python 3.12 or 3.13 (`requires-python = ">=3.12,<3.14"`), so Python 3.14 cannot install it.
Run all of this inside WSL2 (Ubuntu, with Python 3.12 or 3.13 and `uv`) and follow the Linux steps there.

What native Windows can still do is install and import the package and run the tests that do not start Freehand.
Prerequisites: a `uv` recent enough to read `uv.lock` (version 1, revision 5), Python 3.12 or 3.13 for the venv
(`uv python install 3.13`), and `harness2` cloned next to this repo. In cmd.exe, from the FreeHand folder:

```bat
uv sync --extra dev --python 3.13
uv pip install -e ..\harness2
uv run pytest -q tests/test_harness2.py tests/test_taskgate.py tests/test_hardening.py
```

On native Windows expect the tests that launch `freehand -p` to fail with exit status 2 and the message above. These
changes are for the day those blockers go: UTF-8 is forced for the child process (`PYTHONUTF8=1`, `encoding="utf-8"`),
and the task gate quotes a Python or script path that contains a space. The owner's `--check` commands run through
`cmd.exe` on Windows, so write them without `grep`, `true` or single quotes.

Nothing in this section was run on Windows. See the end of this README for what stays unverified.

## What was checked, and what was not

Checked here, with scripted HTTP stand-ins for the models and a scripted editor (`tests/test_harness2.py`):

- a real `freehand -p` process completes a rollout on the Anthropic Messages, OpenAI Responses and Chat
  Completions wire formats, and the harness text and rule card are in the first request on each;
- a full Harness² round over two tasks: base rollouts show the seeded defect, the edited harness fixes it, the
  result is selected, and the lesson is in the library before the second task;
- the task gate refuses a rollout's first write, accepts the spec, and reports `VERDICT: PASS`;
- `FreehandProposer` sessions edit the harness on disk through a real `freehand -p` process, and a full round
  with Freehand as both executor and editor (scripted model for edit, select and lesson) improves the harness;
- an edit that alters the rule card, or adds a plugin or subagent, is rejected.

Not checked: `FreehandProposer` against a real model or a ChatGPT sign-in (the sign-in path is only the `home=`
setting, untried here), and whether a real model finishes an editor session with only Freehand's bash tool.
Any real model. No API key or sign-in was available, so nothing here shows that Claude, a GPT model or
Muse follows the card, writes a passing spec, or that Harness² with real editors improves a Freehand harness. The
card and controller text are a first draft of the doctrine in Harness²'s slots; whether they help is exactly what a
real run would measure.

Not run on Windows at all: every command in the Windows section, `uv sync` against `uv.lock` there, `pytest` there, the
quoting of the gate command in `cmd.exe`, and the UTF-8 settings. Only a Linux simulation (interpreter and script paths
containing spaces) was run.
