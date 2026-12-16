# WORKLOG: ndc-front-door

## STATUS
As of 2026-12-16. Work area: brainworks/ndc-front-door/ only. Branch claude/review-agent-harness-repos-c481t3.

DONE
- Job 3b (research): CHATGPT-CONNECTOR-REQUIREMENTS.md, commit 9aa1e73. Sources are OpenAI help and developer pages, and Tailscale docs, all fetched 2026-12-16.
- Job 3c (build): front-door.mjs (zero npm deps, Node 18+), tests/, allow-readonly.example.json, allow-all.example.json, README.md. Commits e18819f, 8b8b2d6, 454a549, 8dd4c02.
- Tests: `node --test brainworks/ndc-front-door/tests/*.test.mjs` -> tests 29, pass 29, fail 0.
- Mutation checks (each control disabled, suite run, original restored byte-identical): auth check -> 5 tests fail; redirect allowlist (authorize side) -> 2 fail; tool allowlist (call and list filter) -> 6 fail.

NOT DONE
- No live test against ChatGPT. Nothing here shows ChatGPT accepts this flow.
- No live test against the real NDC upstream. Tests use a mock upstream only.
- The public HTTPS address is not provided. Nothing is exposed.
- Passphrase echo suppression on a real TTY is untested (tests pipe stdin).
- The registration-side redirect check was not mutated separately (only the authorize-side check was).

UNVERIFIED (details in CHATGPT-CONNECTOR-REQUIREMENTS.md)
- Whether a Tailscale Funnel address is accepted by ChatGPT as a connector endpoint.
- Whether a personal ChatGPT plan can add custom MCP servers (OpenAI help says Business/Enterprise/Edu).
- How ChatGPT calls GET /mcp and whether it uses SSE. The front door answers GET with 405.
- Tool-count, timeout and response-size limits for ChatGPT connectors (not stated in fetched docs).
- Token lifetimes (1 hour access, 30 day rotating refresh) and dynamic client registration were chosen by this build, not taken from OpenAI docs.

OWNER MUST DECIDE OR DO
1. Choose the tool allowlist: start from allow-readonly.example.json. allow-all gives write and execute tools (start_process, write_file).
2. Choose how the public HTTPS address is provided (Funnel or another proxy), then run init with that exact --public-url.
3. Check the ChatGPT plan and workspace permission ("Create plugins with MCPs").
4. Run init yourself to set the passphrase (at least 12 characters). Nothing in this repo contains one.
5. Put the upstream bearer token in a file and point FRONT_DOOR_UPSTREAM_TOKEN_FILE at it. This build does not read NDC's token location.
6. After ChatGPT shows the connector's management page, add its exact redirect URI with --redirect-uri (per-connector form). Only the stable URI is configured by default.
7. Decide whether to proceed with the public exposure at all, given the write-tool risk.

NOTES
- Push output said the repository moved to a new GitHub location. Pushes still succeeded to the configured origin, and ls-remote confirmed the head.
- Trailer conflict: the brief's commit template names one model in Co-Authored-By, while the brief also says no model names in commits or files. I used the template's trailer exactly. Owner should confirm which is wanted; no model names appear in any file.
- The first test run after the harness fix showed 14 failures, all from the missing example files (ENOENT), which 3c.3 then created.

## Checklist
- [x] 0. Create work log and folder
- [x] 3b. Research: OpenAI docs on ChatGPT custom MCP connectors -> CHATGPT-CONNECTOR-REQUIREMENTS.md
  - [x] 3b.1 Find and read official OpenAI docs (record URLs + read date)
  - [x] 3b.2 Find Tailscale Funnel docs (item 6)
  - [x] 3b.3 Write requirements file, sections 1-6, "Minimum the front door must do", "Unverified / conflicting"
  - [x] 3b.4 Commit and push
- [ ] 3c. Build front door (only after 3b committed)
  - [x] 3c.1 Write tests first (tests/*.test.mjs) for auth, redirect, PKCE, allowlist, secrets-in-log, default config
  - [x] 3c.2 Implement front-door.mjs (init, run, OAuth endpoints, proxy, allowlist, logging)
  - [x] 3c.3 Example configs: allow-readonly.example.json, allow-all.example.json; default config allows nothing
  - [x] 3c.4 README.md with "going public" section
  - [x] 3c.5 Run tests, record result line here
  - [x] 3c.6 Mutation checks: auth check, redirect allowlist, tool allowlist (disable -> test fails -> restore)
  - [x] 3c.7 Commit and push
- [ ] FINAL: tick all, write STATUS at top, commit and push

## Log
- Step 0: Repo at /home/user/freehand, branch claude/review-agent-harness-repos-c481t3, clean tree at start (no other uncommitted changes seen). No prior WORKLOG existed. Folder created. Remote origin is github panthesys-design/freehand. Next: commit this log, then 3b.1.
- Step 0 done. Commit bfc2b75 pushed; `git ls-remote` confirms origin head = bfc2b75. Push printed a "repository moved" notice (GitHub redirect) but succeeded. Next: 3b.1 read OpenAI docs.
- Step 3b.1 done. Read OpenAI primary pages 2026-12-16 (URLs listed in CHATGPT-CONNECTOR-REQUIREMENTS.md). Main findings: ChatGPT cannot send custom API keys, so the ChatGPT-facing side needs OAuth 2.1 + PKCE S256 + metadata; custom MCP connections are described as Business/Enterprise/Edu only (personal plans unverified); help page says developer mode is not needed.
- Step 3b.2 done. Tailscale Funnel: ports 443/8443/10000 only; HTTPS + MagicDNS + funnel node attribute; proxy target only http://127.0.0.1. Whether a Funnel URL is accepted for a ChatGPT connector is NOT stated in docs: unverified, needs live test.
- Step 3b.3 done. Wrote CHATGPT-CONNECTOR-REQUIREMENTS.md (sections 1-6, Minimum list, Unverified list). GET /mcp handling not documented by OpenAI (405 idea labelled from memory). Redirect URIs: https://chatgpt.com/connector_platform_oauth_redirect and https://chatgpt.com/connector/oauth/{callback_id}.
- Step 3b.4 committed and pushed (see commit below). Next: 3c.1 write tests first. DESIGN NOTE for 3c: front door must do OAuth itself (DCR via registration_endpoint, PKCE S256, RFC 9207 iss), since static bearer is not accepted by ChatGPT.
- Step 3c.1 done. Wrote tests/harness.mjs (mock upstream, spawns front-door.mjs as child process) and tests/front-door.test.mjs (29 tests). Red run before any code: `node --test brainworks/ndc-front-door/tests/*.test.mjs` -> tests 29, pass 1, fail 28. The 1 pass ("init refuses mismatched passphrase") is vacuous: the program does not exist yet, so it exits nonzero. Next: 3c.2 implement front-door.mjs. Design: OAuth in front door (DCR via /register, PKCE S256, RFC 9207 iss, single-use codes, rotating refresh tokens, tokens stored as sha256 hashes in state.json 0600), scrypt passphrase hash in config.json, allowlist only from FRONT_DOOR_ALLOWLIST (unset = empty).
- Step 3c.2 done (resumed after usage-limit reset). front-door.mjs written: init (scrypt passphrase hash, 0600 config, chatgpt.com-only redirect list, min 12 chars, no overwrite without --force), run (OAuth: /register DCR, /authorize GET form + POST passphrase, PKCE S256, RFC 9207 iss, single-use codes, rotating refresh, tokens stored as sha256 in state.json 0600), /mcp (bearer check, per-token rate limit, body cap, GET->405, method allowlist, tools/call allowlist, batch refused whole, tools/list filtered incl. SSE, upstream bearer from file, fail closed), append-only access log.
- Test fixes: harness mock upstream now calls closeAllConnections() before close (keep-alive sockets hung the run). First run after that: 29 tests, the 14 failures were all missing example files (ENOENT), which are created in 3c.3.
- Test result (3c.2, after examples): `node --test brainworks/ndc-front-door/tests/*.test.mjs` -> tests 29, pass 29, fail 0, duration ~5.2 s.
- Next: commit 3c.2 (front-door.mjs, tests, harness, .gitignore), then 3c.3 commit (example configs). Then 3c.4 README.
- Step 3c.2 and 3c.3 committed: 8b8b2d6 (front-door.mjs, tests, harness, .gitignore) and 454a549 (example allowlists), both pushed.
- Step 3c.4 done. README.md written: init, run, env table, allowlist semantics, test command, access log, "Going public" owner decisions (allowlist, public address method, plan, redirect URIs).
- Next: 3c.5 run tests and record result (already recorded above; re-run at final), then 3c.6 mutation checks.
- Step 3c.5 done. Final run: `node --test brainworks/ndc-front-door/tests/*.test.mjs` -> tests 29, pass 29, fail 0.
- Step 3c.6 done. Mutations (original restored byte-identical after each): auth check -> 5 fail; redirect allowlist (authorize side) -> 2 fail; tool allowlist (call and tools/list filter) -> 6 fail. Registration-side redirect check not separately mutated.
- Step 3c.7 committed (see FINAL commit below).
- FINAL: all steps ticked, STATUS written.
