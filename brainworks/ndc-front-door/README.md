# ndc-front-door

A small reverse proxy that lets a ChatGPT custom MCP connector reach one upstream MCP endpoint (the NDC server on a Windows PC). It does three things:

1. Runs the OAuth 2.1 flow ChatGPT requires (dynamic registration, PKCE S256, owner passphrase at the authorize step). Knowing the URL is not enough.
2. Forwards `POST /mcp` to the upstream, swapping in the upstream bearer token. The client never sees that token.
3. Enforces a tool allowlist by parsing JSON-RPC. `tools/list` is filtered, and a disallowed `tools/call` is refused before the upstream is contacted.

Zero npm dependencies. Node 18 or later. Plain `.mjs`.

It listens on `127.0.0.1` only by default and never opens a public address. See "Going public" below.

## Files

- `front-door.mjs` the program (`init` and `run`)
- `allow-readonly.example.json`, `allow-all.example.json` example tool allowlists. The default allows nothing.
- `state/` created at runtime: `config.json` (passphrase hash), `state.json` (clients, codes and token hashes), `access.log`. Git-ignored. Do not commit it.
- `tests/` `node:test` suite with a mock upstream
- `CHATGPT-CONNECTOR-REQUIREMENTS.md` what ChatGPT requires, with sources

## Initialise

```
node front-door.mjs init --public-url https://<public-address>
```

- Prompts twice for an owner passphrase (at least 12 characters). Only a salted scrypt hash is written, to `state/config.json` with mode 0600. The passphrase is never stored or logged.
- `--public-url` is the address ChatGPT will use (an https origin, no path). It is written into the OAuth metadata, so it must match the public address.
- `--redirect-uri` (repeatable) adds a redirect URI. Only `https://chatgpt.com/...` values are accepted. The default is `https://chatgpt.com/connector_platform_oauth_redirect`. If ChatGPT shows a per-connector URI (`https://chatgpt.com/connector/oauth/<id>`), add that exact value.
- `--force` replaces an existing config, which also resets the passphrase.

## Run

```
FRONT_DOOR_UPSTREAM=http://127.0.0.1:8766/mcp \
FRONT_DOOR_UPSTREAM_TOKEN_FILE=/path/to/upstream-token \
FRONT_DOOR_ALLOWLIST=/path/to/allowlist.json \
node front-door.mjs run
```

Environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `FRONT_DOOR_PORT` | `8780` | listen port (`0` picks a free one and prints it) |
| `FRONT_DOOR_BIND` | `127.0.0.1` | listen address (a warning is printed if not loopback) |
| `FRONT_DOOR_UPSTREAM` | `http://127.0.0.1:8766/mcp` | upstream MCP endpoint |
| `FRONT_DOOR_UPSTREAM_TOKEN_FILE` | required | file holding the upstream bearer token (read on each request) |
| `FRONT_DOOR_ALLOWLIST` | unset = allow nothing | JSON file `{"allowTools": [...]}` |
| `FRONT_DOOR_MAX_BODY` | `1048576` | request body cap in bytes |
| `FRONT_DOOR_RATE_PER_MIN` | `60` | per-connector requests per minute on `/mcp` |
| `FRONT_DOOR_CONFIG`, `FRONT_DOOR_STATE`, `FRONT_DOOR_LOG` | files under `state/` | paths |

### Allowlist

`allowTools` holds exact tool names or patterns, where `*` is the only wildcard. `*__read_file` matches `<machine>__read_file`. Filtering applies to `tools/list`, and `tools/call` is refused (JSON-RPC error `-32001`) for any name not matching. A batch containing one refused call is refused as a whole. Only the MCP methods `initialize`, `ping`, `notifications/initialized`, `notifications/cancelled`, `tools/list` and `tools/call` are forwarded. Anything else gets `-32601`.

## Test

```
node --test brainworks/ndc-front-door/tests/*.test.mjs
```

The tests start the real program as a child process against a mock upstream. They cover auth, PKCE, redirect allowlist, passphrase, rotation, the tool allowlist, limits, the access log and secret leakage.

## Access log

`state/access.log` is JSON lines: `ts`, `client`, `method`, `tool`, `decision` (`allowed` / `refused` / `n/a`), `status`. Arguments, tokens, codes and the passphrase are never written.

## Going public (owner decisions)

The program never opens a public address. Before ChatGPT can reach it, decide:

1. **Which allowlist.** Start from `allow-readonly.example.json`, copy it to a real file, and add only what you need. `allow-all.example.json` gives ChatGPT write and execute tools (`start_process`, `write_file`). Do not use it without reading the upstream tool list.
2. **How the public HTTPS address is provided.** Options include Tailscale Funnel (allowed ports 443, 8443, 10000; it proxies to `http://127.0.0.1` only) or another reverse proxy. Whichever you pick, the address you give `init --public-url` must match it exactly. It is not yet verified that ChatGPT accepts a Funnel address (see `CHATGPT-CONNECTOR-REQUIREMENTS.md`).
3. **Plan.** Per OpenAI's help article, custom MCP connections are described as Business, Enterprise or Edu features. Check your plan before building on this.
4. **Redirect URIs.** After ChatGPT shows the connector's management page, add its exact redirect URI with `--redirect-uri` (re-init with `--force`, or edit `state/config.json` and restart).
