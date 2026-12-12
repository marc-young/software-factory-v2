# 0162: Export a job as OpenTelemetry spans

## Context

Issue #162 asks for an optional export of a job as OpenTelemetry spans. Spec
027 fixes the setting, the span tree, the id formula, the pinned convention
version and the outputs. A few details are not settled there.

## Decision

1. **Own time parser.** `unix_nanos` parses ISO 8601 with a regular expression
   and builds integer nanoseconds, not with `datetime.fromisoformat`, which in
   Python 3.10 refuses a trailing `Z` and more than six fraction digits.
   Fractions longer than nine digits are cut to nanoseconds. An offset may be
   written with or without its colon.
2. **Attribute types.** `factory.cost_usd` and `factory.machine_seconds` are
   always `doubleValue` (an int cost of `3` becomes `3.0`), so one attribute
   has one type across spans. A non-finite number is left out. `turns`,
   `tool_calls`, `factory.round` and the usage counts are `intValue`. A usage
   category whose value is not an int is left out of the sums and of the
   `factory.usage.*` attributes.
3. **Attribute order.** Run span attributes follow the order in the spec's
   list: operation, provider, agent name, agent id, model, input tokens, output
   tokens, the usage categories in the row's order, then the `factory.*`
   fields. `gen_ai.usage.input_tokens` is left out when the row has no input
   category.
4. **Span name without an agent.** A row whose `agent` is missing or not a
   non-empty string gets the name `invoke_agent`.
5. **Event-log and run-log warnings.** The warnings of `read_events` and the
   note of `read_runs` are printed on stderr as `factory_otel: <job>: <text>`;
   the export goes on.
6. **Unknown job when off.** With the export off the tool resolves no job, so
   `OTEL: off` is printed even for a job that doesn't exist.
7. **The temporary file** is `.<job id>.<random>.tmp` in the output folder,
   made with `mkstemp`; any `OSError` in the folder write removes it.
8. **Post failures.** The reason is `HTTP <code> <reason>` for an HTTP error,
   `HTTP <code>` for any other non-2xx answer, and the connection error's text
   otherwise. A redirect is refused by a redirect handler that returns none,
   so it shows as `HTTP 3xx`.
9. **Usage.** An empty argument or one that starts with `-` is wrong usage,
   like a missing or extra argument.

## Consequences

- A second export of the same job folder gives the same bytes, whatever the
  time zone of the run records.
- Collectors see one stable type per attribute key.
- Adding output categories other than `output` to a host's usage categories
  counts them as input tokens, as spec 008 FR-012's input-side sum does.
