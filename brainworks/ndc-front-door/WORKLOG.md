# WORKLOG: ndc-front-door

## STATUS
(Written at the final step. Until then: in progress.)

## Checklist
- [ ] 0. Create work log and folder (this step)
- [ ] 3b. Research: OpenAI docs on ChatGPT custom MCP connectors -> CHATGPT-CONNECTOR-REQUIREMENTS.md
  - [ ] 3b.1 Find and read official OpenAI docs (record URLs + read date)
  - [ ] 3b.2 Find Tailscale Funnel docs (item 6)
  - [ ] 3b.3 Write requirements file, sections 1-6, "Minimum the front door must do", "Unverified / conflicting"
  - [ ] 3b.4 Commit and push
- [ ] 3c. Build front door (only after 3b committed)
  - [ ] 3c.1 Write tests first (tests/*.test.mjs) for auth, redirect, PKCE, allowlist, secrets-in-log, default config
  - [ ] 3c.2 Implement front-door.mjs (init, run, OAuth endpoints, proxy, allowlist, logging)
  - [ ] 3c.3 Example configs: allow-readonly.example.json, allow-all.example.json; default config allows nothing
  - [ ] 3c.4 README.md with "going public" section
  - [ ] 3c.5 Run tests, record result line here
  - [ ] 3c.6 Mutation checks: auth check, redirect allowlist, tool allowlist (disable -> test fails -> restore)
  - [ ] 3c.7 Commit and push
- [ ] FINAL: tick all, write STATUS at top, commit and push

## Log
- Step 0: Repo at /home/user/freehand, branch claude/review-agent-harness-repos-c481t3, clean tree at start (no other uncommitted changes seen). No prior WORKLOG existed. Folder created. Remote origin is github panthesys-design/freehand. Next: commit this log, then 3b.1.
