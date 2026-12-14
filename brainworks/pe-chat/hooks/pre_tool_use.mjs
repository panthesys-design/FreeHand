import { readHookInput } from './common.mjs';
const input = await readHookInput();
const tool = String(input.tool_name || '');
if (/pe_claim_or_hydrate|pe_checkpoint_turn/i.test(tool)) {
  console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: 'PreToolUse',
    permissionDecision: 'deny',
    permissionDecisionReason: 'PE ownership contract: plugin-local durable pursuit mutation is disabled. Persistent oversight belongs to Sentinel; bounded execution belongs to Hub. Use pe_turn_checkpoint for turn-local stop gating.' },
    systemMessage: 'Plugin pursuit-state mutation blocked by ownership contract; turn-local pe_turn_checkpoint remains allowed.' }));
  process.exit(0);
}
console.log(JSON.stringify({}));