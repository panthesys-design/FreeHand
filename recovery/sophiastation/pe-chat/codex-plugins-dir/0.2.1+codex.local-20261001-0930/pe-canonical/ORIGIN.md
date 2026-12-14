# PE canonical read by this plugin's hooks

hooks/common.mjs resolves the canonical via a pointer file (env BRAINWORKS_PE_CURRENT, else the hard-coded default):

- Pointer (DEFAULT_PE_CURRENT): C:\Users\Sophia\Documents\Baileys Brainworks\Architecture\PE_CURRENT.json -> copied here as PE_CURRENT.json
- pointer.canonical_path: C:\Users\Sophia\.codex\plugins\brainworks-pe-chat\skills\pe-drive\references\PE_DRIVE_V0_2_17_CANONICAL.md -> copied here as PE_DRIVE_V0_2_17_CANONICAL.md
  (sha256 4641f9725e3ab05eb93d83731cecb33f8d0c6f3b5e3b7c045b552b2d7f53d4d8, matches pointer.canonical_sha256)
- pointer.registry_path: C:\Users\Sophia\Documents\Baileys Brainworks\Architecture\PE_RULE_REGISTRY_v0_2_17.json -> copied here as PE_RULE_REGISTRY_v0_2_17.json

Env overrides BRAINWORKS_PE_CURRENT / BRAINWORKS_PE_CANONICAL / BRAINWORKS_PE_REGISTRY were not set in the observing shell; whether the Codex host sets them is UNVERIFIED.
Observed 2026-12-14. All three installed copies share the same hooks/common.mjs default, so they resolve the same canonical.
