# 0001: Configuration loader and adapter registry

## Context

Spec 001 asks for one shipped configuration, an optional project-owned local
configuration merged over it, and one shared loader that every tool uses
(FR-001 to FR-005). It leaves the file names and the loader's location open.

The loader must also check that `host` names an installed adapter and that
every price row field is a usage category of the active adapter (FR-005).
Adapters come from spec 024, which isn't built yet, so nothing in the product
can tell the loader which adapters exist. Tests must be able to replace that
knowledge with a fake.

`product/` is promoted to the repository root later (REBUILD.md), so its
layout should make promotion a plain move.

## Decision

- **Layout.** The product mirrors the reference layout in `specs/README.md`:
  - `product/factory/config.json`: the shipped configuration;
  - `product/factory/config.local.json`: the optional local configuration,
    which the product never creates;
  - `product/factory/bin/factory_config.py`: the shared loader;
  - `product/factory/hosts/<name>/`: one folder per installed adapter.
- **Module-relative paths.** The loader resolves its default paths from its
  own file (`<factory dir>/config.json`, `<factory dir>/config.local.json`,
  `<factory dir>/hosts/`), never from the current directory, so a tool works
  from any working directory.
- **Interface.** `load(tool, shipped_path=None, local_path=None,
  registry=None)` returns the merged, validated configuration or raises
  `ConfigError`, whose message is the single line `<tool>: <file>:
  <problem>`. `load_or_exit(...)` is what tools call: it prints that line to
  stderr and exits with status 1. Checks on the merged result blame the local
  file when it holds the failing top-level key, and the shipped file
  otherwise.
- **Registry seam.** The loader learns the installed adapters through one
  replaceable object with two methods: `installed()`, the sorted adapter
  names, and `usage_categories(name)`. The default, `HostRegistry`, treats
  `<factory dir>/hosts/<name>/` as an installed adapter named `<name>` when
  it holds `adapter.json`: a UTF-8 JSON object whose `usage_categories` is an
  array of strings. A malformed `adapter.json` fails loading with one line
  naming that file. Tests pass a fake registry; spec 024 extends
  `adapter.json` with the rest of its FR-004 declarations.
- **The default host before an adapter exists.** No adapter ships yet, so
  loading the shipped configuration through the default registry fails with
  `host "<default host>" names no installed adapter; installed: none`. There
  is no special case for the default host: an unknown `host` fails, as spec
  024 FR-008 asks.

## Consequences

- Promotion moves `product/factory/` to the root `factory/` without changing
  the loader.
- Tools in `bin/` import the loader as a sibling module (`import
  factory_config`). A tool that imports it should set
  `sys.dont_write_bytecode` first, so the import leaves no cache behind.
- Part of spec 024's on-disk format (`hosts/<name>/adapter.json` with
  `usage_categories`) is fixed ahead of 024. That spec builds on it or
  replaces the registry behind the same two methods.
- Until spec 024 installs an adapter, no product tool can load the shipped
  configuration. No product tool reads configuration yet, so nothing breaks;
  the first adapter makes the default load succeed.
