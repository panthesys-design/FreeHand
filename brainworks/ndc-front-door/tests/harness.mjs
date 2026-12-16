// Shared test helpers. Not a test file (does not match *.test.mjs).
// Starts a mock upstream MCP endpoint and the real front-door.mjs as a child process.
import { spawn, spawnSync } from 'node:child_process';
import http_ from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

export const HERE = path.dirname(fileURLToPath(import.meta.url));
export const FOLDER = path.resolve(HERE, '..');
export const PROGRAM = path.join(FOLDER, 'front-door.mjs');
export const PASSPHRASE = 'test passphrase: correct horse 2026';
export const UPSTREAM_TOKEN = 'UPSTREAM-' + crypto.randomBytes(24).toString('hex');
export const PUBLIC_URL = 'https://front-door.example.test';
export const CHATGPT_REDIRECT = 'https://chatgpt.com/connector_platform_oauth_redirect';
export const ALLOW_READONLY = path.join(FOLDER, 'allow-readonly.example.json');
export const ALLOW_ALL = path.join(FOLDER, 'allow-all.example.json');

// Every HTTP response body and header seen by the test client, for the
// "upstream token never leaks" check.
export const captured = [];

export const DEFAULT_TOOLS = [
  { name: 'read_file', description: 'read', inputSchema: { type: 'object' } },
  { name: 'list_directory', description: 'list', inputSchema: { type: 'object' } },
  { name: 'get_file_info', description: 'info', inputSchema: { type: 'object' } },
  { name: 'start_search', description: 'search', inputSchema: { type: 'object' } },
  { name: 'write_file', description: 'write', inputSchema: { type: 'object' } },
  { name: 'start_process', description: 'exec', inputSchema: { type: 'object' } },
  { name: 'machineA__read_file', description: 'read', inputSchema: { type: 'object' } },
  { name: 'machineA__start_process', description: 'exec', inputSchema: { type: 'object' } },
];

export function makeDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'fd-test-'));
}

// Mock upstream: records every request, requires the upstream bearer token.
export function startMockUpstream({ tools = DEFAULT_TOOLS } = {}) {
  const seen = [];
  const server = http_.createServer((req, res) => {
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      seen.push({ method: req.method, url: req.url, auth: req.headers.authorization, body, headers: { ...req.headers } });
      if (req.headers.authorization !== `Bearer ${UPSTREAM_TOKEN}`) {
        res.writeHead(401, { 'content-type': 'text/plain' });
        return res.end('mock upstream: bad bearer');
      }
      let msg;
      try { msg = JSON.parse(body); } catch { res.writeHead(400); return res.end('bad json'); }
      const reply = (result) => {
        res.writeHead(200, { 'content-type': 'application/json' });
        res.end(JSON.stringify({ jsonrpc: '2.0', id: msg.id, result }));
      };
      if (msg.method === 'tools/list') return reply({ tools });
      if (msg.method === 'tools/call') return reply({ content: [{ type: 'text', text: 'ran ' + msg.params.name }] });
      return reply({});
    });
  });
  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => {
      resolve({
        url: `http://127.0.0.1:${server.address().port}/mcp`,
        seen,
        close: () => new Promise((r) => { server.closeAllConnections(); server.close(r); }),
      });
    });
  });
}

export function runInit(dir, { passphrase = PASSPHRASE, publicUrl = PUBLIC_URL, redirectUris = [CHATGPT_REDIRECT], extraArgs = [], input } = {}) {
  const args = [PROGRAM, 'init', '--public-url', publicUrl];
  for (const r of redirectUris) args.push('--redirect-uri', r);
  args.push(...extraArgs);
  const env = {
    PATH: process.env.PATH,
    FRONT_DOOR_CONFIG: path.join(dir, 'config.json'),
    FRONT_DOOR_STATE: path.join(dir, 'state.json'),
    FRONT_DOOR_LOG: path.join(dir, 'access.log'),
  };
  return spawnSync(process.execPath, args, {
    env,
    input: input ?? `${passphrase}\n${passphrase}\n`,
    encoding: 'utf8',
  });
}

export async function startFrontDoor(dir, upstreamUrl, { allowlistFile, allowlist, extraEnv = {} } = {}) {
  fs.writeFileSync(path.join(dir, 'upstream-token'), UPSTREAM_TOKEN + '\n', { mode: 0o600 });
  if (allowlist !== undefined) {
    allowlistFile = path.join(dir, 'allowlist.json');
    fs.writeFileSync(allowlistFile, JSON.stringify({ allowTools: allowlist }));
  }
  const env = {
    PATH: process.env.PATH,
    FRONT_DOOR_PORT: '0',
    FRONT_DOOR_BIND: '127.0.0.1',
    FRONT_DOOR_CONFIG: path.join(dir, 'config.json'),
    FRONT_DOOR_STATE: path.join(dir, 'state.json'),
    FRONT_DOOR_LOG: path.join(dir, 'access.log'),
    FRONT_DOOR_UPSTREAM: upstreamUrl,
    FRONT_DOOR_UPSTREAM_TOKEN_FILE: path.join(dir, 'upstream-token'),
    ...extraEnv,
  };
  if (allowlistFile) env.FRONT_DOOR_ALLOWLIST = allowlistFile;
  const proc = spawn(process.execPath, [PROGRAM, 'run'], { env, stdio: ['ignore', 'pipe', 'pipe'] });
  const stderr = [];
  proc.stderr.on('data', (d) => stderr.push(d));
  const base = await new Promise((resolve, reject) => {
    let out = '';
    const timer = setTimeout(() => reject(new Error('front door did not start')), 10000);
    proc.stdout.on('data', (d) => {
      out += d;
      const m = out.match(/listening on (http:\/\/\S+)/);
      if (m) { clearTimeout(timer); resolve(m[1]); }
    });
    proc.on('exit', (code) => {
      clearTimeout(timer);
      reject(new Error(`front door exited ${code}: ${Buffer.concat(stderr).toString()}`));
    });
  });
  const stop = () => new Promise((resolve) => {
    if (proc.exitCode !== null || proc.signalCode !== null) return resolve();
    proc.once('exit', resolve);
    proc.kill();
  });
  return { base, proc, stop, stderr: () => Buffer.concat(stderr).toString() };
}

// Full fixture: temp dir, init, mock upstream, running front door.
export async function fixture({ allowlistFile, allowlist, extraEnv, redirectUris, initArgs } = {}) {
  const dir = makeDir();
  const init = runInit(dir, { redirectUris, extraArgs: initArgs });
  if (init.status !== 0) throw new Error('init failed: ' + init.stderr);
  const upstream = await startMockUpstream();
  const fd = await startFrontDoor(dir, upstream.url, { allowlistFile, allowlist, extraEnv });
  return {
    dir,
    base: fd.base,
    upstream,
    fd,
    async close() { await fd.stop(); await upstream.close(); },
  };
}

export async function http(base, method, pathname, { headers = {}, body, form, raw } = {}) {
  const h = { ...headers };
  let payload;
  if (form) {
    payload = new URLSearchParams(form).toString();
    h['content-type'] = 'application/x-www-form-urlencoded';
  } else if (raw !== undefined) {
    payload = raw;
  } else if (body !== undefined) {
    payload = JSON.stringify(body);
    h['content-type'] ??= 'application/json';
  }
  const res = await fetch(base + pathname, { method, headers: h, body: payload, redirect: 'manual' });
  const text = await res.text();
  captured.push(text, JSON.stringify([...res.headers.entries()]));
  let parsed;
  try { parsed = JSON.parse(text); } catch { parsed = undefined; }
  return { status: res.status, headers: res.headers, text, json: parsed };
}

export function pkce() {
  const verifier = crypto.randomBytes(48).toString('base64url');
  const challenge = crypto.createHash('sha256').update(verifier).digest('base64url');
  return { verifier, challenge };
}

export function register(base, redirectUris = [CHATGPT_REDIRECT]) {
  return http(base, 'POST', '/register', {
    body: {
      client_name: 'test-client',
      redirect_uris: redirectUris,
      token_endpoint_auth_method: 'none',
      grant_types: ['authorization_code', 'refresh_token'],
      response_types: ['code'],
    },
  });
}

export function authParams({ clientId, redirectUri = CHATGPT_REDIRECT, challenge, state = 'state-xyz', method = 'S256' }) {
  return {
    response_type: 'code',
    client_id: clientId,
    redirect_uri: redirectUri,
    code_challenge: challenge,
    code_challenge_method: method,
    state,
  };
}

export function mcpPost(base, bearer, body, extraHeaders = {}) {
  const headers = { accept: 'application/json, text/event-stream', ...extraHeaders };
  if (bearer !== undefined) headers.authorization = `Bearer ${bearer}`;
  return http(base, 'POST', '/mcp', { headers, body });
}

// Runs the OAuth flow the way a client does: register, GET authorize, POST authorize
// with the passphrase, then exchange the code at the token endpoint with the PKCE verifier.
export async function fullLogin(base, { redirectUri = CHATGPT_REDIRECT, passphrase = PASSPHRASE } = {}) {
  const p = pkce();
  const reg = await register(base, [redirectUri]);
  const clientId = reg.json.client_id;
  const params = authParams({ clientId, redirectUri, challenge: p.challenge });
  const getForm = await http(base, 'GET', '/authorize?' + new URLSearchParams(params).toString());
  const approve = await http(base, 'POST', '/authorize', { form: { ...params, passphrase } });
  const location = approve.headers.get('location');
  const code = location ? new URL(location).searchParams.get('code') : undefined;
  const token = code
    ? await http(base, 'POST', '/token', { form: { grant_type: 'authorization_code', code, redirect_uri: redirectUri, client_id: clientId, code_verifier: p.verifier } })
    : undefined;
  return { p, clientId, reg, getForm, approve, location, code, token, tokens: token?.json, redirectUri };
}

export function readLog(dir) {
  const f = path.join(dir, 'access.log');
  return fs.existsSync(f) ? fs.readFileSync(f, 'utf8') : '';
}

export function readState(dir) {
  return JSON.parse(fs.readFileSync(path.join(dir, 'state.json'), 'utf8'));
}
