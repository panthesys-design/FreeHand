import { readHookInput, readHookState, writeHookState, kernelContext, safeContext } from './common.mjs';
const input = await readHookInput();
const sessionId = input.session_id || 'unknown';
const state = readHookState(sessionId);
state.session_id = sessionId;
state.role = 'host-adapter';
state.last_session_start = new Date().toISOString();
state.last_start_source = input.source || null;
state.pursuit_id = null;
writeHookState(sessionId, state);
console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: 'SessionStart',
  additionalContext: safeContext(kernelContext) + '\nPLUGIN ROLE: host adapter only. Persistent pursuit/portfolio state is external to this plugin.' } }));