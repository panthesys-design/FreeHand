# ChatGPT custom MCP connector: requirements

Research date: 2026-12-16 (the date in the session environment). Method: web search, then WebFetch of the primary OpenAI and Tailscale pages listed below. Quotes come from the fetched page text, so they are the fetch tool's extraction of the page, not a byte-for-byte copy. Where a fact came only from a search-result snippet, it is labelled "snippet". Where it came from no fetched source, it is labelled "from memory, unverified".

Primary pages read:

- A. OpenAI Help: Connecting custom MCP servers in ChatGPT. https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt (page shows "Updated: 4 days ago", no absolute date)
- B. OpenAI Developers: Build an MCP server. https://developers.openai.com/plugins/build/mcp-server (no date shown)
- C. OpenAI Developers: Authentication. https://developers.openai.com/plugins/build/auth (no date shown)
- D. OpenAI Developers: Remote MCP server review requirements. https://developers.openai.com/plugins/deploy/app-review (no date shown)
- E. OpenAI Developers: Connect and test your plugin. https://developers.openai.com/plugins/deploy/connect-chatgpt (no date shown)
- F. OpenAI Developers: MCP servers (API guide, Responses API). https://developers.openai.com/api/docs/guides/tools-connectors-mcp (no date shown). This page documents the Responses API, not the ChatGPT app UI. Use it only as background.
- G. Tailscale Docs: Tailscale Funnel. https://tailscale.com/docs/features/tailscale-funnel ("Last validated Jan 20, 2026")
- H. Tailscale Docs: tailscale funnel command. https://tailscale.com/docs/reference/tailscale-cli/funnel ("Last validated Jan 26, 2026")

---

## 1. Endpoint

- A: "enter your server's public HTTPS MCP endpoint URL" and "ChatGPT connects to remote MCP servers."
- A: For private or on-premises servers it recommends "use [Secure MCP Tunnel] to connect it to supported OpenAI products without exposing the server to the public internet."
- E: "For a public endpoint, enter the MCP server URL, including the `/mcp` path."
- B: "For public plugin submission, deploy the MCP server at a stable, publicly reachable HTTPS endpoint."
- D: "Your MCP server is hosted on a publicly accessible domain" and "You are not using a local or testing endpoint." (These rules are for submitting a plugin for review. They are not stated as rules for a personal custom connector.)
- B: "Do not use Secure MCP Tunnel alone, a temporary tunnel, or a local endpoint for public submission."
- Ports, self-signed certificates, and tailnet (private) addresses: not mentioned in A, B, D, E, or F.
- Secure MCP Tunnel is an OpenAI-side alternative (needs a `tunnel_id` and a runtime key from platform settings; B and E mention it). Its 600 requests/minute and 10 MiB limits appeared only in a search snippet of an OpenAI page, not in a fetched page. Unverified.

## 2. Transport

- B: "Expose a streamable HTTP endpoint, typically at `/mcp`, then inspect it with" (local testing section).
- B: "Respond at a stable URL, typically ending in `/mcp`." and "Support the MCP streamable HTTP transport."
- SSE for ChatGPT connectors: not mentioned in A through E.
- F (Responses API, not the ChatGPT UI): "The Responses API works with remote MCP servers that support either the Streamable HTTP or the HTTP/SSE transport protocols."
- Stateless mode: appears only in B's code samples (`stateless_http=True`, `Stateless: true`). Not explained in prose.
- GET and POST handling: not discussed in prose in any fetched page.
- From memory, unverified: the MCP streamable HTTP spec lets a server answer GET on the MCP path with 405 Method Not Allowed when it offers no server-initiated SSE stream. Confirm against the MCP spec before relying on it.
- POST-only stateless `/mcp`: not ruled out by any fetched page, but not explicitly endorsed either. Unverified against a live ChatGPT client.

## 3. Authentication

Options:

- A: "Configure authentication for your server" and "Pick the authentication mechanism, if applicable." No option list is given.
- C: "For an authenticated MCP server, you are expected to implement an OAuth 2.1 flow that conforms to the" MCP authorization spec.
- C: "Many plugin MCP servers can operate in a read-only, anonymous mode."
- C: ChatGPT cannot "present custom API keys or customer-provided mTLS certificates."
- **Consequence: a static bearer token cannot be used as the ChatGPT-facing credential.** The static token described in the brief is only for the upstream NDC leg, which is not visible to ChatGPT.

PKCE and metadata:

- C: "MCP servers are unsupported when their authorization server metadata omits this field or does not advertise `S256`." The field is `code_challenge_methods_supported`, which "must include `S256`."
- C: Protected resource metadata: "You need an HTTPS endpoint such as `GET https://your-mcp.example.com/.well-known/oauth-protected-resource`." It may instead be advertised in a `WWW-Authenticate` header.
- C: On an unauthenticated request, "respond with `401 Unauthorized` and a `WWW-Authenticate` header that points back to your protected-resource metadata."
- C: Authorization server metadata at `https://auth.yourcompany.com/.well-known/oauth-authorization-server` (OAuth 2.0) or `.../.well-known/openid-configuration` (OpenID Connect).
- C: Dynamic client registration: "DCR is still supported. If you include `registration_endpoint`, ChatGPT can register dynamically." ChatGPT registers "once per MCP server connection" and reuses the client.
- C: Client ID Metadata Documents (CIMD) are "the preferred client registration method when your authorization server supports it and the plugin builder chooses it." CIMD client IDs are `https://chatgpt.com/oauth/client.json` and `https://chatgpt.com/oauth/{callback_id}/client.json`.
- C: RFC 9207 issuer parameter: "Set `authorization_response_iss_parameter_supported: true`" and "Return `iss` in every successful and error authorization response." The value "must exactly match the metadata `issuer`."

Redirect URIs (C):

- Stable: `https://chatgpt.com/connector_platform_oauth_redirect`
- Per callback ID: `https://chatgpt.com/connector/oauth/{callback_id}`
- C says the production redirect URI "shown in the MCP server's management page" should be copied into the allowlist. The `{callback_id}` value is issued per connector and is not shown in any fetched page.

Refresh and lifetimes:

- C: "Plan for token revocation, refresh, and scope changes." "Access and refresh tokens can still expire or rotate normally."
- C: No token lifetime is specified.
- A: "the standard way to request a refresh token is to include the **offline_access** scope" (OpenID Connect providers). Without it, "users may need to reauthenticate."

## 4. Tools

- A: "Start a chat and select one or more apps for a single message." Chat mode is the general use case.
- A: "Deep research can use custom apps, but for read/fetch actions only - not for write actions."
- A: "Company knowledge supports custom MCP servers with fetch/search access."
- B: "Company knowledge can use read-only tools from your MCP server." And "implement the standard `search` and `fetch` tool input schemas" (this is the company-knowledge path).
- Search snippet of an OpenAI page (not fetched): search and fetch are the two read-only tools needed for deep research and company knowledge.
- Write tools in regular chat: the fetched pages do not say they are forbidden. A says write actions are allowed but gated: "For write or modify actions, ChatGPT may ask for confirmation based on app permissions and the action's context." "Some especially risky actions may be blocked instead of being presented for approval."
- Developer mode: A says "You don't need to turn on Developer Mode first." E does not mention developer mode. The tool-availability rules by developer mode are therefore not documented on these pages.
- Annotations: B says `readOnlyHint: true` "only when the tool cannot change state"; `destructiveHint: true` "when a tool can cause irreversible or difficult to reverse outcomes"; `openWorldHint: true` "when a tool accesses the public internet or open-ended external entities." "Annotations help ChatGPT and Codex choose appropriate confirmation and safety behavior." D says each tool must set these accurately.
- Each tool needs "An action-oriented name and human-readable title," an explicit input schema, and an output schema when it returns structured data (B).
- Plan and workspace: A says "Custom MCP server connections and full MCP support are available for ChatGPT Business and Enterprise/Edu customers on ChatGPT web." The permission is "Create plugins with MCPs." Mobile: "No - web only." E says "Account and workspace policies apply to adding and using custom MCP servers."
- **Plan gate: a personal (non-Business, non-Enterprise) ChatGPT account may not be able to add a custom MCP server at all, according to A. Unverified for other plans, because A was not checked against each plan's page.**
- Adding in the UI (E): "Select the plus button, then **Add custom MCP server**," then "Enter a user-facing name and description," then "Select **Create as a plugin**."

## 5. Limits

- Timeouts: not stated in A through F. B says only "Apply timeouts and rate limits to expensive or externally visible tools," with no values.
- Response size: not stated in any fetched page.
- Tool count: not stated. F says "Some MCP servers can have dozens of tools, and exposing many tools to the model can result in high cost and latency." This is about the API, not the ChatGPT UI.
- Approval prompts for write actions: see section 4 (A). The exact prompt UI is not described in E.
- Secure MCP Tunnel limits (600 requests per minute, 10 MiB per request or response): search snippet only, unverified.

## 6. Tailscale Funnel (candidate for the public HTTPS address)

From G and H, fetched:

- Allowed public ports: "Funnel can only listen on ports `443`, `8443`, and `10000`." (G, H)
- HTTPS: "Funnel only works over TLS-encrypted connections." It needs "HTTPS enabled and valid HTTPS certificates for your tailnet." Enabling Funnel from the CLI creates certificates automatically (G).
- Prerequisites: "MagicDNS enabled for your tailnet." and "A funnel node attribute in your tailnet policy file." By default the attribute grants Funnel to `autogroup:member` (G).
- Command: "tailscale funnel --https=<port> <target> [off]" (H). A port number is a valid target, e.g. `3000`, and so is a partial URL such as `localhost:3000` (H).
- Proxy target: "Note that only `http://127.0.0.1` is currently supported for proxies." (H). So the upstream must be reached through the loopback address.
- Background: `--bg` runs it as a background process. Without it, "you must restart Funnel manually to resume sharing" after a reboot (H).
- Off: add `off` to the same command (H).
- Bandwidth: "Traffic sent over a Funnel is subject to non-configurable bandwidth limits." No numbers given (G).
- Tailnet-only alternative: "use Tailscale Serve instead" (G). The same port cannot be both Serve and Funnel at once (G).
- Funnel is public. Anyone with the URL can reach it. The owner is responsible for the auth layer (the front door).
- Whether a Funnel address satisfies ChatGPT's requirement for a "public HTTPS MCP endpoint" is not stated by any fetched page. Unverified; to be tested live.

---

## Minimum the front door must do

Derived strictly from the quotes above.

- Be reachable at a public HTTPS URL ending in `/mcp` (E, A). Public exposure is provided outside the front door, e.g. Funnel (G, H). Unverified that Funnel works for ChatGPT.
- Support the streamable HTTP transport on that path (B).
- Implement an OAuth 2.1 authorization code flow with PKCE and advertise `S256` in `code_challenge_methods_supported` (C).
- Serve protected resource metadata at `/.well-known/oauth-protected-resource`, or name it in a `WWW-Authenticate` header on 401 (C).
- Serve authorization server metadata at `/.well-known/oauth-authorization-server` (or `openid-configuration`) (C).
- If using dynamic client registration: publish `registration_endpoint` in that metadata (C).
- Set `authorization_response_iss_parameter_supported: true` and return `iss` equal to `issuer` in every authorization response, success or error (C).
- Accept redirect URIs `https://chatgpt.com/connector_platform_oauth_redirect` and `https://chatgpt.com/connector/oauth/{callback_id}` (C). Only the owner's configured URIs should be allowed.
- Support refresh and revocation (C). Requesting refresh tokens uses the `offline_access` scope where OpenID Connect is used (A).
- Not rely on a static API key as the ChatGPT credential, since ChatGPT cannot send one (C).
- Set `readOnlyHint`, `destructiveHint`, and `openWorldHint` accurately on every exposed tool (B, D).
- Apply timeouts and rate limits to expensive or externally visible tools (B).
- For deep research or company knowledge: implement `search` and `fetch` with the standard schemas (B). Not required for chat mode (A).
- Expect that the owner's account plan must allow custom MCP servers (A). Verify before building further.

## Unverified / conflicting

- **Plan requirement (A) vs. the goal of an "ordinary ChatGPT chat"**: A says Business and Enterprise/Edu only. Personal plans were not checked. Unverified.
- **Static token**: C says ChatGPT cannot present custom API keys. A community post (search snippet only) reported that developer mode accepted only OAuth or no auth. Not confirmed by fetched pages.
- **GET /mcp**: no fetched page says how ChatGPT calls GET. The 405 answer in section 2 is from memory, unverified.
- **SSE**: F says the Responses API accepts HTTP/SSE. Nothing fetched says whether ChatGPT connectors accept SSE. The brief's server is POST-only, so SSE is not needed if ChatGPT accepts streamable HTTP. Unverified.
- **Redirect URI form**: C gives two forms, the stable one and a per-callback-ID one. The `{callback_id}` value is issued per connector and was not found in any fetched page.
- **Public HTTPS address**: docs require a "publicly accessible" endpoint (B, D) and say a Secure MCP Tunnel does not satisfy public submission (B). Whether a Funnel URL is accepted for a personal connector is not stated. Unverified; needs a live test.
- **Tool count, timeouts, response size, developer-mode tool rules**: not documented in any fetched page. Unverified.
- **Tunnel limits (600 requests/minute, 10 MiB)**: search snippet only. Unverified.
- **Dates**: A says "Updated: 4 days ago" without an absolute date. B through E show no date. The rest of this file relies on the page text as fetched on 2026-12-16.
- **Scope of the research**: the Apps SDK auth and MCP-server pages were reached through search snippets, and the redirect-URI details come from one fetched page (C). A second independent source for the redirect URIs was not found.
