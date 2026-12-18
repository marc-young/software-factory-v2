# 0223: The Gate and the updater share their upstream names through the configuration module

## Context

The updater (`factory_update.py`) imports the Gate at the top for its
factory-owned files (021 FR-002) and its `GateError`. The Gate's applied-step
allowance (005 US6) needs the updater's pin path, changelog path, short SHA
length, regular file modes, old-pin pattern, default upstream and
`upstream_url()`. Because the updater already imported the Gate, the Gate
reached those names through `allowance_names()`, which ran `import
factory_update` inside a function. That was the only function-level
`factory_*` import in `factory/bin/`: a hidden upward dependency that a
reader of the Gate's imports doesn't see.

Issue #223 offered two options: move the updater's names down (option A), or
move the Gate's factory-owned-files section down (option B), both into an
existing lower module.

## Decision

Option A. The names move into `factory/bin/factory_config.py`, which every tool
already imports and which imports no factory module:

| Name | Was in | Now in |
| --- | --- | --- |
| `DEFAULT_UPSTREAM` | `factory_update` | `factory_config` |
| `PIN` | `factory_update` | `factory_config` |
| `CHANGELOG` | `factory_update` | `factory_config` |
| `SHORT` | `factory_update` | `factory_config` |
| `REGULAR_MODES` | `factory_update` | `factory_config` |
| `HEX` | `factory_update` | `factory_config` |
| `upstream_url` | `factory_update` | `factory_config` |

Why A and not B: option B would also have moved the error that
`permission_settings` raises. That error is `GateError`, which the Ledger, the
next-action tool, the nudge and the updater all catch; moving or splitting it
touches far more callers than A. Option A moves only constants and one small
function that reads configuration, which is what `factory_config` is for.
`factory_changelog` stays a pure parser that does no I/O.

- Each name is defined once, in `factory_config`. The updater binds its old
  names to the same objects at the top (`PIN = factory_config.PIN`,
  `upstream_url = factory_config.upstream_url`, and so on), so its own code
  and the installer, the diagnosis tool and the health tool that read
  `factory_update.PIN`, `SHORT`, `DEFAULT_UPSTREAM` or `upstream_url` keep
  working unchanged. The job core's own `CHANGELOG` (the file whose
  `#PRNUM` heading the Ledger numbers) is the same path, so it binds
  `factory_config.CHANGELOG` too instead of repeating the string.
- The Gate reads `factory_config.PIN`, `CHANGELOG`, `SHORT`, `REGULAR_MODES`,
  `HEX` and `upstream_url` directly. `allowance_names()` and the `update`
  parameters of `pin_at`, `changelog_at`, `settings_at` and `allowed_change`
  are gone. The Gate no longer imports the updater at all; the updater still
  imports the Gate, so the dependency points one way.
- `upstream_url` can't raise `factory_update.UpdateError` from below the
  updater, so it raises `factory_config.ConfigError` with the same message
  (`upstream_url must be a non-empty string, found <value>`). Each caller
  catches it: the updater's `main` already caught `ConfigError` and prints the
  same `factory_update: ...` line with exit 2; the Gate's `allowed_change`
  turns it into `NoAllowance(str(e))`; the diagnosis tool's `forge_repo` turns
  it into `Refusal(f"no usable upstream URL: {e}")` and now calls
  `factory_config.upstream_url` directly.
- Patch targets follow ADR 0215 item 7: a test patches the module that looks
  a name up. `upstream_url` looks up `DEFAULT_UPSTREAM` in `factory_config`,
  so the tests patch `factory_config.DEFAULT_UPSTREAM`; patching the updater's
  binding would change nothing.
- A new test in `tests/test_ledger_layers.py` fails when any `*.py` file
  directly in `factory/bin/` imports a `factory_*` module inside a function,
  method or lambda.

## Consequences

- No tool imports upward from inside a function, and the test keeps it so.
- Specs 001, 005 and 021 say where the shared names live.
- A future change to the default upstream or the pin path is made once, in
  `factory_config`; patching the updater's re-bound name in a test has no
  effect on `upstream_url`.
- ADR 0044 and ADR 0050 describe the old arrangement; they are history.
