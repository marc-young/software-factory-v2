# 0217: Specs govern the host adapter's Python files

## Context

Issue #217: the spec governance check (ADR 0135) requires a governing spec
only for files under `factory/bin/` and `factory/agents/`. The active host
adapter's Python files (`run_log.py`, `finish_hook.py`, `limits_status.py`
directly in `factory/hosts/claude-code/`) ship and carry behavior that specs
describe, but no spec listed them, so the diff rule never saw them change.

Constitution XIII says only the host adapter knows which host the factory
runs in. Spec 024 (host adapter) is the one spec allowed to name the host and
already names the adapter folder; the other specs must stay host-neutral, and
the check lives in `tests/`, where the host-terms check forbids host terms.

## Decision

1. **List the paths in spec 024's `**Governs**:` line.** The three files are
   added to spec 024's existing line as backticked paths. There is no
   per-adapter spec and no pattern syntax in `**Governs**:` lines: the
   parser, its malformed-path rules and the "governed path exists" rule work
   unchanged. Specs 005, 008 and 018 don't list them, because that would put
   host paths into specs that must name no host.
2. **The check stays host-neutral.** The staleness rule covers every tracked
   file whose path is `factory/hosts/<adapter>/<name>.py`, for every adapter
   folder, matched by that path pattern, never by an adapter name. The check
   and its tests name no adapter; the fake repositories use a made-up adapter
   folder. This keeps constitution XIII: the host is named only in spec 024.
3. **Only Python files directly in the adapter folder.** Every such file ships
   today (it is in the manifest), while the adapter's `tests/` subfolder,
   fixtures and non-Python files (`adapter.json`, `install.md`,
   `settings.json`, `notes/`) don't ship or are data and declarations, not
   behavior. Matching the folder level keeps the check free of a manifest
   read. The test-only fixture adapter under `tests/fixtures/hosts/` is not
   covered.

## Consequences

- A change to one of the three adapter files now needs a spec 024 change in
  the same branch, or a `No spec change needed: <reason>` line in the build
  report.
- A branch that adds a new adapter, or a new Python file directly in an
  adapter folder, must add `**Governs**:` entries for its Python files (in
  spec 024) in the same branch, or the check fails with
  `<path>: no spec governs it`.
- A future shipped Python file in an adapter subfolder would not be covered;
  widening the rule then is a separate change.
