#!/usr/bin/env bash
# Run as the ordinary WSL user after Ubuntu first-run setup. No sudo, no model calls.
set -euo pipefail
umask 077
test "$(uname -s)" = Linux
if [ "$(id -u)" = 0 ]; then echo 'Use ordinary Linux user, not root.' >&2; exit 2; fi
root="${1:-$HOME/brainworks-harness-lab-20261213}"
if [ -e "$root" ]; then echo 'Existing lab; inspect and reconcile before retry.' >&2; exit 2; fi
command -v git >/dev/null
command -v python3 >/dev/null
python3 -c 'import sys,fcntl; assert (3,12) <= sys.version_info[:2] <= (3,13), sys.version'
mkdir -p "$root"
exec > >(tee "$root/bootstrap.log") 2>&1
echo 'Staging qualification source only; no production deployment or paid inference.'
git clone https://github.com/panthesys-design/FreeHand.git "$root/freehand"
git -C "$root/freehand" checkout --detach fd099b55efcfd6ecf616ee415c53e206ec8a6bfd
git clone https://github.com/google-research/harness2.git "$root/harness2"
git -C "$root/harness2" checkout --detach 6868817518876de8fd170c6a8354daca273b6191
python3 -m venv "$root/venv"
"$root/venv/bin/python" -m pip install -e "$root/freehand[dev]" -e "$root/harness2"
export PATH="$root/venv/bin:$PATH"
# Inherited tests use loopback scripted models. Avoid inherited provider credentials.
unset OPENAI_API_KEY ANTHROPIC_API_KEY GOOGLE_API_KEY GEMINI_API_KEY OPENROUTER_API_KEY GROQ_API_KEY
export FREEHAND_HOME="$root/test-home"
cd "$root/freehand"
git rev-parse HEAD
git -C "$root/harness2" rev-parse HEAD
python -B tests/test_governed_h2_cycle.py -v
python -B tests/test_domain_hooks.py -v
# Require actual native test collection, not an importorskip success.
python -c 'import harness2,freehand,fcntl'
python -m pytest -q tests/test_harness2.py tests/test_taskgate.py tests/test_hardening.py
printf '%s\n' 'POSIX_FAKE_PROVIDER_TESTS_PASS; real-model qualification and relay adapter still outstanding'
