import json, os, re, subprocess, sys, time
from pathlib import Path

LAB = "/home/bbw-worker/brainworks-harness-lab-20261213"
PINS = {"freehand": "afb971daa798b10c788a401cb6f844eb437d44e1",
        "harness2": "6868817518876de8fd170c6a8354daca273b6191"}
# step -> (test file, pytest -k filter or None). The adapter file takes ~28 s whole,
# too close to the 30 s limit, so it runs as three parts that together cover all of it.
TESTS = {"governed": ("test_governed_h2_cycle.py", None),
         "followthrough": ("test_followthrough_h2.py", None),
         "adapter_1": ("test_harness2.py", "rollout or task_gate or edit_cannot or materialise or trajectory"),
         "adapter_2": ("test_harness2.py", "harness2_improves"),
         "adapter_3": ("test_harness2.py", "editor_runs or guarded_native")}
ADAPTER_PARTS = ("adapter_1", "adapter_2", "adapter_3")
ADAPTER_TOTAL = 11  # tests in test_harness2.py at the pinned freehand commit
REQUIRED = ("pins", "governed", "followthrough") + ADAPTER_PARTS
SCHEMA = "harness2-guarded-check-v2"


def wsl_path():
    root = os.environ.get("SYSTEMROOT")
    p = Path(root) / "System32" / "wsl.exe" if root else None
    return str(p) if p is not None and p.is_file() else "wsl.exe"


def wsl(cwd, argv):
    cmd = [wsl_path(), "-d", "Ubuntu", "-u", "bbw-worker", "--cd", cwd, "--exec"] + argv
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)


def run_pins():
    out = {}
    for name in PINS:
        d = LAB + "/" + name
        head = wsl(d, ["git", "rev-parse", "HEAD"])
        st = wsl(d, ["git", "status", "--porcelain"])
        if head.returncode != 0 or st.returncode != 0:
            raise RuntimeError("git failed in " + name)
        out[name] = {"head": head.stdout.strip(), "clean": st.stdout.strip() == ""}
    ok = all(out[n]["head"] == PINS[n] and out[n]["clean"] for n in PINS)
    return {"passed": ok, "repos": out}


def run_test(step):
    t = time.monotonic()
    name, keyword = TESTS[step]
    argv = [LAB + "/venv/bin/python", "-m", "pytest", "tests/" + name, "-q", "-p", "no:cacheprovider"]
    if keyword:
        argv += ["-k", keyword]
    r = wsl(LAB + "/freehand", argv)
    lines = [x for x in r.stdout.splitlines() if x.strip()]
    summary = lines[-1].strip() if lines else ""
    m = re.search(r"(\d+) passed", summary)
    return {"passed": r.returncode == 0, "exit_code": r.returncode, "summary": summary,
            "tests_passed": int(m.group(1)) if m else 0,
            "seconds": round(time.monotonic() - t, 1)}


def run_step(step):
    t = time.monotonic()
    try:
        res = run_pins() if step == "pins" else run_test(step)
    except subprocess.TimeoutExpired:
        res = {"passed": False, "reason": "timeout after 30s"}
    except Exception as e:
        res = {"passed": False, "reason": type(e).__name__ + ": " + str(e)[:200]}
    res["passed"] = res["passed"] is True
    res.setdefault("seconds", round(time.monotonic() - t, 1))
    return res


def main(step):
    if step != "pins" and step not in TESTS:
        print("unknown step", file=sys.stderr)
        return 2
    res = run_step(step)
    f = Path("verification.json")
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        steps = data["steps"] if data.get("schema") == SCHEMA else {}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        steps = {}
    steps[step] = res
    done = [s for s in REQUIRED if isinstance(steps.get(s), dict)]
    failed = [s for s in done if steps[s].get("passed") is not True]
    missing = [s for s in REQUIRED if s not in done]
    adapter_tests = sum(steps[s].get("tests_passed", 0) for s in ADAPTER_PARTS if s in done)
    verified = not failed and not missing and adapter_tests == ADAPTER_TOTAL
    f.write_text(json.dumps({"schema": SCHEMA, "steps": steps, "failed_steps": failed,
                             "missing_steps": missing, "adapter_tests_passed": adapter_tests,
                             "adapter_tests_expected": ADAPTER_TOTAL, "verified": verified},
                            indent=2), encoding="utf-8")
    print(json.dumps({"step": step, **res}))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
