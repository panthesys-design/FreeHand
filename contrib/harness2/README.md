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

The editor is Harness²'s own and runs outside Freehand: its `opencode` channel needs OpenCode installed by
`harness2-setup` and reads the provider's key (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`); its `claude_cli` channel
starts the Claude Code CLI with `--dangerously-skip-permissions` and is hard-wired to Claude on Google Vertex AI.
Neither can use a ChatGPT sign-in.

Rollout providers are Freehand's: `anthropic` (Claude), `openai-responses` (OpenAI key; or a ChatGPT sign-in, for which pass
`home=` pointing at the signed-in Freehand home), `openai-chat` with `api_base` (Meta Muse, OpenRouter, local
servers), `copilot`. Each rollout leaves `executions/<run id>/` with `events.jsonl`, `work/`, `exit` and the
harness fingerprint.

## What was checked, and what was not

Checked here, with scripted HTTP stand-ins for the models and a scripted editor (`tests/test_harness2.py`):

- a real `freehand -p` process completes a rollout on the Anthropic Messages, OpenAI Responses and Chat
  Completions wire formats, and the harness text and rule card are in the first request on each;
- a full Harness² round over two tasks: base rollouts show the seeded defect, the edited harness fixes it, the
  result is selected, and the lesson is in the library before the second task;
- the task gate refuses a rollout's first write, accepts the spec, and reports `VERDICT: PASS`;
- an edit that alters the rule card, or adds a plugin or subagent, is rejected.

Not checked: any real model. No API key or sign-in was available, so nothing here shows that Claude, a GPT model or
Muse follows the card, writes a passing spec, or that Harness² with real editors improves a Freehand harness. The
card and controller text are a first draft of the doctrine in Harness²'s slots; whether they help is exactly what a
real run would measure.
