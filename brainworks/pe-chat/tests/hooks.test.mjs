import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HOOKS = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'hooks');
const REAL_REGISTRY = process.env.PE_TEST_REGISTRY
  || '/home/user/recovery/recovery/sophiastation/pe-chat/baileys-brainworks-local/0.2.1+codex.local-20261001-0930/pe-canonical/PE_RULE_REGISTRY_v0_2_17.json';
const BODY_MARK = 'CANONICAL-BODY-SENTINEL-TEXT';

function fixture({ badHash = false, noPointer = false } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pe-hooks-'));
  const registry = JSON.parse(fs.readFileSync(REAL_REGISTRY, 'utf8'));
  const registryPath = path.join(dir, 'registry.json');
  fs.writeFileSync(registryPath, JSON.stringify(registry));
  const canonical = '# PE test canonical\n' + BODY_MARK + '\r\n'
    + registry.rules.map((r) => '## ' + r.marker + '\r\nbody for ' + r.id).join('\r\n') + '\r\n';
  const canonicalPath = path.join(dir, 'canonical.md');
  fs.writeFileSync(canonicalPath, canonical);
  const sha = crypto.createHash('sha256').update(fs.readFileSync(canonicalPath)).digest('hex');
  const pointerPath = path.join(dir, 'PE_CURRENT.json');
  if (!noPointer) {
    fs.writeFileSync(pointerPath, JSON.stringify({ schema: 1, version: '9.9.9', canonical_path: canonicalPath,
      registry_path: registryPath, canonical_sha256: badHash ? '0'.repeat(64) : sha }));
  }
  const rulesPath = path.join(dir, 'BRIAN_RULES.json');
  fs.writeFileSync(rulesPath, JSON.stringify({ status: 'ACTIVE', rules: [{ id: 'B1', text: 'be brief' }] }));
  return { dir, registry, canonicalPath, sha, pointerPath, rulesPath };
}

function run(script, fx, input) {
  const r = spawnSync(process.execPath, [path.join(HOOKS, script)], {
    input: JSON.stringify(input), encoding: 'utf8',
    env: { ...process.env, BRAINWORKS_PE_CURRENT: fx.pointerPath, BRAINWORKS_BRIAN_RULES: fx.rulesPath,
      PLUGIN_DATA: path.join(fx.dir, 'data'), BRAINWORKS_PE_CANONICAL: '', BRAINWORKS_PE_REGISTRY: '' },
  });
  assert.equal(r.status, 0, 'hook must exit 0; stderr=' + r.stderr);
  const out = JSON.parse(r.stdout);
  return { out, ctx: out.hookSpecificOutput ? out.hookSpecificOutput.additionalContext : undefined };
}
const prompt = (p) => ({ session_id: 's1', prompt: p });

test('user_prompt_submit: compact context with real 29-rule registry', () => {
  const fx = fixture();
  assert.equal(fx.registry.rules.length, 29);
  const { ctx } = run('user_prompt_submit.mjs', fx, prompt('please refactor the relay module'));
  assert.ok(ctx.includes('9.9.9'));
  for (const r of fx.registry.rules) assert.ok(ctx.includes(r.id + ' — ' + r.marker), r.id);
  assert.ok(ctx.includes(fx.canonicalPath));
  assert.ok(ctx.includes(fx.sha));
  assert.ok(ctx.includes('be brief'));
  assert.ok(!ctx.includes(BODY_MARK));
  assert.ok(!ctx.includes('body for M01'));
  assert.ok(ctx.length < 6000, 'length ' + ctx.length);
  assert.ok(ctx.includes('PE HOST ADAPTER ACTIVE'));
  console.log('compact context chars:', ctx.length);
});

test('session_start: full canonical body', () => {
  const fx = fixture();
  const { ctx } = run('session_start.mjs', fx, { session_id: 's1', source: 'startup' });
  assert.ok(ctx.includes(BODY_MARK));
  assert.ok(ctx.includes('body for M01'));
  assert.ok(ctx.includes('PLUGIN ROLE: host adapter only'));
});

test('hash mismatch: both hooks exit 0 with PE CONTEXT LOAD FAILED', () => {
  const fx = fixture({ badHash: true });
  for (const [script, input] of [['user_prompt_submit.mjs', prompt('do real work')], ['session_start.mjs', { session_id: 's1' }]]) {
    const { ctx } = run(script, fx, input);
    assert.ok(ctx.includes('PE CONTEXT LOAD FAILED'), script);
    assert.ok(ctx.includes('PE_CURRENT_HASH_MISMATCH'), script);
    assert.ok(ctx.includes(fx.pointerPath), script);
    assert.ok(!ctx.includes(BODY_MARK), script);
  }
});

test('pointer missing: both hooks exit 0 with PE_CURRENT_POINTER_MISSING', () => {
  const fx = fixture({ noPointer: true });
  for (const [script, input] of [['user_prompt_submit.mjs', prompt('do real work')], ['session_start.mjs', { session_id: 's1' }]]) {
    const { ctx } = run(script, fx, input);
    assert.ok(ctx.includes('PE CONTEXT LOAD FAILED'), script);
    assert.ok(ctx.includes('PE_CURRENT_POINTER_MISSING'), script);
  }
});

test('trivial prompt outputs {}', () => {
  const { out } = run('user_prompt_submit.mjs', fixture(), prompt('hi'));
  assert.deepEqual(out, {});
});

test('pause yields pause text', () => {
  const { ctx } = run('user_prompt_submit.mjs', fixture(), prompt('pause'));
  assert.ok(ctx.includes('USER PAUSE/CANCEL IS ACTIVE.'));
  assert.ok(ctx.includes('PE RULE INDEX'));
});
