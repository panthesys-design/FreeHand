# Authorized workstation relay — dedicated HTTP port 18769

Desktop91, SophiaStation and Ben have a separate HTTP backend at `%USERPROFILE%\Brainworks-Freehand-Relay-HTTP`. The existing native stdio backend and interpreter remain at `%USERPROFILE%\Brainworks-Freehand-Relay-Plugin`. This separation preserves existing desktop sessions. Port 8769 is legacy; do not stop its listener or use it for new HTTP sessions. Port 18769 is loopback only. Never expose it to a network or read bearer tokens.

## Preflight
Discover actual authorized devices, probe all eligible online candidates, and apply `select_route.py`. Run the new probe using the existing interpreter:

```powershell
Set-Location "$HOME\Brainworks-Freehand-Relay-HTTP"
$py=Join-Path $HOME 'Brainworks-Freehand-Relay-Plugin\.venv\Scripts\python.exe'
$h=(Get-FileHash relay_preflight.py -Algorithm SHA256).Hash.ToLower()
if($h -ne '3d4f4b7e07b7db1d8798bfc3971c6ea9f79991de9dab10074fb8039d4798a669'){throw 'Preflight hash mismatch'}
& $py -B relay_preflight.py
```

Require schema `freehand-preflight-v1`, `port:18769`, `backend_ready:true`, zero active workers across old/new backends, verified recipe inputs and listener `none` or `relay`. Missing, stale or failed probe is unknown. Match recipe hashes and honor machine/asset constraints. Check immediately before start. An unresolved start must be reconciled before any restart. Do not start concurrent stdio and HTTP jobs; there is no atomic cross-process reservation.

## Start only on the selected workstation

If the new listener is `none`, start the dedicated server with an absolute script path; otherwise reuse a verified relay listener. Do not touch unrelated services.

```powershell
Set-Location "$HOME\Brainworks-Freehand-Relay-HTTP"
& "$HOME\Brainworks-Freehand-Relay-Plugin\.venv\Scripts\python.exe" -B "$HOME\Brainworks-Freehand-Relay-HTTP\server.py" --http
```

Expected endpoint: `http://127.0.0.1:18769/mcp`. Server and client hashes at deployment: `c0802d75e64dcc9fda77b8cc09a57051df290ed6e5cd60ceea54be562c7f4719`, `f3928041cccb3928494f6f69c1e2bd8a8e88ad3198529726c4d22b8ad552b47b`. The local client authenticates; do not retrieve the token.

In a separate process:

```powershell
Set-Location "$HOME\Brainworks-Freehand-Relay-HTTP"
$py=Join-Path $HOME 'Brainworks-Freehand-Relay-Plugin\.venv\Scripts\python.exe'
'{}' | & $py -B client.py list_recipes
'{"recipe_id":"runtime-compatibility"}' | & $py -B client.py start_session
```

Use actual IDs. `read_pending_request`, `session_status`, `get_receipt`, `cancel_session` accept `{ "session_id": "actual id" }`. `submit_decision` accepts `{ "session_id": "actual id", "request_id": 1, "kind": "command", "command_id": "verify", "description": "Verify pinned files" }` or `kind:final` with `text` instead of `command_id`. Always provide JSON via stdin. Read each actual result before selecting one approved command ID or truthful final text. Never execute arbitrary shell, guess request IDs or resubmit stale decisions. Retrieve terminal receipt and independently hash output. Runs are under the new HTTP backend `runs/<id>/`, historical receipts remain under the original backend. Stop only a test server you started, after terminal state and zero active jobs. Do not expose a public endpoint.

## Scope and qualification
Runtime-compatibility recipe SHA-256 `a94cefac73738bffd1fb6fc65c52fcce39defd87a855fa1b9be6caf77f3cdd3c`; expected verification artifact `676a4926aac3592e11f928af0b27839e8e9798cf3c375a752f15097085226323`. All three new backend preflights passed at port 18769 on 2026-12-13. Desktop91 also has cluck-neutral-verify. Native stdio is retained unchanged; direct local MCP access depends on the chat surface. General coding, animation and Hearth validators are not yet approved recipes. FreeHand fork PR #2 (Harness²/Taskgate) and PR #3 (domain profiles) are qualification candidates, not deployed by this port migration. Never claim real model, domain or mechanical PE enforcement from compatibility tests. Existing protected inputs and old receipts remain unchanged.
