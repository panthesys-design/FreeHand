# COPY_NOTES: relay-http-backend

- Source: `C:\Users\Sophia\Brainworks-Freehand-Relay-HTTP\` (SophiaStation, Windows)
- Copied: 2026-12-14, read-only copy. Nothing was changed at the source.

## Copied (7 source files; structure preserved)
- client.py
- machine.json
- relay_preflight.py
- relay_worker.py
- server.py
- verify_runtime.py
- recipes/runtime-compatibility.json

Also added: `runs/README.md` (marker only, explains the exclusion below).

## Skipped
| Path | Reason |
|---|---|
| `.local-test-token` | Bearer token file (written by server.py at HTTP start). Secret, never copied. |
| `runs/` contents | Runtime session artifacts, excluded by policy. 2 session dirs (`27ae226a...`, `86a1289b...`), 38 files each, 76 files total (pending.json, receipt.json, recipe.json, worker.log, bridge/, session/, work/). |

Not present at the source, so nothing to exclude: `.git`, `.venv`/`venv`, `__pycache__`, `*.pyc`, `node_modules`, `.env`, `*.key`/`*.pem`, `auth*.json`, `credentials*`.

## Redactions
None. A scan for bearer/authorization/token/secret/password/api_key/client_secret/private-key/key prefixes/emails/loopback-secret URLs found only code that names these concepts (for example `client.py` reads `.local-test-token` at runtime; `server.py` generates the token with `secrets.token_urlsafe`). There were no literal secret values. The 64-hex values in `recipes/runtime-compatibility.json` are file hashes, not secrets.
