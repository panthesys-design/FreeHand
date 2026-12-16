import { readHookInput, readHookState, writeHookState, isTrivialPrompt, explicitPause, compactContext, safeContext } from './common.mjs';

const input = await readHookInput();
const sessionId = input.session_id || 'unknown';
const prompt = String(input.prompt || '');
const state = readHookState(sessionId);
state.session_id = sessionId;
state.role = 'host-adapter';
state.last_prompt = prompt.slice(0, 2000);
state.last_prompt_at = new Date().toISOString();
state.turn_id = input.turn_id || null;
state.pursuit_id = null;

if (explicitPause(prompt)) {
  state.required = false;
  state.paused_by_user = true;
  state.terminal_checkpoint = true;
  state.checkpoint_seen = true;
  state.forced_continuations = 0;
  writeHookState(sessionId, state);
  console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: 'UserPromptSubmit',
    additionalContext: safeContext(compactContext) + '\nUSER PAUSE/CANCEL IS ACTIVE.' } }));
  process.exit(0);
}

const trivial = isTrivialPrompt(prompt);
state.required = !trivial;
state.paused_by_user = false;
state.terminal_checkpoint = false;
state.checkpoint_seen = false;
state.forced_continuations = 0;
state.turn_checkpoint = null;
writeHookState(sessionId, state);

if (trivial) {
  console.log(JSON.stringify({}));
  process.exit(0);
}

const canary = /\bPE\s+Canary\b/i.test(prompt);
const suffix = canary
  ? '\nPE CANARY: this plugin owns no durable pursuit state. Verify Sentinel/Hub directly; never fabricate a binding.'
  : '\nPE HOST ADAPTER ACTIVE. Before any stop/yield on this substantive turn, call pe_turn_checkpoint. If reachable work remains, continue. A prose status report is not a terminal checkpoint.';
console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: 'UserPromptSubmit',
  additionalContext: safeContext(compactContext) + suffix } }));