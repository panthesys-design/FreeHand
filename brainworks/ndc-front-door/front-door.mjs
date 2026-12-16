#!/usr/bin/env node
// front-door.mjs: OAuth-protected reverse proxy in front of one MCP endpoint.
//
//   node front-door.mjs init --public-url <https-origin> [--redirect-uri <uri>]... [--force]
//   node front-door.mjs run
//
// ChatGPT talks to this process (through a public HTTPS address added by the owner).
// This process talks to the upstream MCP server with the upstream bearer token.
// Zero npm dependencies. Node >= 18.
import http from 'node:http';
import https from 'node:https';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const env = process.env;
const CONFIG_FILE = env.FRONT_DOOR_CONFIG || path.join(HERE, 'state', 'config.json');
const STATE_FILE = env.FRONT_DOOR_STATE || path.join(HERE, 'state', 'state.json');
const LOG_FILE = env.FRONT_DOOR_LOG || path.join(HERE, 'state', 'access.log');
const UPSTREAM = env.FRONT_DOOR_UPSTREAM || 'http://127.0.0.1:8766/mcp';
const UPSTREAM_TOKEN_FILE = env.FRONT_DOOR_UPSTREAM_TOKEN_FILE || '';
const ALLOWLIST_FILE = env.FRONT_DOOR_ALLOWLIST || ''; // unset = allow nothing
const MAX_BODY = Number(env.FRONT_DOOR_MAX_BODY || 1048576);
const RATE_PER_MIN = Number(env.FRONT_DOOR_RATE_PER_MIN || 60);
const UPSTREAM_TIMEOUT_MS = Number(env.FRONT_DOOR_UPSTREAM_TIMEOUT_MS || 60000);
const ACCESS_TTL_S = 3600;
const REFRESH_TTL_S = 30 * 86400;
const CODE_TTL_S = 60;
const MAX_CLIENTS = 100;
const MIN_PASSPHRASE = 12;
const CHATGPT_REDIRECT_PREFIX = 'https://chatgpt.com/';
const DEFAULT_REDIRECTS = ['https://chatgpt.com/connector_platform_oauth_redirect'];
const SCRYPT = { N: 16384, r: 8, p: 1, keylen: 32 };
const ERR_REFUSED = -32001;
const ERR_METHOD = -32601;
const ERR_PARSE = -32700;
const ALLOWED_MCP_METHODS = new Set([
  'initialize', 'ping', 'notifications/initialized', 'notifications/cancelled', 'tools/list', 'tools/call',
]);
const HOP_BY_HOP = new Set(['connection', 'keep-alive', 'transfer-encoding', 'upgrade', 'proxy-connection', 'te', 'trailer']);

// ---------- small helpers ----------
const rand = (n = 32) => crypto.randomBytes(n).toString('base64url');
const sha = (s) => crypto.createHash('sha256').update(String(s)).digest('hex');
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const fail = (msg) => { process.stderr.write(`[front-door] ${msg}\n`); process.exit(1); };
const isLoopbackHost = (h) => h === '127.0.0.1' || h === 'localhost' || h === '::1' || h === '[::1]';

// ---------- append-only access log: never arguments, tokens, codes or passphrases ----------
function audit({ client = '-', method = '-', tool = '-', decision = 'n/a', status }) {
  const line = JSON.stringify({
    ts: new Date().toISOString(),
    client: String(client).slice(0, 64),
    method: String(method).slice(0, 64),
    tool: String(tool).slice(0, 200),
    decision,
    status,
  }) + '\n';
  try {
    fs.mkdirSync(path.dirname(LOG_FILE), { recursive: true, mode: 0o700 });
    fs.appendFileSync(LOG_FILE, line, { mode: 0o600 });
  } catch {
    process.stderr.write('[front-door] could not write access log\n');
  }
}

// ---------- files ----------
function writeFileAtomic(file, text) {
  fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
  const tmp = `${file}.tmp-${process.pid}-${rand(6)}`;
  fs.writeFileSync(tmp, text, { mode: 0o600 });
  fs.renameSync(tmp, file);
}

function loadConfig() {
  if (!fs.existsSync(CONFIG_FILE)) fail(`no config at ${CONFIG_FILE}; run: node front-door.mjs init --public-url <https-origin>`);
  return JSON.parse(fs.readFileSync(CONFIG_FILE, 'utf8'));
}

// state.json: { clients: {id: {...}}, codes: {sha256(code): {...}}, tokens: {sha256(token): {kind, client_id, expires_at}} }
// Only hashes of codes and tokens are stored. Read from disk on every use.
function loadState() {
  if (!fs.existsSync(STATE_FILE)) return { clients: {}, codes: {}, tokens: {} };
  const s = JSON.parse(fs.readFileSync(STATE_FILE, 'utf8'));
  s.clients ||= {};
  s.codes ||= {};
  s.tokens ||= {};
  return s;
}

function saveState(s) {
  const now = Date.now();
  for (const k of Object.keys(s.codes)) if (s.codes[k].expires_at < now) delete s.codes[k];
  for (const k of Object.keys(s.tokens)) if (s.tokens[k].expires_at < now) delete s.tokens[k];
  writeFileAtomic(STATE_FILE, JSON.stringify(s));
}

function readUpstreamToken() {
  try {
    return fs.readFileSync(UPSTREAM_TOKEN_FILE, 'utf8').trim() || null;
  } catch {
    return null;
  }
}

// ---------- passphrase ----------
function hashPassphrase(pass, salt = crypto.randomBytes(16)) {
  const hash = crypto.scryptSync(pass, salt, SCRYPT.keylen, { N: SCRYPT.N, r: SCRYPT.r, p: SCRYPT.p });
  return { alg: 'scrypt', N: SCRYPT.N, r: SCRYPT.r, p: SCRYPT.p, keylen: SCRYPT.keylen, salt: salt.toString('base64'), hash: hash.toString('base64') };
}

function checkPassphrase(pass, owner) {
  const got = crypto.scryptSync(pass, Buffer.from(owner.salt, 'base64'), owner.keylen, { N: owner.N, r: owner.r, p: owner.p });
  const want = Buffer.from(owner.hash, 'base64');
  return got.length === want.length && crypto.timingSafeEqual(got, want);
}

// ---------- PKCE ----------
function pkceOk(verifier, challenge) {
  if (typeof verifier !== 'string' || verifier.length < 43 || verifier.length > 128) return false;
  const computed = Buffer.from(crypto.createHash('sha256').update(verifier).digest('base64url'));
  const want = Buffer.from(String(challenge));
  return computed.length === want.length && crypto.timingSafeEqual(computed, want);
}

// ---------- tool allowlist ----------
function loadAllowlist() {
  if (!ALLOWLIST_FILE) return []; // default: nothing is allowed
  const j = JSON.parse(fs.readFileSync(ALLOWLIST_FILE, 'utf8'));
  if (!Array.isArray(j.allowTools) || !j.allowTools.every((s) => typeof s === 'string')) {
    throw new Error('allowlist must be {"allowTools": ["name", "*__name", ...]}');
  }
  // Only '*' is a wildcard. Everything else is literal.
  return j.allowTools.map((p) => new RegExp('^' + p.split('*').map((x) => x.replace(/[.+?^${}()|[\]\\]/g, '\\$&')).join('.*') + '$'));
}

const isAllowed = (name, allow) => typeof name === 'string' && name.length > 0 && allow.some((re) => re.test(name));

function classify(m, allow) {
  const method = typeof m.method === 'string' ? m.method : '-';
  if (method === 'tools/call') {
    const name = m.params && typeof m.params === 'object' ? m.params.name : undefined;
    return { method, tool: typeof name === 'string' ? name : '-', decision: isAllowed(name, allow) ? 'allowed' : 'refused' };
  }
  return { method, tool: '-', decision: ALLOWED_MCP_METHODS.has(method) ? 'allowed' : 'refused' };
}

// Remove tools that are not allowed from any tools/list result in a JSON or SSE body.
// Throws on anything it cannot parse; the caller then fails closed.
function filterToolsList(buf, contentType, allow) {
  const keep = (obj) => {
    if (obj && typeof obj === 'object' && obj.result && Array.isArray(obj.result.tools)) {
      obj.result.tools = obj.result.tools.filter((t) => t && isAllowed(t.name, allow));
    }
    return obj;
  };
  const text = buf.toString('utf8');
  if (/text\/event-stream/i.test(contentType)) {
    const events = text.split(/\r?\n\r?\n/).map((ev) => ev.split(/\r?\n/).map((line) => {
      if (!line.startsWith('data:')) return line;
      const parsed = JSON.parse(line.slice(5).replace(/^ /, ''));
      return 'data: ' + JSON.stringify(keep(parsed));
    }).join('\n'));
    return Buffer.from(events.join('\n\n'));
  }
  const parsed = JSON.parse(text);
  return Buffer.from(JSON.stringify(Array.isArray(parsed) ? parsed.map(keep) : keep(parsed)));
}

// ---------- rate limit and passphrase throttle (in memory) ----------
const rateBuckets = new Map();
function allowRate(key) {
  const now = Date.now();
  const b = rateBuckets.get(key);
  if (!b || now - b.start >= 60000) { rateBuckets.set(key, { start: now, count: 1 }); return true; }
  if (b.count >= RATE_PER_MIN) return false;
  b.count++;
  return true;
}

const authFailures = [];
function passphraseThrottled() {
  const now = Date.now();
  while (authFailures.length && now - authFailures[0] > 600000) authFailures.shift();
  return authFailures.length >= 5;
}

// ---------- HTTP helpers ----------
function sendJson(res, status, obj, headers = {}) {
  res.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store', ...headers });
  res.end(JSON.stringify(obj));
}

function sendHtml(res, status, title, body) {
  res.writeHead(status, {
    'content-type': 'text/html; charset=utf-8',
    'cache-control': 'no-store',
    'content-security-policy': "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'",
  });
  res.end(`<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(title)}</title>` +
    `<style>body{font:16px system-ui,sans-serif;max-width:28rem;margin:2rem auto;padding:0 1rem}input,button{font:inherit;padding:.5rem;width:100%;box-sizing:border-box;margin:.25rem 0}.err{color:#a00}</style>` +
    `<h1>${esc(title)}</h1>${body}`);
}

function readBody(req, max) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (c) => {
      size += c.length;
      if (size > max) {
        const e = new Error('body too large');
        e.status = 413;
        reject(e);
        req.pause();
        return;
      }
      chunks.push(c);
    });
    req.on('end', () => resolve(Buffer.concat(chunks)));
    req.on('error', reject);
  });
}

async function readForm(req) {
  const buf = await readBody(req, 16384);
  return Object.fromEntries(new URLSearchParams(buf.toString('utf8')));
}

// ---------- metadata ----------
function protectedResource(cfg) {
  return {
    resource: `${cfg.publicUrl}/mcp`,
    authorization_servers: [cfg.publicUrl],
    bearer_methods_supported: ['header'],
  };
}

function authServerMetadata(cfg) {
  return {
    issuer: cfg.publicUrl,
    authorization_endpoint: `${cfg.publicUrl}/authorize`,
    token_endpoint: `${cfg.publicUrl}/token`,
    registration_endpoint: `${cfg.publicUrl}/register`,
    response_types_supported: ['code'],
    grant_types_supported: ['authorization_code', 'refresh_token'],
    code_challenge_methods_supported: ['S256'],
    token_endpoint_auth_methods_supported: ['none'],
    authorization_response_iss_parameter_supported: true,
  };
}

// ---------- OAuth endpoints ----------
async function registerClient(req, res, cfg) {
  let body;
  try {
    body = JSON.parse((await readBody(req, 16384)).toString('utf8'));
  } catch (e) {
    if (e.status === 413) return sendJson(res, 413, { error: 'invalid_client_metadata' }, { connection: 'close' });
    return sendJson(res, 400, { error: 'invalid_client_metadata' });
  }
  const uris = body && body.redirect_uris;
  if (!Array.isArray(uris) || uris.length === 0 || !uris.every((u) => typeof u === 'string' && cfg.redirectUris.includes(u))) {
    return sendJson(res, 400, { error: 'invalid_redirect_uri', error_description: 'redirect_uris must all be on the configured list' });
  }
  if (body.token_endpoint_auth_method && body.token_endpoint_auth_method !== 'none') {
    return sendJson(res, 400, { error: 'invalid_client_metadata', error_description: 'only token_endpoint_auth_method none (PKCE) is supported' });
  }
  const st = loadState();
  if (Object.keys(st.clients).length >= MAX_CLIENTS) return sendJson(res, 403, { error: 'registration_limit' });
  const clientId = 'fd_' + rand(16);
  const clientName = String(body.client_name || 'connector').slice(0, 80);
  st.clients[clientId] = { name: clientName, redirect_uris: uris, created_at: Date.now() };
  saveState(st);
  audit({ client: clientId, method: 'POST /register', status: 201 });
  return sendJson(res, 201, {
    client_id: clientId,
    client_id_issued_at: Math.floor(Date.now() / 1000),
    client_name: clientName,
    redirect_uris: uris,
    token_endpoint_auth_method: 'none',
    grant_types: ['authorization_code', 'refresh_token'],
    response_types: ['code'],
  });
}

// Validates an authorize request. Returns { error } or { client }.
// A bad redirect_uri never gets a redirect: the error is shown on the page.
function validateAuthRequest(p, cfg, st) {
  const client = st.clients[p.client_id];
  if (!client) return { error: 'Unknown connector.' };
  if (!cfg.redirectUris.includes(p.redirect_uri) || !client.redirect_uris.includes(p.redirect_uri)) {
    return { error: 'The redirect address is not allowed for this connector.' };
  }
  if (p.response_type !== 'code') return { error: 'Unsupported response_type.' };
  if (p.code_challenge_method !== 'S256') return { error: 'code_challenge_method must be S256.' };
  if (typeof p.code_challenge !== 'string' || !/^[A-Za-z0-9._~-]{43,128}$/.test(p.code_challenge)) {
    return { error: 'Missing or malformed code_challenge.' };
  }
  return { client };
}

function signInForm(p, client, message = '') {
  const hidden = ['response_type', 'client_id', 'redirect_uri', 'code_challenge', 'code_challenge_method', 'state']
    .filter((k) => p[k] !== undefined)
    .map((k) => `<input type="hidden" name="${k}" value="${esc(p[k])}">`).join('');
  return `<p>Connector: <strong>${esc(client.name)}</strong></p>` +
    (message ? `<p class="err">${esc(message)}</p>` : '') +
    `<form method="post" action="/authorize">${hidden}` +
    `<label>Owner passphrase<input type="password" name="passphrase" autocomplete="off" required></label>` +
    `<button type="submit">Allow</button></form>`;
}

async function authorize(req, res, cfg) {
  const isPost = req.method === 'POST';
  let p;
  try {
    p = isPost ? await readForm(req) : Object.fromEntries(new URL(req.url, 'http://local').searchParams);
  } catch (e) {
    return sendHtml(res, 413, 'Request too large', '<p>Request too large.</p>');
  }
  const st = loadState();
  const v = validateAuthRequest(p, cfg, st);
  if (v.error) {
    audit({ client: p.client_id, method: `${req.method} /authorize`, status: 400 });
    return sendHtml(res, 400, 'Cannot start sign-in', `<p>${esc(v.error)}</p>`);
  }
  if (!isPost) return sendHtml(res, 200, 'Allow this connector?', signInForm(p, v.client));

  if (passphraseThrottled()) {
    audit({ client: p.client_id, method: 'POST /authorize', status: 429 });
    return sendHtml(res, 429, 'Too many attempts', '<p>Wait a few minutes and try again.</p>');
  }
  if (typeof p.passphrase !== 'string' || !checkPassphrase(p.passphrase, cfg.owner)) {
    authFailures.push(Date.now());
    audit({ client: p.client_id, method: 'POST /authorize', status: 403 });
    return sendHtml(res, 403, 'Incorrect passphrase', signInForm(p, v.client, 'Incorrect passphrase. Try again.'));
  }

  const code = rand();
  st.codes[sha(code)] = {
    client_id: p.client_id,
    redirect_uri: p.redirect_uri,
    challenge: p.code_challenge,
    expires_at: Date.now() + CODE_TTL_S * 1000,
  };
  saveState(st);
  const loc = new URL(p.redirect_uri);
  loc.searchParams.set('code', code);
  if (p.state) loc.searchParams.set('state', p.state);
  loc.searchParams.set('iss', cfg.publicUrl);
  audit({ client: p.client_id, method: 'POST /authorize', status: 302 });
  res.writeHead(302, { location: loc.toString(), 'cache-control': 'no-store' });
  res.end();
}

function issueTokens(st, clientId) {
  const access = rand();
  const refresh = rand();
  const now = Date.now();
  st.tokens[sha(access)] = { kind: 'access', client_id: clientId, expires_at: now + ACCESS_TTL_S * 1000 };
  st.tokens[sha(refresh)] = { kind: 'refresh', client_id: clientId, expires_at: now + REFRESH_TTL_S * 1000 };
  return { access_token: access, token_type: 'Bearer', expires_in: ACCESS_TTL_S, refresh_token: refresh };
}

async function token(req, res) {
  let p;
  try {
    p = await readForm(req);
  } catch (e) {
    return sendJson(res, 413, { error: 'invalid_request' }, { connection: 'close' });
  }
  const st = loadState();
  const now = Date.now();
  if (p.grant_type === 'authorization_code') {
    const key = sha(p.code || '');
    const rec = st.codes[key];
    delete st.codes[key]; // single use, even when the check below fails
    const ok = rec && rec.expires_at > now && rec.client_id === p.client_id &&
      rec.redirect_uri === p.redirect_uri && pkceOk(p.code_verifier, rec.challenge);
    if (!ok) {
      saveState(st);
      audit({ client: p.client_id, method: 'POST /token', status: 400 });
      return sendJson(res, 400, { error: 'invalid_grant' });
    }
    const out = issueTokens(st, p.client_id);
    saveState(st);
    audit({ client: p.client_id, method: 'POST /token', status: 200 });
    return sendJson(res, 200, out);
  }
  if (p.grant_type === 'refresh_token') {
    const key = sha(p.refresh_token || '');
    const rec = st.tokens[key];
    if (!rec || rec.kind !== 'refresh' || rec.expires_at <= now || rec.client_id !== p.client_id) {
      audit({ client: p.client_id, method: 'POST /token', status: 400 });
      return sendJson(res, 400, { error: 'invalid_grant' });
    }
    delete st.tokens[key]; // rotation: the old refresh token dies
    const out = issueTokens(st, p.client_id);
    saveState(st);
    audit({ client: p.client_id, method: 'POST /token', status: 200 });
    return sendJson(res, 200, out);
  }
  return sendJson(res, 400, { error: 'unsupported_grant_type' });
}

// ---------- MCP endpoint ----------
function forwardToUpstream(req, raw, upstreamToken) {
  return new Promise((resolve, reject) => {
    const u = new URL(UPSTREAM);
    const headers = {
      'content-type': req.headers['content-type'] || 'application/json',
      'content-length': raw.length,
      accept: req.headers.accept || 'application/json, text/event-stream',
      authorization: `Bearer ${upstreamToken}`,
    };
    for (const h of ['mcp-protocol-version', 'mcp-session-id', 'last-event-id']) {
      if (req.headers[h]) headers[h] = req.headers[h];
    }
    const lib = u.protocol === 'https:' ? https : http;
    const up = lib.request(u, { method: 'POST', headers, timeout: UPSTREAM_TIMEOUT_MS }, resolve);
    up.on('timeout', () => up.destroy(new Error('upstream timeout')));
    up.on('error', reject);
    up.end(raw);
  });
}

function collect(stream) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    stream.on('data', (c) => chunks.push(c));
    stream.on('end', () => resolve(Buffer.concat(chunks)));
    stream.on('error', reject);
  });
}

async function mcpEndpoint(req, res, cfg, allow) {
  const challenge = `Bearer resource_metadata="${cfg.publicUrl}/.well-known/oauth-protected-resource"`;
  const bearer = /^Bearer (\S+)$/.exec(req.headers.authorization || '')?.[1];
  const st = loadState();
  const rec = bearer ? st.tokens[sha(bearer)] : undefined;
  const valid = rec && rec.kind === 'access' && rec.expires_at > Date.now();
  if (!valid) {
    audit({ client: '-', method: req.method, status: 401 });
    return sendJson(res, 401, { error: 'unauthorized' }, { 'www-authenticate': bearer ? `${challenge}, error="invalid_token"` : challenge });
  }
  const clientId = rec.client_id;
  if (!allowRate(clientId)) {
    audit({ client: clientId, method: req.method, status: 429 });
    return sendJson(res, 429, { error: 'rate_limited' }, { 'retry-after': '60' });
  }
  if (req.method !== 'POST') {
    audit({ client: clientId, method: req.method, status: 405 });
    return sendJson(res, 405, { error: 'method_not_allowed' }, { allow: 'POST' });
  }
  const declared = Number(req.headers['content-length'] || 0);
  if (declared > MAX_BODY) {
    audit({ client: clientId, method: 'POST', status: 413 });
    return sendJson(res, 413, { error: 'payload_too_large' }, { connection: 'close' });
  }
  let raw;
  try {
    raw = await readBody(req, MAX_BODY);
  } catch (e) {
    audit({ client: clientId, method: 'POST', status: 413 });
    return sendJson(res, 413, { error: 'payload_too_large' }, { connection: 'close' });
  }

  let msgs;
  let isBatch = false;
  try {
    const j = JSON.parse(raw.toString('utf8'));
    isBatch = Array.isArray(j);
    msgs = isBatch ? j : [j];
    if (msgs.length === 0 || !msgs.every((m) => m && typeof m === 'object' && !Array.isArray(m))) throw new Error('bad shape');
  } catch {
    audit({ client: clientId, method: 'POST', status: 400 });
    return sendJson(res, 400, { jsonrpc: '2.0', id: null, error: { code: ERR_PARSE, message: 'parse error' } });
  }

  const decisions = msgs.map((m) => classify(m, allow));
  if (decisions.some((d) => d.decision === 'refused')) {
    // Whole batch refused: nothing reaches upstream.
    const replies = [];
    msgs.forEach((m, i) => {
      const d = decisions[i];
      if (m.id === undefined && d.decision !== 'refused') return; // notifications get no reply
      const message = d.decision === 'refused' ? 'refused by front door' : 'batch contains a refused request';
      replies.push({ jsonrpc: '2.0', id: m.id ?? null, error: { code: ERR_REFUSED, message } });
    });
    decisions.forEach((d) => audit({ client: clientId, method: d.method, tool: d.tool, decision: d.decision, status: 200 }));
    return sendJson(res, 200, isBatch ? replies : replies[0] ?? {});
  }

  const upstreamToken = readUpstreamToken();
  if (!upstreamToken) {
    audit({ client: clientId, method: 'POST', status: 503 });
    return sendJson(res, 503, { jsonrpc: '2.0', id: null, error: { code: -32603, message: 'upstream credential unavailable' } });
  }
  const needsFilter = decisions.some((d) => d.method === 'tools/list');
  let up;
  try {
    up = await forwardToUpstream(req, raw, upstreamToken);
  } catch {
    audit({ client: clientId, method: 'POST', status: 502 });
    return sendJson(res, 502, { jsonrpc: '2.0', id: null, error: { code: -32603, message: 'upstream unavailable' } });
  }
  const headers = {};
  for (const [k, v] of Object.entries(up.headers)) if (!HOP_BY_HOP.has(k)) headers[k] = v;

  if (!needsFilter) {
    res.writeHead(up.statusCode, headers);
    up.pipe(res);
    up.on('end', () => decisions.forEach((d) => audit({ client: clientId, method: d.method, tool: d.tool, decision: d.decision, status: up.statusCode })));
    return;
  }
  // tools/list is in the batch: buffer, filter, fail closed if the body cannot be parsed.
  const body = await collect(up);
  let out = body;
  if (up.statusCode === 200) {
    try {
      out = filterToolsList(body, up.headers['content-type'] || '', allow);
    } catch {
      audit({ client: clientId, method: 'tools/list', status: 502 });
      return sendJson(res, 502, { jsonrpc: '2.0', id: null, error: { code: -32603, message: 'could not filter tool list' } });
    }
  }
  delete headers['content-length'];
  headers['content-length'] = out.length;
  res.writeHead(up.statusCode, headers);
  res.end(out);
  decisions.forEach((d) => audit({ client: clientId, method: d.method, tool: d.tool, decision: d.decision, status: up.statusCode }));
}

// ---------- routing ----------
function makeHandler(cfg, allow) {
  return async (req, res) => {
    try {
      const p = new URL(req.url, 'http://local').pathname;
      if (req.method === 'GET' && (p === '/.well-known/oauth-protected-resource' || p === '/.well-known/oauth-protected-resource/mcp')) {
        return sendJson(res, 200, protectedResource(cfg));
      }
      if (req.method === 'GET' && p === '/.well-known/oauth-authorization-server') return sendJson(res, 200, authServerMetadata(cfg));
      if (p === '/register' && req.method === 'POST') return await registerClient(req, res, cfg);
      if (p === '/authorize' && (req.method === 'GET' || req.method === 'POST')) return await authorize(req, res, cfg);
      if (p === '/token' && req.method === 'POST') return await token(req, res);
      if (p === '/mcp') return await mcpEndpoint(req, res, cfg, allow);
      return sendJson(res, 404, { error: 'not_found' });
    } catch (e) {
      process.stderr.write('[front-door] request failed\n');
      if (!res.headersSent) sendJson(res, 500, { error: 'server_error' });
    }
  };
}

// ---------- commands ----------
// Reads two lines from stdin (one interface, so piped input is not lost).
// On a TTY, echo is suppressed so the passphrase is not shown.
function readPassphrasePair() {
  const tty = Boolean(process.stdin.isTTY);
  const rl = readline.createInterface({ input: process.stdin, output: process.stderr, terminal: tty });
  if (tty) rl._writeToOutput = () => {};
  const lines = [];
  process.stderr.write('New owner passphrase (min 12 characters): ');
  return new Promise((resolve) => {
    rl.on('line', (l) => {
      lines.push(l.replace(/\r$/, ''));
      if (lines.length === 1 && tty) process.stderr.write('\nRepeat passphrase: ');
      else if (lines.length === 1) { /* piped: no prompt echo needed */ }
      if (lines.length === 2) { rl.close(); resolve(lines); }
    });
    rl.on('close', () => resolve(lines));
  });
}

async function cmdInit(argv) {
  let publicUrl;
  const redirects = [];
  let force = false;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--public-url') publicUrl = argv[++i];
    else if (argv[i] === '--redirect-uri') redirects.push(argv[++i]);
    else if (argv[i] === '--force') force = true;
    else fail(`unknown option ${argv[i]}`);
  }
  if (!publicUrl) fail('init needs --public-url https://<public-address> (the address ChatGPT will reach)');
  let u;
  try { u = new URL(publicUrl); } catch { fail('--public-url is not a URL'); }
  const localOk = u.protocol === 'http:' && isLoopbackHost(u.hostname);
  if (!(u.protocol === 'https:' || localOk) || u.pathname !== '/' || u.search || u.hash) {
    fail('--public-url must be an https origin with no path (http only for loopback testing)');
  }
  const uris = redirects.length ? redirects : DEFAULT_REDIRECTS;
  for (const r of uris) {
    if (!r.startsWith(CHATGPT_REDIRECT_PREFIX)) fail(`redirect URI must start with ${CHATGPT_REDIRECT_PREFIX}: ${r}`);
  }
  if (fs.existsSync(CONFIG_FILE) && !force) fail(`config already exists at ${CONFIG_FILE}; use --force to replace it (this resets the passphrase)`);

  const [a, b] = await readPassphrasePair();
  if (typeof a !== 'string' || a !== b) fail('passphrases missing or different; nothing written');
  if (a.length < MIN_PASSPHRASE) fail(`passphrase must be at least ${MIN_PASSPHRASE} characters; nothing written`);

  const cfg = {
    version: 1,
    createdAt: new Date().toISOString(),
    publicUrl: u.origin,
    redirectUris: uris,
    owner: hashPassphrase(a),
  };
  writeFileAtomic(CONFIG_FILE, JSON.stringify(cfg, null, 2) + '\n');
  process.stdout.write(`wrote ${CONFIG_FILE}\npublic URL: ${cfg.publicUrl}\nredirect URIs: ${uris.join(', ')}\n`);
}

function cmdRun() {
  const cfg = loadConfig();
  if (!UPSTREAM_TOKEN_FILE) fail('set FRONT_DOOR_UPSTREAM_TOKEN_FILE to the file holding the upstream bearer token');
  let allow;
  try { allow = loadAllowlist(); } catch (e) { fail(`allowlist: ${e.message}`); }
  const bind = env.FRONT_DOOR_BIND || '127.0.0.1';
  const port = Number(env.FRONT_DOOR_PORT ?? 8780);
  if (!isLoopbackHost(bind)) process.stderr.write('[front-door] warning: bound to a non-loopback address\n');
  const server = http.createServer(makeHandler(cfg, allow));
  server.listen(port, bind, () => {
    process.stdout.write(`listening on http://${bind}:${server.address().port}\n`);
    process.stdout.write(`tool allowlist entries: ${allow.length}\n`);
  });
}

const [cmd, ...rest] = process.argv.slice(2);
if (cmd === 'init') cmdInit(rest).catch(() => fail('init failed'));
else if (cmd === 'run') cmdRun();
else fail('usage: node front-door.mjs init --public-url <https-origin> [--redirect-uri <uri>]... [--force] | node front-door.mjs run');
