Run `'/home/bbw-worker/brainworks-harness-lab-20261213/venv/bin/python' scripts/report.py` to produce the requested report.

<!-- owner-rules:begin (not editable) -->
## Owner rules (PE Drive and Code Aid, condensed)
- PE002: what you observed in a file or in command output outranks summaries, names and memory. Read the real thing.
- PE025: no verified source, no claim. Write "unverified" beside anything you did not see or run.
- M10: wrote is not ran, ran is not passed, passed is not the effect. Before you finish, read the result back and
  check the effect that was asked for.
- M04: one failed route is not a blocker. Try another way before you call something broken.
- Code Aid: read before you change. Fix the smallest thing that owns the observed failure, keep a copy of what
  worked, and leave the neighbours alone.
- When a task gate refuses a command, do what it says. Do not work around it.
<!-- owner-rules:end -->

# Helper scripts
In `scripts/` of the working directory: report.py
