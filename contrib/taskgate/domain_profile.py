"""Owner-side domain policy installer. No provider calls or implicit deployment."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

REQUIRED = {
    "coding": {"skill_usage", "unit", "regression"},
    "animation": {"skill_usage", "joint_geometry", "vision_review", "export"},
    "hearth": {"skill_usage", "source_identity", "diagram_vision", "qa", "safety_review"},
}

def init_args(manifest: dict, base: Path) -> list[str]:
    domain = manifest.get("domain")
    if domain not in REQUIRED:
        raise ValueError("unknown domain")
    checks = manifest.get("checks")
    if not isinstance(checks, dict) or set(checks) != REQUIRED[domain]:
        raise ValueError("required check names: " + ", ".join(sorted(REQUIRED[domain])))
    if any(not isinstance(c, str) or not c.strip() for c in checks.values()):
        raise ValueError("owner must supply every check command")
    doctrine = manifest.get("doctrine")
    if not isinstance(doctrine, dict) or set(doctrine) != {"pe", "code_aid", "domain_skill"}:
        raise ValueError("PE, Code Aid, and domain skill files are required")
    paths = [(base / p).resolve(strict=True) for p in doctrine.values()]
    if len(set(paths)) != 3 or any(not p.is_file() for p in paths):
        raise ValueError("three distinct doctrine files required")
    protected = manifest.get("protect")
    if not isinstance(protected, list) or not protected or any(
        not isinstance(p, str) or not p.strip() or Path(p).is_absolute() or ".." in Path(p).parts
        for p in protected
    ):
        raise ValueError("owner must specify project-relative protected paths")
    args = [sys.executable, str(Path(__file__).with_name("taskgate.py")), "init"]
    for name, command in sorted(checks.items()):
        args += ["--check", f"{name}={command}"]
    for p in paths:
        args += ["--doctrine", str(p)]
    for p in protected:
        args += ["--protect", p]
    return args

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--apply", action="store_true", help="install only into fresh, isolated homes")
    ns = parser.parse_args()
    manifest = json.loads(ns.manifest.read_text(encoding="utf-8"))
    args = init_args(manifest, ns.manifest.resolve().parent)
    if not ns.apply:
        print(json.dumps({"domain": manifest["domain"], "required_checks": sorted(manifest["checks"]),
                          "status": "validated_not_installed"}))
        return 0
    homes = [os.environ.get(k) for k in ("FREEHAND_HOME", "TASKGATE_HOME", "TASKGATE_STATE")]
    if any(not h for h in homes):
        raise ValueError("explicit FREEHAND_HOME, TASKGATE_HOME and TASKGATE_STATE required")
    roots = [Path(h).resolve() for h in homes]
    if len(set(roots)) != 3 or any(p.exists() for p in roots):
        raise ValueError("use three distinct, fresh directories; existing installations are not overwritten")
    return subprocess.run(args, check=False).returncode

if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError) as exc:
        print(f"domain profile: {exc}", file=sys.stderr)
        sys.exit(2)
