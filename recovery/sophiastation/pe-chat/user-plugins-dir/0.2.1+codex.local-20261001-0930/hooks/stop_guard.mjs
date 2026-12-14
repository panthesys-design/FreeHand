import { readHookInput, readHookState, writeHookState } from './common.mjs';

const input = await readHookInput();
const sessionId = input.session_id || 'unknown';
const state = readHookState(sessionId);

if (!state.required || state.paused_by_user) {
  console.log(JSON.stringify({}));
  process.exit(0);
}

state.last_stop_at = new Date().toISOString();

if (state.checkpoint_seen && state.terminal_checkpoint) {
  state.required = false;
  state.forced_continuations = 0;
  writeHookState(sessionId, state);
  console.log(JSON.stringify({
    systemMessage: 'PE stop gate: turn-local terminal checkpoint observed. Durable parent completion remains Sentinel/Hub-governed.'
  }));
  process.exit(0);
}

state.forced_continuations = Number(state.forced_continuations || 0) + 1;
writeHookState(sessionId, state);

const cp = state.turn_checkpoint || null;
const next = cp?.next_action || 'execute the next reachable required action, then checkpoint again';
const after = cp?.after_next || 'continue until the bounded turn has no reachable required work';
const why = !state.checkpoint_seen
  ? 'no pe_turn_checkpoint exists for this substantive turn'
  : 'the latest pe_turn_checkpoint says reachable work remains';

console.log(JSON.stringify({
  decision: 'block',
  reason:
    'PE STOP BLOCKED: ' + why + '. ' +
    'This is a response boundary, not objective completion. NEXT=' + next +
    '; AFTER_NEXT=' + after +
    '. Continue execution and call pe_turn_checkpoint before attempting to stop. ' +
    'Forced continuation count=' + state.forced_continuations + '.'
}));