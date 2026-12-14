import { readHookInput, readHookState, writeHookState } from './common.mjs';

const input = await readHookInput();
const sessionId = input.session_id || 'unknown';
const state = readHookState(sessionId);
const tool = String(input.tool_name || '');
const toolResponse = input.tool_response ?? null;
state.last_tool = tool;
state.last_tool_at = new Date().toISOString();
state.last_tool_response = JSON.stringify(toolResponse).slice(0, 2000);

const failed = Boolean(
  toolResponse?.isError === true ||
  toolResponse?.error ||
  toolResponse?.status === 'error' ||
  toolResponse?.status === 'failed'
);

if (!failed && /pe_turn_checkpoint/i.test(tool)) {
  const remaining = input.tool_input?.reachable_work_remaining;
  if (typeof remaining === 'boolean') {
    state.checkpoint_seen = true;
    state.terminal_checkpoint = remaining === false;
    state.turn_checkpoint = {
      at: new Date().toISOString(),
      reachable_work_remaining: remaining,
      observed_effect: input.tool_input?.observed_effect ?? null,
      next_action: input.tool_input?.next_action ?? null,
      after_next: input.tool_input?.after_next ?? null,
      active_blockers: Array.isArray(input.tool_input?.active_blockers) ? input.tool_input.active_blockers.map(String) : [],
      completion_reason: input.tool_input?.completion_reason ?? null
    };
  }
}

if (failed) {
  state.last_failure_at = new Date().toISOString();
  state.last_failure_tool = tool;
}
writeHookState(sessionId, state);

if (failed && state.required) {
  console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: 'PostToolUse',
    additionalContext: 'PE FAILURE INTERCEPT: failure is route evidence, not completion. Reorient using a reachable permitted instrument; do not invent state.' } }));
} else if (!failed && /pe_turn_checkpoint/i.test(tool)) {
  console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: 'PostToolUse',
    additionalContext: state.terminal_checkpoint
      ? 'PE TURN CHECKPOINT: no reachable work remains for this bounded turn. Stop may proceed, subject to durable Sentinel/Hub truth.'
      : 'PE TURN CHECKPOINT: reachable work remains. Continue executing NEXT; Stop will be blocked.' } }));
} else {
  console.log(JSON.stringify({}));
}