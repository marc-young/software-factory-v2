# Feature Specification: Layered configuration

**Feature Branch**: `001-layered-configuration`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: none
**Governs**: `factory/bin/factory_config.py`, `factory/config.json`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Project changes only the settings it needs (Priority: P1)

The factory ships a complete default configuration, which an update replaces.
A project writes an optional local configuration with only the keys it
changes. Every factory tool reads the merged result, so a project's tailoring
survives updates.

**Why this priority**: every other tool reads configuration.

**Independent Test**: write a shipped config and a local config with one nested
key, load the configuration, and compare the result with the expected merge.

**Acceptance Scenarios**:

1. **Given** a shipped `ports` of `{base: 5100, step: 10}` and a local
   `ports: {base: 6100}`, **When** the configuration loads, **Then** `ports` is
   `{base: 6100, step: 10}`.
2. **Given** a shipped `protected_paths` list and a local list, **When** it
   loads, **Then** the local list replaces the shipped one whole.
3. **Given** a local scalar, or a local `null`, **When** it loads, **Then** that
   value replaces the shipped value.
4. **Given** a local key the shipped config doesn't have, **When** it loads,
   **Then** the key is added.
5. **Given** no local config file, **When** it loads, **Then** the result
   equals the shipped config.
6. **Given** a local `routing` override, **When** the Router runs, **Then** it
   uses the override (all tools go through the same loader).

---

### User Story 2 - Bad configuration fails cleanly (Priority: P1)

A broken configuration stops a tool with one line that names the file and the
problem, never with a stack trace.

**Independent Test**: feed each kind of broken file to a tool and check the
single error line and the non-zero exit.

**Acceptance Scenarios**:

1. **Given** local config that isn't valid JSON, or isn't UTF-8, or can't be
   read, **When** any tool loads it, **Then** it exits non-zero with one line
   naming the file and the reason.
2. **Given** local config that is valid JSON but not an object, **When** it
   loads, **Then** it fails, naming the type it found.
3. **Given** a merged `protected_paths` that isn't a list of strings (a `null`
   included), **When** it loads, **Then** it fails cleanly. The Gate in
   particular never crashes on it.
4. **Given** `merge_gate` absent, `"changed"` or `"always"`, **When** it loads,
   **Then** it loads. **Given** any other value, **Then** it fails, quoting the
   value. The same holds for `gate_checks_mode` with `"full"` or `"auto"`: the
   Gate in particular exits 2 on any other value before it runs any check.
5. **Given** a `host` that names no installed adapter, **When** it loads,
   **Then** it fails, listing the installed adapters (024).
6. **Given** a `models` mapping that lacks a tier, or a price row with a field
   that isn't one of the active adapter's usage categories, **When** it loads,
   **Then** it fails, naming the tier or the field.

### Edge Cases

- The local file exists but is empty: invalid JSON, so it fails cleanly.
- The merge never changes either input. Loading twice gives the same result.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The factory MUST have one shipped configuration that holds every
  setting below, and MAY have one project-owned local configuration.
- **FR-002**: The merge MUST work like this: when both sides hold an object,
  the objects merge key by key, recursively. Any other local value (list,
  scalar, null) replaces the shipped value whole.
- **FR-003**: Every tool MUST read configuration only through the shared
  loader, never by reading the shipped file alone.
- **FR-004**: The loader MUST check what FR-005 lists, and on any failure exit
  non-zero with one line prefixed by the calling tool's name.
- **FR-005**: The loader MUST check: both files are UTF-8 JSON; the local file
  is an object; `protected_paths` is a list of strings; `merge_gate`, when
  present, is `changed` or `always`; `gate_checks_mode`, when present, is
  `full` or `auto`; `host` names an installed adapter;
  `models` maps each of `small`, `medium` and `large`; and every price row's
  fields are usage categories of the active adapter (024 FR-004).
- **FR-006**: The shipped configuration MUST define these settings, with these
  defaults:

  | Setting | Default | Meaning |
  |---|---|---|
  | `concurrency` | 1 | Jobs that may hold a running slot at once |
  | `max_rounds` | 3 | Build rounds per job before a human is asked |
  | `base_branch` | `main` | Branch jobs start from and merge into |
  | `merge_method` | `merge` | `merge`, `squash` or `rebase` |
  | `labels.queue` | `factory` | Marks an issue for the factory |
  | `labels.needs_info` | `factory:needs-info` | The factory asked the author |
  | `labels.needs_human` | `factory:needs-human` | A human must decide |
  | `host` | `claude-code` | The active host adapter (024) |
  | `models` | `{small: haiku, medium: sonnet, large: sonnet}` | Model tier → host model (024) |
  | `routing` | low → code: small; medium → code: medium; high → code: medium | Risk → reviewers and tiers |
  | `surface_reviewers` | ui → ux: medium, ui: small; security → security: large | Surface → extra reviewers |
  | `protected_paths` | the permission settings, the checks script, the shipped config | Extra patterns no branch may modify or delete |
  | `ports` | `{base: 5100, step: 10}` | Ports for dev servers per job |
  | `prices_usd_per_mtok` | a price row per host model id | One USD-per-million-tokens field per usage category of the active adapter (on Claude Code: `input`, `output`, `cache_write_5m`, `cache_write_1h`, `cache_read`) |
  | `merge_gate` | `changed` (absent) | `always` re-runs the gate before every merge |
  | `gate_checks_mode` | `full` (absent) | How the Gate and the merge gate run the project checks: `full` asks for every check; `auto` leaves the mode to the checks script (005 US4) |
  | `health` | `{window: 30, min_count: 3, min_jobs: 2, max_open_proposals: 2, loop_threshold: 5}` (absent) | Thresholds for 019 |
  | `run_copies` | `{prompt_chars: 2000, text_chars: 500, file_bytes: 65536, job_bytes: 1048576}` (absent) | Run-copy limits for 008 |
  | `stuck_runs` | `{elapsed_seconds: 5400, idle_seconds: 900}` (absent) | Stuck-run thresholds for 008 and 017 |
  | `upstream_url` | absent | Overrides the default upstream for 021, 019, the Gate's applied-step allowance (005 US6) and the spec writer's overlap check (012) |
  | `otel_export` | absent | Turns on the OpenTelemetry export (027): a folder path or an http(s) endpoint URL |
  | `test_changes` | absent | `{paths, test, skip, assertion}`: the test files and the lines that define, skip and assert a test, so the gate record lists test changes (005 US8); optionally `run_base_tests` (a boolean, default `false`), so the Gate also runs the base branch's tests (005 US9) |

### Key Entities

- **Shipped configuration**: complete defaults. Replaced by updates. The Gate
  protects it.
- **Local configuration**: the project's overrides. Project-owned. The Gate
  protects it, additions included.

## Success Criteria *(mandatory)*

- **SC-001**: Every merge scenario above holds in an automated test.
- **SC-002**: No configuration error anywhere in the factory prints a stack
  trace.

## Assumptions

- The reference README says the default concurrency is 3, but the shipped
  config holds 1. This spec follows the shipped config: start careful, and the
  project raises it locally.
- Routing and agent definitions name tiers, never host models. `models` and
  the price rows are the only settings that name host models, so they are the
  only settings that change when the host changes. Price rows use full model
  ids, because run records carry full ids (024 FR-006).
- The configuration module also holds the shared shell lookup
  (`factory_config.find_shell`), used by the Gate, the finish nudge (005) and
  the Ledger's metrics script (009). Every tool already imports the module, and
  it imports no other factory module, so no tool imports another tool for it.
- For the same reason it holds the upstream names the updater (021) and the
  Gate's applied-step allowance (005 US6) share: the pin path, the changelog
  path, the short SHA length, the regular file modes, the old-pin pattern, the
  default upstream and `factory_config.upstream_url` (`--from`, else
  `upstream_url` from config, else the default; a bad value raises the
  configuration error). So the Gate never imports the updater (ADR 0223).
