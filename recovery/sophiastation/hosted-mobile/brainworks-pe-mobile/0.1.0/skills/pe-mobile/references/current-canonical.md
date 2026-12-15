# Live canonical source and provenance

Observed directly on Desktop91 on December 8, 2026:

- Pointer: `C:\Users\diema\Documents\Baileys Brainworks\Architecture\PE_CURRENT.json`
- Pointer version: `0.2.17`
- Canonical: `C:\Users\diema\Documents\Baileys Brainworks\Apps\brainworks-pe-chat\current\skills\pe-drive\references\PE_DRIVE_V0_2_17_CANONICAL.md`
- Expected and actual SHA-256: `4641f9725e3ab05eb93d83731cecb33f8d0c6f3b5e3b7c045b552b2d7f53d4d8`
- Canonical bytes: 43,423; pointer and file hash matched.
- Desktop skill inspected: `C:\Users\diema\plugins\brainworks-pe-chat\skills\pe-drive\SKILL.md`, desktop package version `0.3.0+pe-gate-20261015`.

These observations are provenance, not a permanently pinned current version. The mobile package intentionally does not embed a stale copy of the canonical rulebook or the local hooks.

## Read-only live verification

Use an already authorized Remote Desktop Commander connection if available. Resolve Desktop91 by its actual name from list_devices. Use a read-only terminal call on that device; the following is a bounded PowerShell example. Read the full canonical using the actual file reader with paging, after confirming the hash and expected file. Never infer omitted sections from headings. A changed valid canonical hash is a reason to read the new lineage, not a reason to overwrite the pointer.

```powershell
$p=Join-Path $HOME 'Documents\Baileys Brainworks\Architecture\PE_CURRENT.json'
$j=Get-Content -LiteralPath $p -Raw | ConvertFrom-Json
$c=$j.canonical_path
if (!(Test-Path -LiteralPath $c -PathType Leaf)) { throw 'Canonical file missing' }
$actual=(Get-FileHash -LiteralPath $c -Algorithm SHA256).Hash.ToLower()
if ($actual -ne $j.canonical_sha256) { throw 'Canonical hash mismatch' }
[ordered]@{pointer=$p;version=$j.version;canonical_path=$c;sha256=$actual;bytes=(Get-Item -LiteralPath $c).Length} | ConvertTo-Json -Compress
```

The existing desktop plugin's own local MCP runner, lifecycle hooks and governor are not exported as mobile tools. Only use live binding tools actually exposed by the host. Do not call a mutating binding tool as a Canary test, create alternate pursuit state, read credentials, or bypass an unavailable/disabled connector. If the remote connection is absent, the advisory skill is still available but cannot assert that the current canonical rules or durable state were loaded.
