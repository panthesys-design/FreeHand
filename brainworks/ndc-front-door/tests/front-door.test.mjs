import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  fixture, runInit, makeDir, startFrontDoor, startMockUpstream, http, pkce, register,
  authParams, fullLogin, mcpPost, readLog, readState, captured, PASSPHRASE, UPSTREAM_TOKEN,
  PUBLIC_URL, CHATGPT_REDIRECT, ALLOW_READONLY, ALLOW_ALL, FOLDER, PROGRAM,
} from './harness.mjs';

const READONLY = ['read_file', 'list_directory', 'get_file_info', 'start_search', 'machineA__read_file'];

function toolNames(res) {
  return res.json.result.tools.map((t) => t.name).sort();
}

async function withFixture(opts, fn) {
  const fx = await fixture(opts);
  try { await fn(fx); } finally { await fx.close(); }
}

describe('setup', () => {
  test('init stores a salted scrypt hash, never the passphrase, with 0600 mode', async () => {
    const dir = makeDir();
    const r = runInit(dir);
    assert.equal(r.status, 0, r.stderr);
    const raw = fs.readFileSync(path.join(dir, 'config.json'), 'utf8');
    assert.ok(!raw.includes(PASSPHRASE), 'passphrase must not be in config');
    const cfg = JSON.parse(raw);
    assert.equal(cfg.owner.alg, 'scrypt');
    assert.ok(cfg.owner.salt && cfg.owner.hash);
    if (process.platform !== 'win32') {
      assert.equal(fs.statSync(path.join(dir, 'config.json')).mode & 0o777, 0o600);
    }
  });

  test('init refuses to overwrite an existing config without --force', async () => {
    const dir = makeDir();
    assert.equal(runInit(dir).status, 0);
    const again = runInit(dir);
    assert.notEqual(again.status, 0);
  });

  test('init refuses mismatched passphrase entries', async () => {
    const dir = makeDir();
    const r = runInit(dir, { input: 'one-passphrase-here\ntwo-passphrase-here\n' });
    assert.notEqual(r.status, 0);
    assert.equal(fs.existsSync(path.join(dir, 'config.json')), false);
  });
});

describe('metadata', () => {
  test('protected resource and authorization server metadata carry what ChatGPT needs', async () => {
    await withFixture({}, async ({ base }) => {
      const pr = await http(base, 'GET', '/.well-known/oauth-protected-resource');
      assert.equal(pr.status, 200);
      assert.equal(pr.json.resource, PUBLIC_URL + '/mcp');
      assert.deepEqual(pr.json.authorization_servers, [PUBLIC_URL]);

      const as = await http(base, 'GET', '/.well-known/oauth-authorization-server');
      assert.equal(as.status, 200);
      assert.equal(as.json.issuer, PUBLIC_URL);
      assert.equal(as.json.authorization_endpoint, PUBLIC_URL + '/authorize');
      assert.equal(as.json.token_endpoint, PUBLIC_URL + '/token');
      assert.equal(as.json.registration_endpoint, PUBLIC_URL + '/register');
      assert.deepEqual(as.json.code_challenge_methods_supported, ['S256']);
      assert.equal(as.json.authorization_response_iss_parameter_supported, true);
    });
  });
});

describe('authentication', () => {
  test('unauthenticated POST /mcp is refused with 401 and never reaches upstream', async () => {
    await withFixture({}, async ({ base, upstream }) => {
      const r = await mcpPost(base, undefined, { jsonrpc: '2.0', id: 1, method: 'tools/list' });
      assert.equal(r.status, 401);
      const challenge = r.headers.get('www-authenticate') ?? '';
      assert.match(challenge, /^Bearer /);
      assert.ok(challenge.includes(`resource_metadata="${PUBLIC_URL}/.well-known/oauth-protected-resource"`), challenge);
      assert.equal(upstream.seen.length, 0);
    });
  });

  test('garbage bearer token is refused with 401', async () => {
    await withFixture({}, async ({ base, upstream }) => {
      const r = await mcpPost(base, 'not-a-real-token', { jsonrpc: '2.0', id: 1, method: 'tools/list' });
      assert.equal(r.status, 401);
      assert.equal(upstream.seen.length, 0);
    });
  });

  test('an expired access token is refused with 401', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY }, async ({ base, dir, upstream }) => {
      const login = await fullLogin(base);
      const access = login.tokens.access_token;
      const ok = await mcpPost(base, access, { jsonrpc: '2.0', id: 1, method: 'tools/list' });
      assert.equal(ok.status, 200, 'token works before expiry');
      const state = readState(dir);
      for (const rec of Object.values(state.tokens)) rec.expires_at = 1;
      fs.writeFileSync(path.join(dir, 'state.json'), JSON.stringify(state));
      const late = await mcpPost(base, access, { jsonrpc: '2.0', id: 2, method: 'tools/list' });
      assert.equal(late.status, 401);
      assert.equal(upstream.seen.filter((s) => s.method === 'POST').length, 1);
    });
  });

  test('GET /mcp: unauthenticated is 401; authenticated is 405 (no SSE stream offered)', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY }, async ({ base }) => {
      const anon = await http(base, 'GET', '/mcp');
      assert.equal(anon.status, 401);
      const login = await fullLogin(base);
      const authed = await http(base, 'GET', '/mcp', { headers: { authorization: `Bearer ${login.tokens.access_token}` } });
      assert.equal(authed.status, 405);
      assert.equal(authed.headers.get('allow'), 'POST');
    });
  });

  test('wrong passphrase is refused and issues no code', async () => {
    await withFixture({}, async ({ base }) => {
      const p = pkce();
      const reg = await register(base);
      const params = authParams({ clientId: reg.json.client_id, challenge: p.challenge });
      const r = await http(base, 'POST', '/authorize', { form: { ...params, passphrase: 'wrong passphrase guess' } });
      assert.equal(r.status, 403);
      assert.equal(r.headers.get('location'), null);
      assert.ok(!r.text.includes('wrong passphrase guess'), 'page must not echo the passphrase');
    });
  });

  test('PKCE: wrong code_verifier at the token endpoint is refused', async () => {
    await withFixture({}, async ({ base }) => {
      const p = pkce();
      const reg = await register(base);
      const clientId = reg.json.client_id;
      const params = authParams({ clientId, challenge: p.challenge });
      const approve = await http(base, 'POST', '/authorize', { form: { ...params, passphrase: PASSPHRASE } });
      const code = new URL(approve.headers.get('location')).searchParams.get('code');
      const bad = await http(base, 'POST', '/token', {
        form: { grant_type: 'authorization_code', code, redirect_uri: CHATGPT_REDIRECT, client_id: clientId, code_verifier: pkce().verifier },
      });
      assert.equal(bad.status, 400);
      assert.equal(bad.json.error, 'invalid_grant');
    });
  });

  test('PKCE: method "plain" is refused at the authorize step (S256 only)', async () => {
    await withFixture({}, async ({ base }) => {
      const p = pkce();
      const reg = await register(base);
      const params = authParams({ clientId: reg.json.client_id, challenge: p.challenge, method: 'plain' });
      const r = await http(base, 'POST', '/authorize', { form: { ...params, passphrase: PASSPHRASE } });
      assert.equal(r.status, 400);
      assert.equal(r.headers.get('location'), null);
    });
  });

  test('authorization code is single use', async () => {
    await withFixture({}, async ({ base }) => {
      const login = await fullLogin(base);
      assert.equal(login.token.status, 200);
      const again = await http(base, 'POST', '/token', {
        form: { grant_type: 'authorization_code', code: login.code, redirect_uri: CHATGPT_REDIRECT, client_id: login.clientId, code_verifier: login.p.verifier },
      });
      assert.equal(again.status, 400);
      assert.equal(again.json.error, 'invalid_grant');
    });
  });

  test('refresh token rotates: new pair works, old refresh token is refused', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY }, async ({ base }) => {
      const login = await fullLogin(base);
      const old = login.tokens.refresh_token;
      const r1 = await http(base, 'POST', '/token', { form: { grant_type: 'refresh_token', refresh_token: old, client_id: login.clientId } });
      assert.equal(r1.status, 200);
      const again = await http(base, 'POST', '/token', { form: { grant_type: 'refresh_token', refresh_token: old, client_id: login.clientId } });
      assert.equal(again.status, 400);
      const ok = await mcpPost(base, r1.json.access_token, { jsonrpc: '2.0', id: 9, method: 'tools/list' });
      assert.equal(ok.status, 200);
    });
  });
});

describe('redirect URI allowlist', () => {
  test('dynamic registration refuses a redirect URI that is not on the configured list', async () => {
    await withFixture({}, async ({ base }) => {
      const r = await register(base, ['https://evil.example.test/callback']);
      assert.equal(r.status, 400);
      assert.equal(r.json.error, 'invalid_redirect_uri');
    });
  });

  test('authorize refuses a redirect URI the client did not register, and does not redirect there', async () => {
    await withFixture({}, async ({ base }) => {
      const p = pkce();
      const reg = await register(base, [CHATGPT_REDIRECT]);
      const params = authParams({ clientId: reg.json.client_id, redirectUri: 'https://evil.example.test/callback', challenge: p.challenge });
      const get = await http(base, 'GET', '/authorize?' + new URLSearchParams(params).toString());
      assert.equal(get.status, 400);
      assert.equal(get.headers.get('location'), null);
      const post = await http(base, 'POST', '/authorize', { form: { ...params, passphrase: PASSPHRASE } });
      assert.equal(post.status, 400);
      assert.equal(post.headers.get('location'), null);
    });
  });

  test('registration with the configured ChatGPT redirect URI succeeds', async () => {
    await withFixture({}, async ({ base }) => {
      const r = await register(base, [CHATGPT_REDIRECT]);
      assert.equal(r.status, 201);
      assert.ok(r.json.client_id);
    });
  });
});

describe('full flow', () => {
  test('auth flow as a client does it ends with a working, allowlist-filtered tools/list', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY }, async ({ base, upstream }) => {
      const login = await fullLogin(base);
      assert.equal(login.getForm.status, 200, 'authorize GET shows the passphrase form');
      assert.match(login.getForm.text, /passphrase/i);
      assert.equal(login.token.status, 200);
      const list = await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 3, method: 'tools/list' });
      assert.equal(list.status, 200);
      assert.deepEqual(toolNames(list), [...READONLY].sort());
      const upCall = upstream.seen.find((s) => s.method === 'POST');
      assert.equal(upCall.auth, `Bearer ${UPSTREAM_TOKEN}`, 'upstream gets the upstream bearer');
      assert.ok(!upstream.seen.some((s) => (s.auth ?? '').includes(login.tokens.access_token)), 'client token never forwarded');
    });
  });
});

describe('tool allowlist', () => {
  test('tools/list keeps only allowed names, including <machine>__ prefixed ones', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY }, async ({ base }) => {
      const login = await fullLogin(base);
      const list = await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 1, method: 'tools/list' });
      const names = toolNames(list);
      assert.ok(names.includes('machineA__read_file'));
      assert.ok(!names.includes('write_file'));
      assert.ok(!names.includes('start_process'));
      assert.ok(!names.includes('machineA__start_process'));
    });
  });

  test('disallowed tools/call is refused with a JSON-RPC error and upstream is not contacted', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY }, async ({ base, upstream }) => {
      const login = await fullLogin(base);
      const before = upstream.seen.length;
      const r = await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 7, method: 'tools/call', params: { name: 'start_process', arguments: { command: 'calc' } } });
      assert.equal(r.status, 200);
      assert.equal(r.json.id, 7);
      assert.equal(r.json.error.code, -32001);
      assert.equal(upstream.seen.length, before, 'upstream must not be contacted');
    });
  });

  test('allowed tools/call is forwarded and its result returned', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY }, async ({ base, upstream }) => {
      const login = await fullLogin(base);
      const before = upstream.seen.length;
      const r = await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 8, method: 'tools/call', params: { name: 'read_file', arguments: { path: 'x' } } });
      assert.equal(r.status, 200);
      assert.equal(r.json.result.content[0].text, 'ran read_file');
      assert.equal(upstream.seen.length, before + 1);
    });
  });

  test('a batch containing one disallowed call is refused as a whole and not forwarded', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY }, async ({ base, upstream }) => {
      const login = await fullLogin(base);
      const before = upstream.seen.length;
      const r = await mcpPost(base, login.tokens.access_token, [
        { jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'read_file', arguments: {} } },
        { jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'write_file', arguments: {} } },
      ]);
      assert.equal(r.status, 200);
      const errs = r.json.filter((m) => m.error);
      assert.ok(errs.some((m) => m.id === 2 && m.error.code === -32001));
      assert.equal(upstream.seen.length, before, 'batch must not reach upstream');
    });
  });

  test('default config (no allowlist given) allows nothing', async () => {
    await withFixture({}, async ({ base, upstream }) => {
      const login = await fullLogin(base);
      const list = await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 1, method: 'tools/list' });
      assert.deepEqual(list.json.result.tools, []);
      const before = upstream.seen.length;
      const call = await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'read_file', arguments: {} } });
      assert.equal(call.json.error.code, -32001);
      assert.equal(upstream.seen.length, before);
    });
  });

  test('shipped allow-all example passes every tool through', async () => {
    await withFixture({ allowlistFile: ALLOW_ALL }, async ({ base }) => {
      const login = await fullLogin(base);
      const list = await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 1, method: 'tools/list' });
      assert.equal(list.json.result.tools.length, 8);
      const call = await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'start_process', arguments: {} } });
      assert.equal(call.json.result.content[0].text, 'ran start_process');
    });
  });

  test('shipped example configs are valid JSON and default config file is not allow-all', () => {
    const ro = JSON.parse(fs.readFileSync(ALLOW_READONLY, 'utf8'));
    assert.ok(ro.allowTools.includes('read_file') && ro.allowTools.includes('*__read_file'));
    assert.ok(!ro.allowTools.some((p) => /start_process|write_file|execute_code/.test(p)));
    const all = JSON.parse(fs.readFileSync(ALLOW_ALL, 'utf8'));
    assert.deepEqual(all.allowTools, ['*']);
  });
});

describe('limits and logging', () => {
  test('request body over the size cap is refused with 413 before upstream', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY, extraEnv: { FRONT_DOOR_MAX_BODY: '512' } }, async ({ base, upstream }) => {
      const login = await fullLogin(base);
      const big = JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/list', params: { pad: 'x'.repeat(2000) } });
      const r = await mcpPost(base, login.tokens.access_token, undefined, {});
      assert.equal(r.status, 400, 'sanity: empty body is 400');
      const before = upstream.seen.length;
      const big2 = await http(base, 'POST', '/mcp', { headers: { authorization: `Bearer ${login.tokens.access_token}`, 'content-type': 'application/json' }, raw: big });
      assert.equal(big2.status, 413);
      assert.equal(upstream.seen.length, before);
    });
  });

  test('per-token rate limit returns 429 once the window is used up', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY, extraEnv: { FRONT_DOOR_RATE_PER_MIN: '3' } }, async ({ base }) => {
      const login = await fullLogin(base);
      const t = login.tokens.access_token;
      const codes = [];
      for (let i = 0; i < 4; i++) {
        codes.push((await mcpPost(base, t, { jsonrpc: '2.0', id: i, method: 'tools/list' })).status);
      }
      assert.deepEqual(codes, [200, 200, 200, 429]);
    });
  });

  test('access log records decisions with tool names but never arguments', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY }, async ({ base, dir }) => {
      const login = await fullLogin(base);
      await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'read_file', arguments: { path: 'SECRET-ARG-VALUE-123' } } });
      await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'start_process', arguments: { command: 'SECRET-ARG-VALUE-456' } } });
      await mcpPost(base, undefined, { jsonrpc: '2.0', id: 3, method: 'tools/list' });
      const log = readLog(dir);
      const lines = log.trim().split('\n').map((l) => JSON.parse(l));
      for (const k of ['ts', 'client', 'method', 'tool', 'decision', 'status']) {
        assert.ok(lines.every((l) => k in l), 'every line has ' + k);
      }
      assert.ok(lines.some((l) => l.tool === 'read_file' && l.decision === 'allowed' && l.status === 200));
      assert.ok(lines.some((l) => l.tool === 'start_process' && l.decision === 'refused'));
      assert.ok(lines.some((l) => l.status === 401));
      assert.ok(!log.includes('SECRET-ARG-VALUE'), 'arguments must not be logged');
    });
  });

  test('unknown route is 404', async () => {
    await withFixture({}, async ({ base }) => {
      assert.equal((await http(base, 'GET', '/nope')).status, 404);
    });
  });
});

describe('secrets never leak', () => {
  test('passphrase, tokens, codes and verifiers are absent from the log and state file; upstream token is in no response', async () => {
    await withFixture({ allowlistFile: ALLOW_READONLY }, async ({ base, dir }) => {
      const login = await fullLogin(base);
      await http(base, 'POST', '/authorize', { form: { response_type: 'code', client_id: login.clientId, redirect_uri: CHATGPT_REDIRECT, code_challenge: login.p.challenge, code_challenge_method: 'S256', passphrase: 'wrong-passphrase-attempt' } });
      await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 1, method: 'tools/list' });
      await mcpPost(base, login.tokens.access_token, { jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'read_file', arguments: {} } });
      const r = await http(base, 'POST', '/token', { form: { grant_type: 'refresh_token', refresh_token: login.tokens.refresh_token, client_id: login.clientId } });
      const secrets = [PASSPHRASE, login.tokens.access_token, login.tokens.refresh_token, login.code, login.p.verifier, 'wrong-passphrase-attempt', UPSTREAM_TOKEN];
      const logText = readLog(dir);
      const stateText = fs.readFileSync(path.join(dir, 'state.json'), 'utf8');
      const cfgText = fs.readFileSync(path.join(dir, 'config.json'), 'utf8');
      for (const s of secrets) {
        assert.ok(!logText.includes(s), 'log contains a secret');
        assert.ok(!stateText.includes(s), 'state file contains a raw secret');
        assert.ok(!cfgText.includes(s), 'config contains a secret');
      }
      for (const text of captured) {
        assert.ok(!text.includes(UPSTREAM_TOKEN), 'upstream token appeared in a response');
      }
      assert.equal(r.status, 200, 'refresh still ran (sanity)');
    });
  });
});
