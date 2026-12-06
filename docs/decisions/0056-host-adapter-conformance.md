# 0056: Host adapter conformance suite and host-terms check

## Context

Spec 024 User Story 5 asks for one conformance suite that runs against any
host adapter, a host-terms check over the core, and a second adapter that
needs no core change. FR-004 names the facts an adapter declares but not the
keys for its guide files, its host terms or its concurrent-subagent limit.
The spec doesn't settle how terms match, which files count as core, how the
core reaches an adapter's limits translator, which models the suite renders
with, or where the suite and a test-only adapter live.

## Decision

1. **New declaration keys.** `adapter.json` gets `guide_files` (the guide
   files in the order agents look for them; Claude Code:
   `["AGENTS.md", "CLAUDE.md"]`), `host_terms` (the vendor, the host's name,
   the model names of the shipped `models` and of the price rows' families,
   and the distinctive host tool names) and `max_concurrent_subagents`
   (Claude Code: 10). Host terms leave out tool names that are plain English
   or code words (`Read`, `Write`, `Edit`, `Glob`, `Grep`, `Task`, `Agent`,
   `Bash`) and `PowerShell`, a shell any core text may name. The existing
   `render.notes` template (`notes/{role}.md`) is the per-role host-notes
   declaration; a role without a file has no notes. Nothing in the core uses
   the guide files or the limit yet.
2. **Term matching.** Case-insensitive, and a term matches only when no
   letter or digit comes directly before or after it. So `claude` matches in
   `CLAUDE.md`, `claude-code` and `CLAUDE_CONFIG_DIR`, and `glob` doesn't
   match in `globals`.
3. **Core files.** Every file under `product/factory/bin/`,
   `product/factory/agents/` and `product/tests/` (fixtures included), plus
   `product/factory/dashboard.html`. Not core: `product/factory/hosts/`, the
   rendered folder `product/claude/`, `product/factory/config.json`,
   `product/factory/manifest.txt`, `product/docs/` and `product/evals/`. The
   terms are those of the shipped configuration's `host`, read with no local
   override. Core tests that need the rendered folder derive it: `product/`
   plus the active adapter's `render.host_folder` without its leading dot.
4. **Limits entry point.** An adapter with H9 has `limits_status.py` defining
   `translate(text)`, which returns `{"short": ..., "long": ...}` neutral
   windows. `factory_hosts.load_adapter` loads it like `run_log.py`, and
   `factory_hosts.limits_windows(adapter, data)` calls it, or returns `None`
   without H9. `factory_hosts.load_module(folder, stem)` loads either module.
   Limits fixtures are `tests/fixtures/limits-status/<case>.json` with the
   expected windows in `<case>.expected.json` next to it.
5. **Neutral models in the suite's render.** The suite renders the shared
   fixture definitions with `models` set to `model-small`, `model-medium` and
   `model-large`, so an expected render holds no shipped model name. Claude
   Code's `tests/fixtures/render/` switched to these names, and its own
   `test_render.py` renders with them too; the shipped models stay covered by
   `test_model_tiers.py` and the freshness check of `product/claude/`.
6. **Where they live.** The suite is `product/tests/test_host_conformance.py`.
   It runs against every adapter in `product/factory/hosts/` and every
   fixture adapter in `product/tests/fixtures/hosts/`, and reads host-format
   fixtures only from each adapter's own `tests/fixtures/`. The fixture
   adapter `neutral-host` declares H1 to H5 only; under a `tests` path it is
   never shipped nor installed. The declaration checker and the per-case
   checks are functions in the suite that return one problem line each,
   naming the adapter and the key or case. The run-log cases are the fixture
   folders holding an `expected.json`; `streamed`, `synthetic`,
   `wrapped-prompt`, `limit-error`, `api-error`, `bad-json` and `two-runs`
   are required with H8. Each expected warning is a text the matching
   warning holds, as the adapter's own run-log tests read it. The host-terms
   check is `product/tests/test_host_terms.py`.

## Consequences

- A new host is a new folder with an `adapter.json`, its modules and its
  fixtures; it is done when `tests.test_host_conformance` passes.
- A core file that names a host term fails the product tests with one
  `<path>:<line>: <term>` line per hit.
- `factory_hosts.load_adapter` now also imports an adapter's
  `limits_status.py` when it has one, and a run-log module missing a function
  gives `None` there instead of an error; the suite reports it.
- The Claude Code adapter's own tests keep what the suite doesn't cover: the
  finish hook, permissions, model tiers, the limits recorder's printed line
  and snapshot, the `bad-shape`, `no-meta` and `no-agent-type` cases and the
  host-notes content. Its whole-render comparison moved into the suite.
