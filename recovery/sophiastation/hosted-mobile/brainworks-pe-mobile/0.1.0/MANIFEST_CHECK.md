# MANIFEST_CHECK: brainworks-pe-mobile 0.1.0

Source: `C:\Users\Sophia\.codex\plugins\cache\created-by-me-remote\brainworks-pe-mobile\0.1.0` (SophiaStation), copied 2026-12-14. Read-only copy; source unchanged.

## Files (source bytes)

| path | bytes | sha256 (source) | sha256 (committed copy, if redacted) | notes |
|---|---:|---|---|---|
| `plugin.json` | 1026 | `4d05ec75ed9a980a6da6226ffe9037f32b95a82584913567c4c9222217c0c593` | `34a5c31c23a4752322356d6f90333af139cc5d966fa76043d2f69a9dc5f212f0` | - |
| `.codex-plugin/plugin.json` | 909 | `53f47a396b6fa8f01348237c724857828b31d2460627a4ec0dc0a6a0e5cf8a95` | `55c692e19b3dbcc7cec8a7ae96092100a0c1ccf5f2d3d33837249a5c12eeae35` | - |
| `skills/pe-mobile/SKILL.md` | 5279 | `ac02bfa3d3da1394dcfd275df2839ecb626079b133ac9b656e705c60e4bfa393` | same | - |
| `skills/pe-mobile/references/current-canonical.md` | 2386 | `d1e7fba2af737fae8150ca9cb55d8bd39975449e26bcb265cc8cabc4fe35f5ac` | same | - |

## Manifest path resolution (relative to plugin root unless stated)

| source | reference | resolved path | result |
|---|---|---|---|
| .codex-plugin/plugin.json .skills | `./skills` | `skills` | RESOLVED (dir) |
| .mcp.json | `(manifest file itself)` | `-` | ABSENT |
| mcp.json | `(manifest file itself)` | `-` | ABSENT |
| skills/pe-mobile/SKILL.md backtick ref | `references/current-canonical.md` | `skills/pe-mobile/references/current-canonical.md` | RESOLVED (file) |

**Unresolved plugin-relative references: 0**

## Observations relevant to a possible "internal tool error" on skill read (observations only)

- plugin.json (root, agent-plugins schema) has no `skills` field; skills are declared only in .codex-plugin/plugin.json (`./skills`). Observation only; whether the host needs it there is UNVERIFIED.
- skills/pe-mobile/SKILL.md frontmatter: keys=['description', 'name']; name='pe-mobile' (folder `pe-mobile`: match); description length=249 chars; single-line plain scalars, no quotes
- Largest file: skills/pe-mobile/SKILL.md (5279 bytes); files >100 KB: 0
- Files with BOM: none; CRLF: none; non-UTF-8: none; non-ASCII: none
- Symlinks: none. Source file mtimes are 1969-12-31 (epoch 0) on all packaged files, typical of an extracted archive; noted, not known to matter.

## Excluded from copy

- none

## Redacted in committed copy

- `brainworks-pe-mobile/0.1.0/plugin.json`: 1 email value(s) replaced with `<REDACTED_EMAIL>`
- `brainworks-pe-mobile/0.1.0/.codex-plugin/plugin.json`: 1 email value(s) replaced with `<REDACTED_EMAIL>`
