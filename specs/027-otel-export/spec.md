# Feature Specification: OpenTelemetry export

**Feature Branch**: `027-otel-export`
**Created**: 2026-12-12
**Status**: Draft
**Depends on**: 002, 008, 024
**Governs**: `factory/bin/factory_otel.py`

## Overview

The OpenTelemetry export turns one job into trace data that any OTLP
collector or trace viewer can read: one job span, one span per round and one
`invoke_agent` span per agent-run row (008), under the GenAI semantic
conventions. A person runs it by hand. It only reads what the Ledger wrote
(002, 008), and it is off unless a project turns it on.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Export one job as OTLP/JSON spans (Priority: P3)

**Independent Test**: a fixture job folder with an event log, an agent-run
log and a gate record, the fixture adapter, temporary configuration files, a
temporary output folder and a fake endpoint on `127.0.0.1`. Check the output
bytes against an expected export, the span tree, the ids and the error lines.

**Acceptance Scenarios**:

1. **Given** no `otel_export` setting, or `null`, **When** the export runs for
   any job, **Then** it prints `OTEL: off` and exits 0. It loads no adapter,
   reads no job file, writes no file and makes no network call.
2. **Given** an `otel_export` value that is neither a folder path nor an
   `http://` or `https://` URL with a host and no user info (a number, an
   empty string, `ftp://h`, `https://user:pw@h/v1/traces`), **Then** it prints
   `factory_otel: otel_export must be a folder path or an http:// or https://
   URL without user info, found <JSON of the value>` and exits 1.
3. **Given** the export is on and the active adapter declares no
   `genai_provider` (024 FR-004), **Then** it prints `factory_otel: host
   <name> declares no genai_provider` and exits 1.
4. **Given** a job, **When** the export runs, **Then** it reads the job's
   event log, its agent-run log, `stage` from its job record and the `GATE:`
   word of each round's gate record, as data only, never executing, sourcing
   or evaluating them.
5. **Given** an agent-run row whose `start` or `end` doesn't parse, or whose
   `id` is not a non-empty string, **Then** that row is left out with one line
   `factory_otel: <job>: skipped run <id as JSON>: <reason>`, and the export
   goes on. An event whose `time` doesn't parse is ignored.
6. **Given** a job with no parseable event time and no kept row, **Then** it
   prints `factory_otel: <job>: nothing to export` and exits 1.
7. **Given** the same job folder, **When** the export runs twice, **Then** both
   exports are the same bytes.
8. **Given** a folder setting, **Then** it writes `<folder>/<job id>.json`
   through a temporary file in that folder (a relative folder is under the
   project root), prints `OTEL: <job id>: <n> spans -> <path>` and exits 0. A
   failed write leaves no temporary file, prints `factory_otel: <job>: cannot
   write <path>: <reason>` and exits 1.
9. **Given** an endpoint setting, **Then** it posts the same bytes to the URL
   with `Content-Type: application/json`, prints `OTEL: <job id>: <n> spans
   -> <url>` and exits 0. An HTTP error, a status outside 200–299 (a redirect
   included), a timeout or a refused connection prints `factory_otel: <job>:
   post to <url> failed: <reason>` and exits 1.
10. **Given** any failure (wrong arguments, an unknown job, a configuration or
    adapter error, or any of the above), **Then** it prints one line on stderr
    and exits non-zero, never a stack trace, and writes nothing into the job
    folder or outside the configured output folder.

### Edge Cases

- Rows written before 008 FR-012 lack some fields: their spans just have fewer
  attributes.
- A row with a null round hangs under the job span.
- A round that only events name (no runs) still gets its span.

## Requirements *(mandatory)*

- **FR-001**: The setting is the optional `otel_export` (001 FR-006): absent
  or `null` is off; a string with an `http` or `https` scheme
  (case-insensitive), a non-empty host and no user info is an endpoint; any
  other non-empty string without `://` is a folder path. The export validates
  it, not the configuration loader.
- **FR-002**: The run is `factory_otel.py <job>`, a job id or an issue number.
  It exports one job per call.
- **FR-003**: **Span tree.** Every span has `kind` 1 (INTERNAL).
  - The job span, `job <id>`, has no parent; it runs from the earliest to the
    latest of every event time and kept row start and end. Attributes:
    `factory.job.id`, and `factory.job.stage` when the job record has a string
    `stage`.
  - One round span, `round <N>`, per distinct integer N ≥ 1 that an event's or
    a kept row's `round` names, under the job span; it runs from the earliest
    to the latest of that round's event times and row starts and ends.
    Attributes: `factory.round`, and `factory.gate` when the round's gate
    record has a `GATE:` word.
  - One run span, `invoke_agent <agent>`, per kept row, under its round's span,
    or under the job span when its round is not an integer ≥ 1; it runs from
    the row's `start` to its `end`. Attributes, each only when its source
    field is present with the right type: `gen_ai.operation.name`
    (`invoke_agent`), `gen_ai.provider.name` (the adapter's
    `genai_provider`), `gen_ai.agent.name` (`agent`), `gen_ai.agent.id`
    (`id`), `gen_ai.request.model` (`model`), `gen_ai.usage.input_tokens`
    (the sum of every usage category except `output`),
    `gen_ai.usage.output_tokens` (`usage.output`), `factory.usage.<category>`
    per usage key, and `factory.round`, `factory.cost_usd`, `factory.turns`,
    `factory.tool_calls`, `factory.machine_seconds` and `factory.end_kind`. A
    run that ended with `limit`, `api-error` or `interrupted` has status
    `{"code": 2, "message": <end_kind>}`; any other run has no status.
- **FR-004**: **Ids.** The `traceId` is the first 32 lowercase hex characters
  of the SHA-256 of the UTF-8 bytes of `factory-trace:<job id>`. A `spanId`
  is the first 16 of the SHA-256 of `factory-span:<job id>:job`,
  `factory-span:<job id>:round:<N>` or `factory-span:<job id>:run:<run id>`.
  `parentSpanId` uses the same ids.
- **FR-005**: **Pinned conventions.** The export pins the GenAI semantic
  conventions at `1.37.0`, held in one named constant, and the scope's
  `schemaUrl` is `https://opentelemetry.io/schemas/1.37.0`.
- **FR-006**: **Document.** OTLP/JSON: one resource with only `service.name`
  = `software-factory`, one scope named `software-factory`. Times are
  `startTimeUnixNano` and `endTimeUnixNano` as decimal strings, in UTC. Values
  are `stringValue`, `intValue` (a decimal string), `doubleValue` or
  `boolValue`; a boolean is never an int. Span order: the job span, then each
  round in ascending order followed by its run spans in agent-run-log order,
  then the run spans with no round, in log order. The bytes are the JSON with
  2-space indent, non-ASCII kept, a trailing LF, UTF-8.
- **FR-007**: **Outputs.** A folder export writes `<folder>/<job id>.json`
  atomically, creating the folder when needed. An endpoint export posts with
  the standard library only, a 10-second timeout, no redirect and no auth
  header. Neither retries.
- **FR-008**: The tool names no host, vendor, model or host tool (024 User
  Story 5); the provider name comes only from the adapter.

## Success Criteria *(mandatory)*

- **SC-001**: A person can load a job's export into a trace viewer and see its
  rounds and agent runs on a time line, with tokens and cost per run.

## Assumptions

- Agent-run rows keep only per-run totals, so there are no tool-call or
  model-call spans.
- Turning the export on is a human edit of the project's local configuration;
  no agent runs the tool.
