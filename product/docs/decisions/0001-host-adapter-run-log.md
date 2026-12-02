# 0001: Host adapter layout and the neutral run log

## Context

Spec 024 US2 asks for the first part of the host adapter: translating the
host's subagent run records into neutral run records (FR-006), behind a
capability check (H8). The spec fixes what a record holds, but leaves open
where the adapter lives, how the core reaches it, how the gate runs the
adapter's own tests, and two readings of the host data: when a run counts as
finished, and what a tool call of an unmapped host tool looks like. The gate's
checks (`factory/checks.sh`) only discover tests in `product/tests/`, and a job
can't change them.

## Decision

1. **Adapter folder and name.** Each adapter is a folder
   `product/factory/hosts/<name>/`, named after the `host` setting's value
   (001). The shipped one is `claude-code`. Its FR-004 declarations are plain
   data in `adapter.json`: `name`, `capabilities`, `usage_categories`,
   `tool_classes`, `host_home` (`env`, `default`), `run_records` (`folder`,
   `project_key`, `transcripts`, `meta`) and `prompt_wrappers` (the US2.4
   prefixes). Its translator is `run_log.py`, exposing
   `read_run_log(project_root, env=os.environ)`, which returns
   `(records, warnings)` and never raises for bad host data.
2. **Neutral entry point.** `product/factory/bin/factory_hosts.py` is
   host-neutral. `load_adapter(name, hosts_dir)` reads the folder's
   `adapter.json` and loads `run_log.py` by file path (the folder name has a
   hyphen, so it isn't an importable package), and returns an `Adapter` with
   `name`, `declarations`, `capabilities` and `read_run_log`.
   `run_log(adapter, project_root, env=None)` returns a `RunLog` with
   `available`, `records` and `warnings`. Without H8 it returns
   `available=False` and empty lists, without calling the translator. Any
   object with `capabilities` and `read_run_log` is an adapter, so core tests
   pass a fake one. Choosing the adapter from configuration (FR-008) is left
   to a later issue.
3. **How adapter tests are discovered.** Adapter tests and their raw host
   fixtures live in `product/factory/hosts/<name>/tests/`. The neutral module
   `product/tests/test_host_adapters.py` implements unittest's `load_tests`
   protocol: it loads every `hosts/*/tests/test_*.py` by file path and adds its
   tests, so the gate's `python -B -m unittest discover -s tests -t .` runs
   them. `product/tests/__init__.py` exists because newer Python versions
   refuse a start directory that isn't a package when `-t` is given.
4. **When a run is finished.** The host's meta file has no completion flag. A
   record is `finished` when its last `agent` message has no `error` and
   either calls the hand-back tool (`SubagentHandback`) or has no tool calls.
   A run with no `agent` message, cut off mid-tool-use, or ended by an API or
   limit error is not finished. Spec 008's `interrupted` end depends on this.
5. **Unknown tool names.** A host tool that isn't in `tool_classes` (for
   example an external tool-server tool) keeps its host `name` and gets
   `class: null`, with no `path` or `command`. It isn't dropped, and no class
   is invented, since FR-003 fixes the seven classes.

Smaller readings of the host data, recorded here so they are easy to find:

- `agent` message ids are `message.id`, `prompt` ids are the entry `uuid`, and
  `tool` ids are the result's `tool_use_id` (also its `call_id`).
- Assistant entries sharing a `message.id` merge at the first entry's
  position. Their text blocks are joined with a newline, tool calls are kept
  once per id, and usage comes from the last entry.
- Usage with no `cache_creation` split counts all cache writes as 5-minute
  writes (the host's default lifetime). Missing or null token fields are 0.
- Timestamps are normalised to UTC with millisecond precision and a `Z`
  suffix, so records sort by `start` as strings. A timestamp without a zone is
  taken as UTC.
- When the host-home variable is unset, the default `~/.claude` is resolved
  against `USERPROFILE` (Windows) or `HOME` from the environment the caller
  passed, so tests can point it at a temporary folder.

## Consequences

- A second host is a new folder with its own `adapter.json`, `run_log.py` and
  tests. `load_tests` picks its tests up without a change to the core.
- Spec 001's configuration loader will call `load_adapter` with the `host`
  value. Until then, callers pass the adapter folder name.
- If the host adds a completion flag to its run records, the `finished` rule
  should switch to it, and the expected fixtures change with it.
- Measurement that groups calls by class must handle `class: null`.
- The adapter loader puts each translator module in `sys.modules` under a
  generated name (`factory_host_<name>_run_log`). Loading the same adapter
  again runs the module again and replaces that entry.
