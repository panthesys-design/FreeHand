"""Freehand as an executor for Harness² (github.com/google-research/harness2), steered by the owner's rules.

Harness² edits an agent harness (system prompt, guardrails, memory, tool guidance, skills, scripts) from what
rollouts show, without ground truth. This file lets those rollouts run under Freehand, and puts the owner's
PE Drive / Code Aid rules in three places:

  the executor    a short rule card in guardrails.md that no harness edit may change or drop
  the controller  what Harness²'s editors, composer and selector are told good process and a good result are
  the gate        optionally, contrib/taskgate around every rollout: no write before a task spec passes

Needs `harness2` importable (Python 3.12+). Nothing here calls a model: the launcher starts `freehand -p`.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Sequence

from harness2.core import runmark, tree
from harness2.core.proposer import Proposer
from harness2.core.spec import BenchPrompts, BenchSpec, ChannelSpec
from harness2.substrate.base import Install
from harness2.substrate.opencode import OPENCODE_SURFACE

TASKGATE = Path(__file__).resolve().parent.parent / "taskgate" / "taskgate.py"

# The card is a condensed reminder, not the doctrine. Hydration is the gate's job: pass the canonical files as
# `doctrine=` and the task gate refuses work until the agent has read them.
CARD_BEGIN = "<!-- owner-rules:begin (not editable) -->"
CARD_END = "<!-- owner-rules:end -->"
RULE_CARD = f"""{CARD_BEGIN}
## Owner rules (PE Drive and Code Aid, condensed)
- PE002: what you observed in a file or in command output outranks summaries, names and memory. Read the real thing.
- PE025: no verified source, no claim. Write "unverified" beside anything you did not see or run.
- M10: wrote is not ran, ran is not passed, passed is not the effect. Before you finish, read the result back and
  check the effect that was asked for.
- M04: one failed route is not a blocker. Try another way before you call something broken.
- Code Aid: read before you change. Fix the smallest thing that owns the observed failure, keep a copy of what
  worked, and leave the neighbours alone.
- When a task gate refuses a command, do what it says. Do not work around it.
{CARD_END}
"""

YARDSTICK = """\
Good process here follows Code Aid, in this order:
1. Inspect real evidence: the run reads the actual files and output before it changes anything. A file name, a
   label or a remembered summary is not evidence.
2. Localize: find the earliest unrecovered failure and the smallest component that owns it.
3. Preserve: keep a copy of what works before editing it.
4. Smallest falsifiable change: fix the observed defect first. No redesign of adjacent parts, and no new
   mechanism unless the existing owner cannot solve a gap that has been seen more than once.
5. Focused check on the changed behavior, then the wider inherited checks.
6. Read back and test the effect. SOURCE CHANGED is not CHECKS PASS, and CHECKS PASS is not INTENDED EFFECT
   VERIFIED. A run that stops at "the file was written" has not finished.
A harness edit is held to the same order: change only what a trajectory shows failing, in the smallest
component that owns it, and name the moment in the trajectory the edit would change."""

INV_LEVERS = """\
This executor is Freehand: one bash tool, no plugins and no subagents. A `plugin/` or `sub_agents/` file is
rejected. What the agent cannot skip is the owner's task gate, which sits outside this tree; do not restate,
soften or route around it. The block between the owner-rules markers in `guardrails.md` must stay exactly as
it is.
Levers that follow the owner's rules:
- PE002 (observed beats claimed): a line or skill that makes the agent open the real file or output at the
  point a trajectory shows it guessing.
- M10 (effect ladder): a read-back step before the final reply, where a trajectory shows a run ending on an
  unchecked write.
- M04 (false boundary): a second route for a step a trajectory shows abandoned after one failure.
- PE025 (no source, no claim): the agent marks as unverified what it did not see or run."""

DOM_LEVERS = """\
Prefer a script for an operation the runs did by hand and got wrong, and a skill with a trigger line for a
recurring situation. Prototype posture: the leanest harness that fixes the observed failure. Text that only
future-proofs must be cut."""

DOMAIN_GUIDANCE = """\
The owner's rules apply to you as well as to the agent: PE002, a trajectory outranks your expectation of what
the agent did; PE025, cite the run and the moment for every claim about behavior, or leave the claim out."""

SELECTION_CHECKS = """\
- Every value the request asks for is present as a value, with no placeholder and no described-but-unperformed
  step (M10).
- Statements in the result can be traced to the source material; a statement with no visible source counts as
  missing, not as correct (PE025).
- Where the result and the source material disagree, the source material wins (PE002)."""


def controller_prompts(work: str, **overrides: str) -> BenchPrompts:
    """The prompt profile that carries Code Aid and the PE rules into Harness²'s editors, composer and selector."""
    fields = {"yardstick": YARDSTICK, "inv_levers": INV_LEVERS, "dom_levers": DOM_LEVERS,
              "domain_guidance": DOMAIN_GUIDANCE, "selection_checks": SELECTION_CHECKS}
    fields.update(overrides)
    return BenchPrompts(work=work, **fields)


def validate_tree(harness: Mapping[str, str]) -> None:
    """What a Freehand harness must keep, whatever an editor proposes. The message goes back to the editor."""
    problems = []
    if RULE_CARD.strip() not in harness.get("guardrails.md", ""):
        problems.append("guardrails.md must keep the owner-rules block byte for byte, markers included; "
                        "restore it and put your own rules outside it")
    for rel in sorted(harness):
        if rel.startswith(("plugin/", "sub_agents/")) and not rel.endswith("README.md"):
            problems.append(f"{rel}: Freehand runs no plugins or subagents; use a skill or a script instead")
    if problems:
        raise ValueError("; ".join(problems))


def base_tree(system_prompt: str, scripts: Mapping[str, str] | None = None) -> dict[str, str]:
    """A starting harness: the given system prompt, the rule card as guardrails, and any helper scripts."""
    out = {name: "" for name in OPENCODE_SURFACE.always_on}
    out["systemprompt.md"] = system_prompt
    out["guardrails.md"] = RULE_CARD
    out.update({f"scripts/{name}": body for name, body in (scripts or {}).items()})
    return out


def render_events(path: Path, *, obs_trunc: int, max_chars: int, args_trunc: int = 2000) -> str:
    """`freehand -p --json` output in the [ACTION]/[OBSERVATION] grammar Harness²'s prompts read."""
    lines: list[str] = []
    said: list[str] = []

    def flush() -> None:
        if said:
            lines.append("[ASSISTANT] " + "".join(said).strip())
            said.clear()

    try:
        raw = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    for row in raw:
        try:
            ev = json.loads(row)
        except ValueError:
            continue
        kind = ev.get("type") if isinstance(ev, dict) else None
        if kind == "text":
            said.append(str(ev.get("delta", "")))
            continue
        flush()
        if kind == "tool_start":
            args = ev.get("args") or {}
            shown = args.get("command") if isinstance(args, dict) and "command" in args else json.dumps(args)
            lines.append(f"[ACTION] {ev.get('name', 'tool')}: {str(shown)[:args_trunc]}")
        elif kind == "tool_end":
            result = str(ev.get("result", ""))
            refused = "blocked by hook" in result[:40]
            lines.append(("[OBSERVATION ERROR]\n" if refused else "[OBSERVATION]\n") + result[:obs_trunc])
        elif kind == "result" and ev.get("status") != "done":
            lines.append(f"[ERROR] {ev.get('status')}: {ev.get('summary', '')}")
    flush()
    return "\n".join(lines)[:max_chars]


class FreehandSubstrate:
    """Freehand behind Harness²'s Substrate interface. The tree schema is OpenCode's, so Harness²'s own prompts
    and validators apply; `validate_tree` above turns away the two components Freehand does not run."""

    name = "fh"

    def surface(self):
        return OPENCODE_SURFACE

    def materialise(self, tree_dir: Path, spec, ctx: Mapping[str, str]) -> Install:
        """Stage the tree as a Freehand project: AGENTS.md, .agents/skills/<name>/, scripts/."""
        tree_dir = Path(tree_dir)
        if not tree.is_tree(OPENCODE_SURFACE, tree_dir):
            raise ValueError(f"{tree_dir} is not a harness tree (no always-on file present)")
        staged = Path(tempfile.mkdtemp(prefix="adapt-fh-"))
        parts = [text for name in OPENCODE_SURFACE.always_on
                 if (tree_dir / name).is_file() and (text := (tree_dir / name).read_text(encoding="utf-8").strip())]
        scripts = sorted(p.name for p in tree_dir.glob("scripts/*.py"))
        if scripts:
            parts.append("# Helper scripts\nIn `scripts/` of the working directory: " + ", ".join(scripts))
        (staged / "AGENTS.md").write_text("\n\n".join(parts) + "\n", encoding="utf-8")
        if (tree_dir / "scripts").is_dir():
            shutil.copytree(tree_dir / "scripts", staged / "scripts", ignore=shutil.ignore_patterns("README.md"))
        for skill in sorted(tree_dir.glob("skills/*/SKILL.md")):
            shutil.copytree(skill.parent, staged / ".agents" / "skills" / skill.parent.name)
        for key, body in ctx.items():
            if key.startswith("file:"):
                dest = staged / tree.normalize_rel(key[len("file:"):])
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(body, encoding="utf-8")
        return Install(staging_dir=staged, fingerprint=runmark.fingerprint(tree_dir))

    def run_argv(self, *, provider: str, model: str, api_base: str = "", api_key_env: str = "",
                 effort: str = "", freehand: Sequence[str] = ()) -> list[str]:
        argv = [*(freehand or [sys.executable, "-m", "freehand"]), "-p", "-", "--json", "--provider", provider,
                "--model", model]
        for flag, value in (("--api-base", api_base), ("--api-key-env", api_key_env), ("--effort", effort)):
            if value:
                argv += [flag, value]
        return argv

    def execute(self, task_ref, install, run_ids, timeout):
        raise NotImplementedError("rollouts are launched by FreehandAdapter.execute")

    def read_trajectory(self, stream_path: Path, *, obs_trunc: int, max_chars: int, args_trunc: int = 2000) -> str:
        return render_events(stream_path, obs_trunc=obs_trunc, max_chars=max_chars, args_trunc=args_trunc)

    def preflight(self) -> None:
        if importlib.util.find_spec("freehand") is None:
            raise RuntimeError("Freehand is not importable here; install it with `uv tool install freehand-ai` "
                               "or run inside its checkout")


@dataclass
class FreehandAdapter:
    """Tasks from a folder, run under Freehand. `tasks_dir/<id>/task.md` is the request and `tasks_dir/<id>/files/`
    the material it is done against; the agent is asked to leave its result in `deliverable`.

    `home` is the FREEHAND_HOME rollouts use. Left out, every rollout gets an empty one of its own, which suits
    a provider that reads an API key from the environment. Give your own to use a ChatGPT or Copilot sign-in;
    its config.json then gains a trust entry per rollout folder (and the gate's hooks, with `gate_checks`).
    `gate_checks` (name -> command) puts the task gate round every rollout; `doctrine` files must then be read
    by the agent before the gate lets it work."""

    root: Path
    tasks_dir: Path
    work: str
    system_prompt: str
    provider: str
    model: str
    api_base: str = ""
    api_key_env: str = ""
    effort: str = ""
    deliverable: str = "answer.txt"
    domain: str = "general"
    scripts: Mapping[str, str] = field(default_factory=dict)
    home: Path | None = None
    gate_checks: Mapping[str, str] | None = None
    doctrine: Sequence[Path] = ()
    freehand: Sequence[str] = ()
    timeout: int = 1800
    editor: ChannelSpec | None = None

    def __post_init__(self) -> None:
        self.root, self.tasks_dir = Path(self.root).resolve(), Path(self.tasks_dir).resolve()
        self.substrate = FreehandSubstrate()
        channel = self.editor or ChannelSpec("opencode", "local/none")
        self.spec = BenchSpec(name="freehand", runs_root=self.root / "runs", install_mode="workspace_agents_md",
                              prompts=controller_prompts(self.work),
                              channels={"proposer": channel, "selector": channel})
        if not tree.is_tree(OPENCODE_SURFACE, self.base_harness()):
            tree.write_tree(OPENCODE_SURFACE, base_tree(self.system_prompt, self.scripts), self.base_harness(),
                            stubs=False)

    def tasks(self, split: str = "all") -> list[str]:
        return sorted(p.parent.name for p in self.tasks_dir.glob("*/task.md"))

    def domain_of(self, task_id: str) -> str:
        return self.domain

    def task_prompt(self, task_id: str) -> str:
        return (self.tasks_dir / task_id / "task.md").read_text(encoding="utf-8")

    def task_files(self, task_id: str) -> Path | None:
        files = self.tasks_dir / task_id / "files"
        return files if files.is_dir() else None

    def base_harness(self) -> Path:
        return self.root / "base"

    def validate_tree(self, harness: Mapping[str, str]) -> None:
        validate_tree(harness)

    def score(self, run_dir: Path, task_id: str) -> dict | None:
        return None

    def _env(self, run_dir: Path) -> dict[str, str]:
        env = dict(os.environ)
        env["FREEHAND_HOME"] = str(self.home or run_dir / "home")
        env["PYTHONUTF8"] = "1"                                # task text in on stdin and events out are UTF-8
        if self.gate_checks is not None:
            env["TASKGATE_HOME"], env["TASKGATE_STATE"] = str(run_dir / "gate"), str(run_dir / "gate-state")
        return env

    def _prepare(self, work: Path, env: dict[str, str]) -> None:
        """Trust the rollout folder (its AGENTS.md and skills are the harness under test) and install the gate."""
        Path(env["FREEHAND_HOME"]).mkdir(parents=True, exist_ok=True)
        code = ("import sys; from pathlib import Path; from freehand import session; "
                "session.set_trust(Path(sys.argv[1]), True)")
        subprocess.run([sys.executable, "-c", code, str(work)], env=env, check=True, capture_output=True, timeout=60)
        if self.gate_checks is not None:
            argv = [sys.executable, str(TASKGATE), "init"]
            for name, command in self.gate_checks.items():
                argv += ["--check", f"{name}={command}"]
            for path in self.doctrine:
                argv += ["--doctrine", str(path)]
            subprocess.run(argv, env=env, check=True, capture_output=True, timeout=60)

    def execute(self, task_id: str, harness_dir: Path | None, run_id: str, *, timeout: int | None = None) -> Path:
        run_dir = self.root / "executions" / run_id
        if (run_dir / "exit").is_file():                       # idempotent by run_id
            return run_dir
        shutil.rmtree(run_dir, ignore_errors=True)
        work = run_dir / "work"
        files = self.task_files(task_id)
        if files:
            shutil.copytree(files, work)
        else:
            work.mkdir(parents=True)
        install = self.substrate.materialise(harness_dir or self.base_harness(), self.spec, {})
        try:
            shutil.copytree(install.staging_dir, work, dirs_exist_ok=True)
        finally:
            shutil.rmtree(install.staging_dir, ignore_errors=True)
        env = self._env(run_dir)
        self._prepare(work, env)
        task = f"{self.task_prompt(task_id).strip()}\n\nLeave the result in `{self.deliverable}` in this directory.\n"
        argv = self.substrate.run_argv(provider=self.provider, model=self.model, api_base=self.api_base,
                                       api_key_env=self.api_key_env, effort=self.effort, freehand=self.freehand)
        try:
            done = subprocess.run(argv, input=task, cwd=work, env=env, capture_output=True, encoding="utf-8",
                                  errors="replace", timeout=timeout or self.timeout)
            out, err, code = done.stdout, done.stderr, done.returncode
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else exc.stdout or ""
            out += json.dumps({"type": "result", "status": "timeout", "summary": f"no result in {exc.timeout}s"}) + "\n"
            err, code = "", 124
        (run_dir / "events.jsonl").write_text(out, encoding="utf-8")
        (run_dir / "stderr.txt").write_text(err, encoding="utf-8")
        (run_dir / "harness.sha1").write_text(install.fingerprint + "\n", encoding="utf-8")
        (run_dir / "exit").write_text(f"{code}\n", encoding="utf-8")
        return run_dir

    def delivered(self, run_dir: Path) -> bool:
        return (Path(run_dir) / "work" / self.deliverable).is_file()

    def trajectory(self, run_dir: Path, *, obs_trunc: int) -> str:
        return self.substrate.read_trajectory(Path(run_dir) / "events.jsonl", obs_trunc=obs_trunc, max_chars=400_000)

    def deliverable_text(self, run_dir: Path) -> str:
        path = Path(run_dir) / "work" / self.deliverable
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""

    def deliverable_files(self, run_dir: Path) -> dict[str, str]:
        return {self.deliverable: self.deliverable_text(run_dir)} if self.delivered(run_dir) else {}


@dataclass
class FreehandProposer(Proposer):
    """Harness²'s editor, run through `freehand -p - --json` so one Freehand sign-in or key serves rollouts and editor.

    `Proposer.call` keeps its retries, cache, audit trail and harvest. Only the transport differs: build it on a
    ChannelSpec of kind "opencode" (the kind only picks the transport method, which is overridden here) with the
    model name. `home` is FREEHAND_HOME (give a signed-in one for a ChatGPT sign-in; left out, an empty one per
    session, which suits a key). `api_key_env` names the key variable, which is passed through the env scrub."""

    provider: str = ""
    api_base: str = ""
    api_key_env: str = ""
    home: Path | None = None
    freehand: Sequence[str] = ()

    def _opencode(self, cwd: Path, mission: str, system: str, wall: int) -> tuple[str, float, str]:
        env = self.env()
        if self.api_key_env and self.api_key_env in os.environ:
            env[self.api_key_env] = os.environ[self.api_key_env]
        env["FREEHAND_HOME"] = str(self.home or cwd / "home")
        env["PYTHONUTF8"] = "1"
        argv = FreehandSubstrate().run_argv(provider=self.provider, model=self.spec.model, api_base=self.api_base,
                                            api_key_env=self.api_key_env, effort=self.spec.effort,
                                            freehand=self.freehand)
        task = (f"{system}\n\n---\n\n" if system else "") + mission
        done = subprocess.run(argv, input=task, cwd=cwd, env=env, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=wall)
        said, cost, status, summary = "", 0.0, "", ""
        for row in done.stdout.splitlines():
            try:
                ev = json.loads(row)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            if ev.get("type") == "text":
                said += str(ev.get("delta", ""))
            elif ev.get("type") == "tool_end":
                said = ""                                      # the reply is what the model says after its last tool
            elif ev.get("type") == "result":
                status, summary = str(ev.get("status", "")), str(ev.get("summary", ""))
                cost = float((ev.get("usage") or {}).get("cost_usd") or 0.0)
        if status != "done":
            return "", cost, f"freehand {status or 'rc=%d' % done.returncode}: {summary or done.stderr[-300:]}"
        return said, cost, ""


_BAD = re.compile(r"benchmark|evaluation|grader|rubric|score", re.I)
assert not any(_BAD.search(t) for t in (YARDSTICK, INV_LEVERS, DOM_LEVERS, DOMAIN_GUIDANCE, SELECTION_CHECKS))
