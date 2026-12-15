# MANIFEST_CHECK: brainworks-freehand-mobile 0.1.2

Source: `C:\Users\Sophia\.codex\plugins\cache\created-by-me-remote\brainworks-freehand-mobile\0.1.2` (SophiaStation), copied 2026-12-14. Read-only copy; source unchanged.

## Files (source bytes)

| path | bytes | sha256 (source) | sha256 (committed copy, if redacted) | notes |
|---|---:|---|---|---|
| `plugin.json` | 974 | `e8edb04d9bae324bc8266139ed966ba64f1fdcf0eca877b0230ce9c0144184f1` | same | - |
| `.codex-plugin/plugin.json` | 857 | `f1da39587516e5ea1d5a44cbcce2a2b927ae87f800f766ba36c362f912b23faf` | same | - |
| `skills/freehand-mobile/SKILL.md` | 3486 | `d8e23f224782712423639bf07c1702ae28f8e281e459ce73e67d84c56ca92048` | same | non-ASCII bytes |
| `skills/freehand-mobile/references/select_route.py` | 2436 | `1ba2170ff846236a64d8a6b3f66fe8c4f2193f2cb010e4dfb38754b8f7c249fc` | same | - |
| `skills/freehand-mobile/references/test_select_route.py` | 2491 | `f399c8b66afea9e00f64c09e9f40652b7feb13c309c01db383b087e4fc9b1f80` | same | - |
| `skills/freehand-mobile/references/workstation-relay.md` | 4069 | `f28f23d7ca71a82dc6090d0d3fe42aff97c69939b9388d8f15497551e4ce9e1c` | same | non-ASCII bytes |

## Manifest path resolution (relative to plugin root unless stated)

| source | reference | resolved path | result |
|---|---|---|---|
| .codex-plugin/plugin.json .skills | `./skills` | `skills` | RESOLVED (dir) |
| .mcp.json | `(manifest file itself)` | `-` | ABSENT |
| mcp.json | `(manifest file itself)` | `-` | ABSENT |
| skills/freehand-mobile/SKILL.md backtick ref | `references/select_route.py` | `skills/freehand-mobile/references/select_route.py` | RESOLVED (file) |
| skills/freehand-mobile/SKILL.md backtick ref | `references/workstation-relay.md` | `skills/freehand-mobile/references/workstation-relay.md` | RESOLVED (file) |
| skills/freehand-mobile/references/workstation-relay.md backtick | `select_route.py` | `(relative to references/)` | RESOLVED (file, in plugin) |

**Unresolved plugin-relative references: 0**

## Observations relevant to a possible "internal tool error" on skill read (observations only)

- plugin.json (root, agent-plugins schema) has no `skills` field; skills are declared only in .codex-plugin/plugin.json (`./skills`). Observation only; whether the host needs it there is UNVERIFIED.
- skills/freehand-mobile/SKILL.md frontmatter: keys=['description', 'name']; name='freehand-mobile' (folder `freehand-mobile`: match); description length=165 chars; single-line plain scalars, no quotes
- Largest file: skills/freehand-mobile/references/workstation-relay.md (4069 bytes); files >100 KB: 0
- Files with BOM: none; CRLF: none; non-UTF-8: none; non-ASCII: ['skills/freehand-mobile/SKILL.md', 'skills/freehand-mobile/references/workstation-relay.md']
- Symlinks: none. Source file mtimes are 1969-12-31 (epoch 0) on all packaged files, typical of an extracted archive; noted, not known to matter.

## Excluded from copy

- `brainworks-freehand-mobile/0.1.2/skills/freehand-mobile/references/__pycache__/select_route.cpython-312.pyc` (excluded dir)
- `brainworks-freehand-mobile/0.1.2/skills/freehand-mobile/references/__pycache__/test_select_route.cpython-312.pyc` (excluded dir)

## Redacted in committed copy

- none
