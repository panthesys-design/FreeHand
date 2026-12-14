# SophiaStation recovery snapshot: STATE

**Observed at:** 2026-12-14 15:39:35 -0500 (local clock of SOPHIASTATION; config/log reads ~15:39–15:45)
**Observer:** read-only staging worker. Nothing on the PC was changed, stopped, installed or deleted.
Anything not directly observed is marked **UNVERIFIED**.

## 0. What is in this folder

| Folder | Source on SophiaStation | Files |
|---|---|---|
| `relay-backend/` | `C:\Users\Sophia\Brainworks-Freehand-Relay-Plugin` (excl. `.venv`) | 158 |
| `pe-chat/user-plugins-dir/0.2.1+codex.local-20261001-0930/` | `C:\Users\Sophia\plugins\brainworks-pe-chat` (+ `pe-canonical/`, 4 files) | 14 + 4 = 18 |
| `pe-chat/baileys-brainworks-local/0.2.1+codex.local-20261001-0930/` | `C:\Users\Sophia\.codex\plugins\cache\baileys-brainworks-local\brainworks-pe-chat\0.2.1+codex.local-20261001-0930` (+ `pe-canonical/`) | 14 + 4 = 18 |
| `pe-chat/codex-plugins-dir/0.2.1+codex.local-20261001-0930/` | `C:\Users\Sophia\.codex\plugins\brainworks-pe-chat` (third copy found during search; + `pe-canonical/`) | 15 + 4 = 19 |
| `relay-hosted-0.1.3/` | `C:\Users\Sophia\.codex\plugins\cache\created-by-me-remote\brainworks-freehand-relay\0.1.3` (excl. `__pycache__`) | 9 |
| `relay-candidate-v2/` | `C:\Users\Sophia\Documents\Codex\2026-12-14\objective-determine-why-brainworks-workers-repeatedly\work\candidate\freehand-relay-access-v2` | 8 |
| `brainworks-freehand-relay/` | pre-existing on the branch (0.1.0 snapshot); not touched by this commit | 6 |

Marketplace naming notes:
- No pe-chat `plugin.json` names a marketplace. `user-plugins-dir` is the label requested. Observed: `C:\Users\Sophia\.agents\plugins\marketplace.json` declares marketplace `baileys-brainworks-local` with `brainworks-pe-chat` at source path `./plugins/brainworks-pe-chat` (and `brainworks-freehand-relay` at `./plugins/brainworks-freehand-relay`). That is consistent with `C:\Users\Sophia\plugins\brainworks-pe-chat` being the marketplace source. How Codex resolves that relative path is **UNVERIFIED**.
- `codex-plugins-dir` is a label I picked for `C:\Users\Sophia\.codex\plugins\brainworks-pe-chat`. No marketplace or config entry references this copy. Only `PE_CURRENT.json` points into it, for the canonical file.
- Searched `C:\Users\Sophia\.codex\plugins\cache\*\` for other `brainworks-pe-chat` copies. Only `baileys-brainworks-local\brainworks-pe-chat\0.2.1+codex.local-20261001-0930` exists. `created-by-me-remote\brainworks-pe-mobile` is a different plugin and was not copied.
- All three pe-chat copies have the same manifest version `0.2.1+codex.local-20261001-0930`. They are byte-identical (`diff -r`), with one exception: `codex-plugins-dir` also contains `skills/pe-drive/references/PE_DRIVE_V0_2_17_CANONICAL.md`.

## 1. PE canonical read by the pe-chat hooks

`hooks/common.mjs` is identical in all three copies (sha256 `07b83f66dfefd7281b29a4f6c56cc0288c3980da6c233f5844470fb14ce9b26f`). It reads:
- the pointer `C:/Users/Sophia/Documents/Baileys Brainworks/Architecture/PE_CURRENT.json` (hard-coded default; env `BRAINWORKS_PE_CURRENT` overrides it);
- `pointer.canonical_path` = `C:\Users\Sophia\.codex\plugins\brainworks-pe-chat\skills\pe-drive\references\PE_DRIVE_V0_2_17_CANONICAL.md` (version 0.2.17, sha256 `4641f972…d4d8`, matches `canonical_sha256` in the pointer);
- `pointer.registry_path` = `C:\Users\Sophia\Documents\Baileys Brainworks\Architecture\PE_RULE_REGISTRY_v0_2_17.json`;
- `BRIAN_RULES.json` at the same Architecture folder (not copied: not requested).

All three files are copied into each version folder's `pe-canonical/`, with `ORIGIN.md`.
Observation: `PE_CURRENT.json` was modified 2026-12-14 14:34, and the 0.2.17 canonical 14:37. The active cache copy (`baileys-brainworks-local`) does not ship a 0.2.17 reference file. It reads 0.2.17 from the `.codex\plugins\brainworks-pe-chat` copy through the pointer.
Whether the Codex host sets `BRAINWORKS_PE_*` env overrides: **UNVERIFIED** (they were not set in the observing shell).

pe-chat hook script hashes (same in all three copies):
```
07b83f66dfefd7281b29a4f6c56cc0288c3980da6c233f5844470fb14ce9b26f  hooks/common.mjs
31e47735bd38321766cbbab443f2ee68cecb7272064674bbae904dba9da09196  hooks/post_tool_use.mjs
4af02c56a7dde8b0ac94332a6442d33d964af6ad7e0f4f276e21face9277f5d3  hooks/pre_tool_use.mjs
65be51bdbce209ee0e53402ba83d097aba75522885491864137fcc66c37888b8  hooks/session_start.mjs
e5697ffe5dde03ef694cb8a45f81f83555b316c70d994ca8b65282b46e3e317c  hooks/stop_guard.mjs
6fdf88001ce0521002ec7df19c2bec4843328cb0be00b3549c6c4c19db97bf27  hooks/user_prompt_submit.mjs
219be494c5bdb38a0374597f52831c0f7560e4bef58fbc5faac40a807a76c68b  hooks/hooks.json
```

## 2. `C:\Users\Sophia\.codex\config.toml`: hooks and plugin sections

File sha256 `eaa72ff284b48c482e82446c2bb314ae7ef363fd1a7cc3ebbac36959d99d94d6`, mtime 2026-12-14 15:28, 150 non-empty lines. It is byte-identical to `C:\Brainworks\Freehand-Local-Dedup-20261214\config.original.toml` (`diff` exit 0; the backup manifest's `config_sha` is the same value).
No secret values were present in these sections, so no redaction was needed. Hook `trusted_hash` values are integrity hashes, not credentials.

```toml
[marketplaces.openai-bundled]
source_type = "local"
source = '\\?\C:\Users\Sophia\.codex\.tmp\bundled-marketplaces\openai-bundled'

[marketplaces.openai-primary-runtime]
source_type = "local"
source = '\\?\C:\Users\Sophia\.cache\codex-runtimes\codex-primary-runtime\plugins\openai-primary-runtime'

[plugins."browser@openai-bundled"]
enabled = true
[plugins."unified-computer-use@openai-bundled"]
enabled = true
[plugins."visualize@openai-bundled"]
enabled = true
[plugins."documents@openai-primary-runtime"]
enabled = true
[plugins."pdf@openai-primary-runtime"]
enabled = true
[plugins."spreadsheets@openai-primary-runtime"]
enabled = true
[plugins."presentations@openai-primary-runtime"]
enabled = true
[plugins."template-creator@openai-primary-runtime"]
enabled = true
[plugins."computer-use@openai-bundled"]
enabled = true
[plugins."codex-app-tools@openai-bundled"]
enabled = true
[plugins."brainworks-pe-chat@baileys-brainworks-local"]
enabled = true
[plugins."chrome@openai-bundled"]
enabled = true
[plugins."brainworks-freehand-relay@baileys-brainworks-local"]
enabled = true

[hooks.state.'brainworks-pe-chat@baileys-brainworks-local:hooks/hooks.json:pre_tool_use:0:0']
trusted_hash = "sha256:94aad4e0ec3cc6a39845020405cc3082a5b41a6b7fca92f72e5b25ef17c0314b"
[hooks.state.'brainworks-pe-chat@baileys-brainworks-local:hooks/hooks.json:post_tool_use:0:0']
trusted_hash = "sha256:50852d545016f87514261f2c560b5949fb4da7255f9e7cb92cf11d8e0414676b"
[hooks.state.'brainworks-pe-chat@baileys-brainworks-local:hooks/hooks.json:session_start:0:0']
trusted_hash = "sha256:bb8fdd220afd0e705a2872908180b81c0dfe86be65b55a287d55d2002e45c110"
[hooks.state.'brainworks-pe-chat@baileys-brainworks-local:hooks/hooks.json:user_prompt_submit:0:0']
trusted_hash = "sha256:834c9b6e18dcb2b31315a8170c0c076b6ef74ccd659499a4360ce94c41e75029"
[hooks.state.'brainworks-pe-chat@baileys-brainworks-local:hooks/hooks.json:stop:0:0']
trusted_hash = "sha256:0fc4130f8370c81292982b9360b8d2c5973574861c429fdff2b7d9ace1555be5"
[hooks.state.'C:\Users\Sophia\.codex\config.toml:session_start:0:0']
trusted_hash = "sha256:7e90602cadf9bb84520456cc280cf4a962102c818029e11f0bb139abc0102323"
[hooks.state.'C:\Users\Sophia\.codex\config.toml:subagent_start:0:0']
trusted_hash = "sha256:81d18eb09bcb58645bacd4f035adb2a3b6e61a58a522c0e906b9b566c585924c"

# >>> codebase-memory-mcp SessionStart >>>
[[hooks.SessionStart]]
matcher = "startup|resume|clear|compact"
[[hooks.SessionStart.hooks]]
type = "command"
command = "'C:/Users/Sophia/AppData/Local/Programs/codebase-memory-mcp/codebase-memory-mcp.exe' hook-augment"
command_windows = "& 'C:/Users/Sophia/AppData/Local/Programs/codebase-memory-mcp/codebase-memory-mcp.exe' hook-augment"
timeout = 5
[[hooks.SubagentStart]]
matcher = "*"
[[hooks.SubagentStart.hooks]]
type = "command"
command = "'C:/Users/Sophia/AppData/Local/Programs/codebase-memory-mcp/codebase-memory-mcp.exe' hook-augment"
command_windows = "& 'C:/Users/Sophia/AppData/Local/Programs/codebase-memory-mcp/codebase-memory-mcp.exe' hook-augment"
timeout = 5
# <<< codebase-memory-mcp SessionStart <<<
```
Related, not a plugin section: `[mcp_servers.brainworks_local_runner]` (node `...\brainworks-local-runner\src\index.mjs`, `default_tools_approval_mode = "approve"`). The pe-chat `.mcp.json` declares the same server name.

### Enabled/disabled per config.toml (quoted)
- `brainworks-pe-chat@baileys-brainworks-local`: **enabled**. Quote: `[plugins."brainworks-pe-chat@baileys-brainworks-local"]` / `enabled = true` (lines 47–48)
- `brainworks-freehand-relay@baileys-brainworks-local`: **enabled**. Quote: `[plugins."brainworks-freehand-relay@baileys-brainworks-local"]` / `enabled = true` (lines 53–54). Cache present: `...\cache\baileys-brainworks-local\brainworks-freehand-relay\0.1.0`.
- `brainworks-freehand-relay@created-by-me-remote` (0.1.3 cache): **no entry in config.toml**. Its cache dir exists, but enabled/disabled state for remote ("created-by-me") plugins is **UNVERIFIED**; it may be tracked in app state (`.codex-global-state.sqlite`), which was not read.
- Copies at `C:\Users\Sophia\plugins\brainworks-pe-chat` and `C:\Users\Sophia\.codex\plugins\brainworks-pe-chat`: no config entry (these are source dirs, not plugin ids).
- No `enabled = false` line for any brainworks plugin.

### hooks.json files found under `C:\Users\Sophia\.codex`
1. `C:\Users\Sophia\.codex\plugins\cache\baileys-brainworks-local\brainworks-pe-chat\0.2.1+codex.local-20261001-0930\hooks\hooks.json`
2. `C:\Users\Sophia\.codex\plugins\brainworks-pe-chat\hooks\hooks.json`
   (both identical to the copy in `C:\Users\Sophia\plugins\brainworks-pe-chat\hooks\hooks.json`; sha256 `219be494…c68b`; full contents are in each `pe-chat/*/…/hooks/hooks.json` in this tree). Summary: SessionStart (matcher `startup|resume|clear|compact`) → `node "${PLUGIN_ROOT}/hooks/session_start.mjs"`; UserPromptSubmit → `user_prompt_submit.mjs`; PreToolUse `*` → `pre_tool_use.mjs`; PostToolUse `*` → `post_tool_use.mjs`; Stop → `stop_guard.mjs`.
3. `C:\Users\Sophia\.codex\.tmp\plugins\plugins\figma\hooks.json` (unrelated Figma plugin):
```json
{ "hooks": { "PostToolUse": [ { "matcher": "Write|Edit",
  "hooks": [ { "type": "command", "command": "./scripts/post_write_figma_parity_check.sh" } ] } ] } }
```
No hooks.json in `relay-hosted-0.1.3`, `relay-candidate-v2` or `relay-backend`.
`C:\Users\Sophia\.codex\.hook-trust\` holds 2 small files (Nov 20). Their contents were not read.

## 3. Codex version
- `C:\Program Files\WindowsApps\OpenAI.Codex_26.1212.2500.0_x64__2p2nqsd0c76g0\app\resources\codex.exe --version` → `codex-cli 0.178.0-alpha.5` (source: the app-bundled CLI. This path is the `CODEX_CLI_PATH` in config.toml.)
- Codex desktop app package: `OpenAI.Codex_26.1212.2500.0` (source: install folder name referenced in config.toml `notify`/`node_repl` paths). config.toml also sets `BROWSER_USE_CODEX_APP_VERSION = "26.1212.21740"`.
- `C:\Users\Sophia\.codex\plugins\.plugin-appserver\codex.exe --version` → `codex-cli 0.167.0-alpha.3.2` (plugin app-server copy).
- `codex` is **not on PATH** in the observing Git Bash shell.

## 4. `C:\Brainworks\Freehand-Local-Dedup-20261214`
**Exists.** Top level (created 2026-12-14 15:30):

| Name | Type | Size (bytes) | Modified |
|---|---|---|---|
| `SKILL.candidate.md` | file | 2105 | 2026-12-14 01:59 |
| `backup-manifest.json` | file | 2877 | 2026-12-14 15:30 |
| `cache.original/` | dir | 4581 (6 files) | 2026-12-14 15:30 |
| `config.original.toml` | file | 7615 | 2026-12-14 15:28 |
| `source.original/` | dir | 4581 (6 files) | 2026-12-14 15:30 |

`backup-manifest.json`: host `SOPHIASTATION`, `config_sha` `eaa72ff2…94d6` (= current config.toml), `candidate_sha` `f3e08925…f8ae7`. `source.original` and `cache.original` each hold `.mcp.json, launch.py, mcp.json, plugin.json, .codex-plugin/plugin.json, skills/freehand-relay/SKILL.md`, and the two sets are hash-identical. The manifest does not say which source/cache paths they came from (presumably `C:\Users\Sophia\plugins\brainworks-freehand-relay` and `...\cache\baileys-brainworks-local\brainworks-freehand-relay\0.1.0`; **UNVERIFIED**).

## 5. Codex logs matching `brainworks|hook|skill` (case-insensitive)
Locations checked:
- `C:\Users\Sophia\.codex\log\`: **does not exist**. `C:\Users\Sophia\.codex\*.log`: **none**.
- `C:\Users\Sophia\.codex\logs_2.sqlite` (+ `-wal`/`-shm`): **not read**. I did not open a live SQLite DB that has an active WAL, to avoid touching it. Contents **UNVERIFIED**.
- `%LOCALAPPDATA%\Codex\Logs\**\*.log`: 20 files scanned, 324 matching lines; the last 50 by file mtime/line order are below.
- `%LOCALAPPDATA%\OpenAI`, `%LOCALAPPDATA%\Packages\OpenAI.Codex_2p2nqsd0c76g0`: no .log files modified since 2026-12-13. `%APPDATA%\Codex\web\...\LOG` files are Chromium LevelDB logs and were not scanned.

Redaction applied: bearer/JWT/known key prefixes/key=value secrets/emails/loopback secret paths. **0 substitutions were needed.** Lines over 600 chars are truncated. Format: `source-path:line: text`.

```
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:6639: 2026-12-14T19:02:02.271Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=ready threadId=01a275d7-b627-7f30-94d0-223094157259
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:6724: 2026-12-14T19:10:44.062Z info [host-app-server-manager] Sending server response id=35 method=item/commandExecution/requestApproval response={"decision":{"acceptWithExecpolicyAmendment":{"execpolicy_amendment":["C:\\Users\\Sophia\\.cache\\codex-runtimes\\codex-primary-runtime\\dependencies\\native\\powershell\\pwsh.exe","-Command","$noteDir = 'C:\\Users\\Sophia\\.codex\\memories_v2\\extensions\\ad_hoc\\notes'; New-Item -ItemType Directory -Path $noteDir -Force | Out-Null; Add-Content -LiteralPath (Join-Path $noteDir '2026-12-14-pe-version-correction.md') -Value \"`n## 2026-12-14 PE version corr ...[truncated]
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:6841: 2026-12-14T19:27:03.609Z info [AppServerConnection] response_routed broadcastFallback=false conversationId=null durationMs=162 errorCode=null hadInternalHandler=false hadPending=true method=skills/list originWebcontentsId=null queueWaitMs=0 requestId=skills/list:cff017ec-3457-46a8-a3fd-f8dba6ccdcd1 targetDestroyed=null
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:7037: 2026-12-14T19:40:20.500Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks-vision status=starting threadId=01a27611-fe4e-77c2-8cba-d5588a858c8c
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:7040: 2026-12-14T19:40:20.502Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=starting threadId=01a27611-fe4e-77c2-8cba-d5588a858c8c
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:7043: 2026-12-14T19:40:20.506Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_freehand_relay status=starting threadId=01a27611-fe4e-77c2-8cba-d5588a858c8c
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:7053: 2026-12-14T19:40:20.636Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=ready threadId=01a27611-fe4e-77c2-8cba-d5588a858c8c
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:7071: 2026-12-14T19:40:20.975Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks-vision status=ready threadId=01a27611-fe4e-77c2-8cba-d5588a858c8c
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:7074: 2026-12-14T19:40:22.495Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_freehand_relay status=ready threadId=01a27611-fe4e-77c2-8cba-d5588a858c8c
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:7078: 2026-12-14T19:40:23.401Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=ready threadId=01a27611-fe4e-77c2-8cba-d5588a858c8c
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:7082: 2026-12-14T19:40:23.402Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_freehand_relay status=ready threadId=01a27611-fe4e-77c2-8cba-d5588a858c8c
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-23897051-deec-422d-ba20-d11bf13d9008-24696-t0-i1-000341-0.log:7083: 2026-12-14T19:40:23.402Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks-vision status=ready threadId=01a27611-fe4e-77c2-8cba-d5588a858c8c
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-29340-t0-i1-194215-0.log:356: 2026-12-14T19:49:11.861Z info [electron-message-handler] Skills/list request cwdsCount=0 forceReload=false rendererWebContentsId=1 rendererWindowAppearance=primary rendererWindowFocused=true rendererWindowId=1 rendererWindowVisible=true
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-29340-t0-i1-194215-0.log:357: 2026-12-14T19:49:11.945Z info [electron-message-handler] Skills/list missing short_description count affectedCwdsCount affectedCwdsCount=1 missingShortDescriptionCount=132 rendererWebContentsId=1 rendererWindowAppearance=primary rendererWindowFocused=true rendererWindowId=1 rendererWindowVisible=true
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-29340-t0-i1-194215-0.log:358: 2026-12-14T19:49:11.946Z info [electron-message-handler] Skills/list ok entryCount=1 rendererWebContentsId=1 rendererWindowAppearance=primary rendererWindowFocused=true rendererWindowId=1 rendererWindowVisible=true
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:46: 2026-12-14T19:42:27.821Z info [AppServerConnection] response_routed broadcastFallback=false conversationId=null durationMs=295 errorCode=null hadInternalHandler=false hadPending=true method=skills/list originWebcontentsId=null queueWaitMs=0 requestId=skills/list:785cbee5-1079-4241-82a3-3b4b898e6fe4 targetDestroyed=null
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:98: 2026-12-14T19:42:40.315Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_freehand_relay status=starting threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:101: 2026-12-14T19:42:40.316Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=starting threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:104: 2026-12-14T19:42:40.318Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks-vision status=starting threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:109: 2026-12-14T19:42:40.319Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=ready threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:122: 2026-12-14T19:42:40.545Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks-vision status=ready threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:146: 2026-12-14T19:42:41.735Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_freehand_relay status=ready threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:155: 2026-12-14T19:43:08.040Z info [host-app-server-manager] Reasoning summary item completed itemId=rs_092db1f2a0fe991a016b2046bdf69087d29c569b927cbbbd59 summary=["**Inspecting permission metadata**","**Preparing reversible cache test**","**Testing remote skill loading**"] summaryPartCount=3 threadId=01a275c4-bbf8-7382-b05c-86803882b5fa turnId=01a27614-255b-7af3-afff-3e2ff8e8937a
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:158: 2026-12-14T19:43:16.514Z info [host-app-server-manager] Reasoning summary item completed itemId=rs_092db1f2a0fe991a016b2046c749b887d2b999ebe05169f0b2 summary=["**Preparing local skill test**","**Preparing local manifest test**","**Preparing local manifest backup**"] summaryPartCount=3 threadId=01a275c4-bbf8-7382-b05c-86803882b5fa turnId=01a27614-255b-7af3-afff-3e2ff8e8937a
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:166: 2026-12-14T19:43:50.880Z info [host-app-server-manager] Reasoning summary item completed itemId=rs_092db1f2a0fe991a016b2046e646b887d2856df6c383a00442 summary=["**Reading plugin files first**","**Staging plugin backups first**","**Assessing local skill loading**"] summaryPartCount=3 threadId=01a275c4-bbf8-7382-b05c-86803882b5fa turnId=01a27614-255b-7af3-afff-3e2ff8e8937a
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:185: 2026-12-14T19:43:56.806Z info [host-app-server-manager] Reasoning summary item completed itemId=rs_092db1f2a0fe991a016b2046ef99bc87d2a2ba42e61d0ee710 summary=["**Testing Freehand skill collision**","**Preparing manifest backup**"] summaryPartCount=2 threadId=01a275c4-bbf8-7382-b05c-86803882b5fa turnId=01a27614-255b-7af3-afff-3e2ff8e8937a
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:212: 2026-12-14T19:44:17.077Z info [host-app-server-manager] Sending server response id=0 method=item/permissions/requestApproval response={"permissions":{"fileSystem":{"read":null,"write":["C:\\Users\\Sophia\\Documents\\Codex\\2026-12-14\\okay-we-had-working-brainworks-plugins","C:\\Users\\Sophia\\.codex\\plugins\\cache\\baileys-brainworks-local\\brainworks-freehand-relay\\0.1.0\\.codex-plugin\\plugin.json"],"entries":[{"path":{"type":"path","path":"C:\\Users\\Sophia\\Documents\\Codex\\2026-12-14\\okay-we-had-working-brainworks-plugins"},"access":"write"},{"path":{"type":"path","path":"C:\\Users\\ ...[truncated]
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:213: 2026-12-14T19:44:17.544Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=ready threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:219: 2026-12-14T19:44:17.547Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks-vision status=ready threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:220: 2026-12-14T19:44:17.547Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_freehand_relay status=ready threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:260: 2026-12-14T19:46:22.290Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks-vision status=ready threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:261: 2026-12-14T19:46:22.291Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=ready threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:270: 2026-12-14T19:46:22.293Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_freehand_relay status=ready threadId=01a275c4-bbf8-7382-b05c-86803882b5fa
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:282: 2026-12-14T19:47:09.194Z info [host-app-server-manager] Reasoning summary item completed itemId=rs_092db1f2a0fe991a016b2047aaee8087d2bae53060f2a2867c summary=["**Testing skill delivery**","**Checking plugin release state**","**Assessing republish risk**"] summaryPartCount=3 threadId=01a275c4-bbf8-7382-b05c-86803882b5fa turnId=01a27614-255b-7af3-afff-3e2ff8e8937a
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:284: 2026-12-14T19:47:15.878Z info [host-app-server-manager] Reasoning summary item completed itemId=rs_092db1f2a0fe991a016b2047b43cd087d288868431602a9bb8 summary=["**Skill retrieval remains blocked**","**Checking plugin version mismatch**"] summaryPartCount=2 threadId=01a275c4-bbf8-7382-b05c-86803882b5fa turnId=01a27614-255b-7af3-afff-3e2ff8e8937a
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:319: 2026-12-14T19:49:11.882Z info [AppServerConnection] response_routed broadcastFallback=false conversationId=null durationMs=19 errorCode=null hadInternalHandler=false hadPending=true method=skills/list originWebcontentsId=null queueWaitMs=0 requestId=skills/list:5f06a82a-0a37-4451-aee6-0e6d00208296 targetDestroyed=null
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:332: 2026-12-14T19:50:02.481Z info [host-app-server-manager] Reasoning summary item completed itemId=rs_092db1f2a0fe991a016b20485b207c87d285b8e938cea912bf summary=["**Reviewing the report**","**Checking the skill registration**","**Preparing PE Mobile removal**"] summaryPartCount=3 threadId=01a275c4-bbf8-7382-b05c-86803882b5fa turnId=01a27614-255b-7af3-afff-3e2ff8e8937a
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:343: 2026-12-14T19:50:40.857Z info [host-app-server-manager] Reasoning summary item completed itemId=rs_092db1f2a0fe991a016b204880f5b887d294d77ac8bc55ba02 summary=["**Checking plugin update support**","**Updating release log**","**Tracing skill registration issues**"] summaryPartCount=3 threadId=01a275c4-bbf8-7382-b05c-86803882b5fa turnId=01a27614-255b-7af3-afff-3e2ff8e8937a
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:530: 2026-12-14T20:20:27.132Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=starting threadId=01a275ee-5847-70a3-addc-3be9005da1ac
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:534: 2026-12-14T20:20:27.134Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks-vision status=starting threadId=01a275ee-5847-70a3-addc-3be9005da1ac
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:535: 2026-12-14T20:20:27.135Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_freehand_relay status=starting threadId=01a275ee-5847-70a3-addc-3be9005da1ac
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:549: 2026-12-14T20:20:27.179Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=ready threadId=01a275ee-5847-70a3-addc-3be9005da1ac
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:550: 2026-12-14T20:20:27.305Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks-vision status=ready threadId=01a275ee-5847-70a3-addc-3be9005da1ac
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:553: 2026-12-14T20:20:28.527Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_freehand_relay status=ready threadId=01a275ee-5847-70a3-addc-3be9005da1ac
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:605: 2026-12-14T20:21:16.211Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=starting threadId=01a1be05-4a5b-7860-bce9-3b2033fb6431
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:622: 2026-12-14T20:21:16.327Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=ready threadId=01a1be05-4a5b-7860-bce9-3b2033fb6431
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:652: 2026-12-14T20:21:23.915Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=starting threadId=01a275d7-b627-7f30-94d0-223094157259
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-cb6a4d24-d776-4d45-95a3-352ddc90e708-10384-t0-i1-194218-0.log:667: 2026-12-14T20:21:23.945Z info [AppServerConnection] mcp_server_startup_status_updated error=null failureReason=null hostId=local server=brainworks_local_runner status=ready threadId=01a275d7-b627-7f30-94d0-223094157259
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-d54daf73-dea0-41b3-a1c4-70ed03607902-32268-t0-i1-202831-0.log:37: 2026-12-14T20:28:35.652Z info [AppServerConnection] response_routed broadcastFallback=false conversationId=null durationMs=28 errorCode=null hadInternalHandler=false hadPending=true method=skills/list originWebcontentsId=null queueWaitMs=0 requestId=skills/list:68c3bb2b-edbc-43f8-a951-97ba9a271045 targetDestroyed=null
C:/Users/Sophia/AppData/Local/Codex/Logs\2026\12\14\codex-desktop-d54daf73-dea0-41b3-a1c4-70ed03607902-1992-t0-i1-202829-0.log:107: 2026-12-14T20:28:39.952Z info [BundledPluginsMarketplace] bundled_plugins_runtime_marketplace_written pluginCount=7 pluginNames=["codex-app-tools","browser","unified-computer-use","chrome","computer-use","latex","visualize"] targetMarketplaceRoot=C:\Users\Sophia\.codex\.tmp\bundled-marketplaces\openai-bundled visualizeSkillVariant=proactive
```

## 6. Skipped / redacted

### Excluded (not copied)
| Path | Reason |
|---|---|
| `C:\Users\Sophia\Brainworks-Freehand-Relay-Plugin\.venv\` (whole dir) | virtualenv: excluded by rule |
| `C:\Users\Sophia\.codex\plugins\cache\created-by-me-remote\brainworks-freehand-relay\0.1.3\skills\freehand-relay\references\__pycache__\` (whole dir) | bytecode cache: excluded by rule |

No file matched the credential filename patterns (`*.key, *.pem, .env*, token*, *secret*, auth*.json, credentials*, *.p12, *.pfx, id_rsa*, id_ed25519*`). In particular, `.local-test-token` (read by `relay-backend/client.py`) **does not exist** in the source dir, so it was not copied.
`relay-backend/runs/*/session/src/auth.py` is copied: it is Freehand harness source code that reads credentials, not a credential store.
`relay-backend/brainworks-freehand-relay-0.1.0-portable.zip` is copied. I inspected its 4 entries (launch.py, mcp.json, plugin.json, SKILL.md) and found no secrets.
No filenames needed sanitizing.

### Redactions (value replaced by `REDACTED`; values never recorded)
The per-run relay worker URL secret (`relay_worker.py` generates `secrets.token_hex(24)` and uses it as the path `http://127.0.0.1:<port>/<secret>/v1`) is bearer-equivalent for that loopback endpoint. It was replaced in `127.0.0.1:<port>/REDACTED/v1` form:

| File | Key / location | Count |
|---|---|---|
| `relay-backend/runs/727e6380ce98a00daedd3a4d61912e66/session/config.json` | `base_url` path segment | 1 |
| `relay-backend/runs/727e6380ce98a00daedd3a4d61912e66/session/log/harness.log` | logged base URL | 1 |
| `relay-backend/runs/727e6380ce98a00daedd3a4d61912e66/worker.log` | logged base URL | 1 |
| `relay-backend/runs/9367b045ac516b8ddd1b12ce01ebe234/session/config.json` | `base_url` path segment | 1 |
| `relay-backend/runs/9367b045ac516b8ddd1b12ce01ebe234/session/log/harness.log` | logged base URL | 1 |
| `relay-backend/runs/9367b045ac516b8ddd1b12ce01ebe234/worker.log` | logged base URL | 1 |
| `relay-backend/runs/b9da9993cd4c1906bd5a2297c1820b8f/session/config.json` | `base_url` path segment | 1 |
| `relay-backend/runs/b9da9993cd4c1906bd5a2297c1820b8f/session/log/harness.log` | logged base URL | 1 |
| `relay-backend/runs/b9da9993cd4c1906bd5a2297c1820b8f/worker.log` | logged base URL | 1 |
| `relay-backend/runs/e558b63fd5e17c4111827497279a9fbe/session/config.json` | `base_url` path segment | 1 |
| `relay-backend/runs/e558b63fd5e17c4111827497279a9fbe/session/log/harness.log` | logged base URL | 1 |
| `relay-backend/runs/e558b63fd5e17c4111827497279a9fbe/worker.log` | logged base URL | 1 |

### Scanned but left as-is (not secrets)
- `session_id` / `prompt_cache_key` 32-hex values in `relay-backend/runs/*` (meta.json, bridge requests, traces): run identifiers, not credentials.
- sha256 values in manifests/receipts/registries: integrity hashes.
- Matches for `bearer`, `authorization`, `token`, `api_key`, `secret` in source code (`client.py`, `relay_worker.py`, `runs/*/session/src/*.py`, SKILL.md text, PE canonicals' "authorization" wording): code/prose that reads or names credentials, with no literal values.
- No hits for `sk-…`, `ghp_`, `github_pat_`, `xox?-`, `AKIA…`, `private key`, `password`/`passwd` values, or the email address named in the work order anywhere in the tree.

## 7. Not observed / UNVERIFIED (summary)
- Enabled state of `brainworks-freehand-relay@created-by-me-remote` 0.1.3 (no config.toml entry; app state DB not read).
- Contents of `C:\Users\Sophia\.codex\logs_2.sqlite` and `.codex-global-state.sqlite`.
- Whether the Codex host passes `BRAINWORKS_PE_*` env overrides to the pe-chat hooks.
- Which runtime processes currently have these plugins loaded (no process inspection performed).
- Origin paths of `source.original` / `cache.original` in the dedup backup.
- `.hook-trust` file contents.
