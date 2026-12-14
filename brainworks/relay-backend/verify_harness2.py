import json, os, subprocess, sys, time
from pathlib import Path

LAB = "/home/bbw-worker/brainworks-harness-lab-20261213"
PINS = {"freehand": "afb971daa798b10c788a401cb6f844eb437d44e1",
        "harness2": "6868817518876de8fd170c6a8354daca273b6191"}
TESTS = {"governed": "test_governed_h2_cycle.py",
         "followthrough": "test_followthrough_h2.py",
         "adapter": "test_harness2.py"}
REQUIRED = ("pins", "governed", "followthrough")
SCHEMA = "harness2-guarded-check-v1"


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
    r = wsl(LAB + "/freehand", [LAB + "/venv/bin/python", "-m", "pytest",
                                "tests/" + TESTS[step], "-q", "-p", "no:cacheprovider"])
    lines = [x for x in r.stdout.splitlines() if x.strip()]
    return {"passed": r.returncode == 0, "exit_code": r.returncode,
            "summary": lines[-1].strip() if lines else "",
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
    verified = all(isinstance(steps.get(s), dict) and steps[s].get("passed") is True for s in REQUIRED)
    f.write_text(json.dumps({"schema": SCHEMA, "steps": steps, "verified": verified}, indent=2), encoding="utf-8")
    print(json.dumps({"step": step, **res}))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
