# COPY_NOTES: unified-relay-candidate

- Source: WSL Ubuntu, user bbw-worker: `/home/bbw-worker/brainworks-unified-relay-candidate-20261213/`
- Copied: 2026-12-14, read-only. Nothing was changed at the source.
- Source top level contains only `evidence/` and `freehand/`. There were no top-level README, notes, *.md or *.txt files to copy.

## Copied
- `evidence/` with structure preserved: 1294 files (~9.1 MB). Every file is text: json, ndjson, plain text/markdown, python, diff and xml. 178 of them are zero-byte files, which `file` reports as "binary" only because they are empty. They were kept for structural fidelity.
- `freehand-unpushed.patch`: `git format-patch --stdout 8c85ea3..HEAD` from the `freehand/` checkout (2 commits).
- `freehand-uncommitted.diff`: `git diff HEAD` (empty, no tracked changes), plus the untracked file list and the full contents of the one small untracked text file.
- `FREEHAND_CHECKOUT.md`: checkout state (branch, HEAD, remotes, log, status).

## Skipped
| Path | Reason |
|---|---|
| `freehand/` (the full checkout) | By instruction, it was not copied whole. Only the patch, the diff and the state summary were captured. |
| `evidence/9fa50a72cea3dc195a2613d242b7ec11/test_native_followthrough_qualcurrent` | Symlink with an absolute WSL path, pointing at the sibling `test_native_followthrough_qual0` (which was copied). It would dangle on Windows. |
| `evidence/a4223b009259ce92132ffdada3da0e40/test_native_followthrough_qualcurrent` | Same as above: a symlink to the sibling `test_native_followthrough_qual0`. |

No binary files were found in `evidence/`, so none were skipped for that reason.

## Redactions
| File | Key / location | Action |
|---|---|---|
| `freehand-unpushed.patch` | `From:` author email header, both patches (lines 2 and 76) | The gmail address was replaced with `REDACTED-EMAIL`. |

## Scan results not redacted (not secrets)
- `api_key_env: "H2_TEST_KEY"` and `auth: "api_key"` in evidence: these are env-var names and mode labels, not values. The `"test-key"` value in the test code is a fixture literal.
- `127.0.0.1:34907/v1` and `127.0.0.1:40549/v1`: ephemeral test-server URLs with no secret path segment.
- The long hex values are content hashes: keys `h`, `sha`, `frame`, `transcript_sha`, `src_hash`, `candidate`, `baseline`, and file-hash maps.
- `authorization` hits are prose from the PE/Code Aid doctrine text embedded in mission files.
- `sk-` hits are substrings of ordinary words (for example "task-"). No real key-shaped values (sk-…, ghp_, github_pat_, xox*, AKIA, PRIVATE KEY) were found.
