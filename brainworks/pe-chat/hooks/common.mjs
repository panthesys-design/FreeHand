import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_PE_CURRENT = 'C:/Users/Sophia/Documents/Baileys Brainworks/Architecture/PE_CURRENT.json';
const DEFAULT_BRIAN_RULES = 'C:/Users/Sophia/Documents/Baileys Brainworks/Architecture/BRIAN_RULES.json';

function peCurrentConfig() {
  const pointerPath = process.env.BRAINWORKS_PE_CURRENT || DEFAULT_PE_CURRENT;
  if (!fs.existsSync(pointerPath)) throw new Error('PE_CURRENT_POINTER_MISSING');
  const pointer = JSON.parse(fs.readFileSync(pointerPath, 'utf8'));
  const canonicalPath = process.env.BRAINWORKS_PE_CANONICAL || pointer.canonical_path;
  const registryPath = process.env.BRAINWORKS_PE_REGISTRY || pointer.registry_path;
  if (!canonicalPath || !registryPath || !pointer.version) throw new Error('PE_CURRENT_POINTER_INVALID');
  return { pointerPath, pointer, canonicalPath, registryPath, version: String(pointer.version) };
}


export async function readHookInput() {
  let raw = '';
  for await (const chunk of process.stdin) raw += chunk;
  return raw.trim() ? JSON.parse(raw) : {};
}

export function dataRoot() {
  const root = process.env.PLUGIN_DATA || path.join(process.env.USERPROFILE || '.', '.brainworks-pe-chat-data');
  fs.mkdirSync(root, { recursive: true });
  return root;
}
export function hookStatePath(sessionId) {
  const safe = String(sessionId || 'unknown').replace(/[^a-zA-Z0-9._-]/g, '_');
  return path.join(dataRoot(), 'pe-hook-' + safe + '.json');
}
export function readHookState(sessionId) {
  const p = hookStatePath(sessionId);
  if (!fs.existsSync(p)) return { schema: 2, session_id: sessionId, required: false, role: 'host-adapter' };
  try { return JSON.parse(fs.readFileSync(p, 'utf8')); }
  catch { return { schema: 2, session_id: sessionId, required: false, role: 'host-adapter', state_corrupt: true }; }
}
export function writeHookState(sessionId, state) {
  const p = hookStatePath(sessionId);
  const tmp = p + '.' + process.pid + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(state, null, 2), 'utf8');
  fs.renameSync(tmp, p);
}
export function isTrivialPrompt(prompt) {
  return /^\s*(hi|hello|hey|thanks|thank you|ok|okay|k|lol|bye|goodnight)[.!?\s]*$/i.test(String(prompt || ''));
}
export function explicitPause(prompt) {
  const p = String(prompt || '').trim().toLowerCase();
  return /^(pause|cancel)(\s+(this|it|that|pe|pursuit|work))?[.!]*$/.test(p) || /^shut off\b/.test(p);
}
function loadPe() {
  const cfg = peCurrentConfig();
  if (!fs.existsSync(cfg.canonicalPath)) throw new Error('PE_CANONICAL_MISSING');
  if (!fs.existsSync(cfg.registryPath)) throw new Error('PE_RULE_REGISTRY_MISSING');
  const raw = fs.readFileSync(cfg.canonicalPath);
  const text = raw.toString('utf8');
  const actualHash = crypto.createHash('sha256').update(raw).digest('hex');
  if (cfg.pointer.canonical_sha256 && cfg.pointer.canonical_sha256 !== actualHash) {
    throw new Error('PE_CURRENT_HASH_MISMATCH');
  }
  const registry = JSON.parse(fs.readFileSync(cfg.registryPath, 'utf8'));
  const required = (registry.rules || []).filter((r) => r.required !== false).map((r) => r.marker);
  const missing = required.filter((m) => !text.toLowerCase().includes(String(m).toLowerCase()));
  if (missing.length) throw new Error('PE_CANONICAL_INCOMPLETE:' + missing.join('|'));
  if (text.includes('**Preserves:**') || text.includes('**Inherits:**')) throw new Error('PE_CANONICAL_HOLLOW_INHERITANCE');
  return { cfg, text, hash: actualHash, registry };
}
export function canonicalPeText() { return loadPe().text; }
export function brianRulesContext() {
  const rulesPath = process.env.BRAINWORKS_BRIAN_RULES || DEFAULT_BRIAN_RULES;
  if (!fs.existsSync(rulesPath)) return 'BRIAN RULES MISSING: ' + rulesPath;
  try {
    const doc = JSON.parse(fs.readFileSync(rulesPath, 'utf8'));
    const rules = Array.isArray(doc.rules) ? doc.rules : [];
    const active = String(doc.status || '').toUpperCase() === 'ACTIVE';
    const lines = rules.map((r) => String(r.id || 'RULE') + ': ' + String(r.text || '')).filter(Boolean);
    return 'BRIAN RULES ' + (active ? 'ACTIVE' : 'NOT ACTIVE') + ' — shared user instructions; follow them unless the current prompt explicitly overrides them.\n' + lines.join('\n');
  } catch (e) {
    return 'BRIAN RULES UNREADABLE: ' + String(e?.message || e);
  }
}

function kernelLines() {
  return [
    'BRAINWORKS PE ' + peCurrentConfig().version + ' IS CANONICAL DOCTRINE, NOT A RUNTIME STATE DATABASE.',
    'OWNERSHIP: PE=doctrine; Sentinel=persistent oversight/POI; Hub=explicit bounded execution; Plugin=host adapter/interceptor only.',
    'PLUGIN MUST NOT invent or create durable pursuit identity, NEXT, AFTER_NEXT, portfolio state, or completion authority.',
    'BOOT-LATEST + VIDI VERITAS: newest verified durable state and observed effects outrank prose or remembered success.',
    'ENGAGE = EXECUTE when reachable work is explicitly in scope. Tool/provider failure is route evidence, not completion.',
    'TASK-ON / OMT / closure laws remain canonical. Persistent continuation state belongs to the owning runtime surface, never this plugin hook state.',
    'CHECK_WITH_BRIAN is nonblocking; NEEDS_BRIAN is only for genuine authority/access/cost/safety/decision boundaries.',
    'Do not claim Sentinel or Hub is active without direct read-back evidence.',
    brianRulesContext()
  ].join('\n');
}
export function kernelContext() {
  return kernelLines() + '\n\n=== FULL MATERIALIZED PE CANONICAL ===\n' + canonicalPeText();
}
export function compactContext() {
  const { cfg, hash, registry } = loadPe();
  const index = (registry.rules || []).map((r) => String(r.id) + ' — ' + String(r.marker));
  return kernelLines() + '\n\n=== PE RULE INDEX ===\n' + index.join('\n') + '\n\nPE VERSION: ' + cfg.version
    + '\nCANONICAL FILE: ' + cfg.canonicalPath + '\nCANONICAL SHA256: ' + hash
    + '\nThe full canonical was delivered at session start; if it is not in your context, read that file in full before substantive work.';
}
export function safeContext(fn) {
  try { return fn(); }
  catch (e) {
    return 'PE CONTEXT LOAD FAILED: ' + String(e?.message || e) + '\nPE pointer path: ' + (process.env.BRAINWORKS_PE_CURRENT || DEFAULT_PE_CURRENT)
      + '\nTell Brian this exact failure, do not claim PE is loaded, and continue following PE from the last copy you verifiably have.';
  }
}