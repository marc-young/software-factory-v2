# Changelog

Changes that installed projects must act on, newest first. Head each entry
`## #PRNUM: <title>`, with `### Applied steps` (permission allowlist entries
and ignore lines, which the updater makes) and `### Manual steps` (anything
else). The updater reads the entries newer than a project's pin.

## #166: Run summaries with the orchestrator's usage

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #167: Export a job as OpenTelemetry spans

### Applied steps
- allow `Bash(python3 -B factory/bin/factory_otel.py:*)`
- allow `Bash(python -B factory/bin/factory_otel.py:*)`

### Manual steps
- Nothing to do unless you want the export: it is optional and off by default. To turn it on, add `"otel_export": "<folder or http(s) URL>"` to `factory/config.local.json` on the base branch, then run `python3 -B factory/bin/factory_otel.py <job>`.

## #150: Builder host note: later rounds, existing files and waiting

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #138: Builder host note: read before editing

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.
