# Feature Specification: Host adapter

**Feature Branch**: `024-host-adapter`
**Created**: 2026-11-28
**Status**: Draft
**Depends on**: 001
**Governs**: `factory/bin/factory_hosts.py`, `factory/bin/factory_render.py`, `factory/hosts/claude-code/finish_hook.py`, `factory/hosts/claude-code/limits_status.py`, `factory/hosts/claude-code/run_log.py`, `factory/agents/factory.md`

## Overview

The factory's core (the tools, the agents' instructions, the orchestrator's
instructions, the dashboard) is written once, in host-neutral terms. Everything
that depends on the agentic coding CLI the factory runs in lives in one **host
adapter**. The adapter does four things:

- **renders** the portable agent and orchestrator definitions into the files
  the host loads;
- **translates** the host's records of agent runs into the neutral run log that
  measurement reads (008);
- **translates** the host's usage-limit data into the neutral limits snapshot
  (018);
- **declares** the host's facts that the core needs: folders, guide files,
  token categories, denial phrases, limits and the mechanics of spawning,
  resuming and scheduling.

Exactly one adapter is active in an install, chosen by the `host` setting
(001). The factory ships one adapter, for Claude Code. Adding a host means
adding an adapter that passes the conformance suite (User Story 5), with no
change to the core.

The forge (GitHub) is not covered by this spec. It stays as 003 and 007
describe it.

## Host capabilities

What the factory needs from a host. **Required** capabilities must exist for
the factory to run. For an **optional** one, the spec that uses it says what
happens without it, and the dashboard and the docs say which ones are missing.

| # | Capability | Need | Used by | Without it |
|---|---|---|---|---|
| H1 | Load agent definitions from the project: a role with instructions, a tool allowlist, a model and an optional finish hook | required | 010 | — |
| H2 | Spawn a subagent of a given type in the background, with a prompt and optionally a model, and get a handle to it | required | 016 | — |
| H3 | Tell the orchestrator when a subagent finishes, without polling | required | 016 | — |
| H4 | A user-invoked command entry point (`/factory`) that runs the orchestrator's instructions in the session | required | 016 | — |
| H5 | File tools for reading, searching, editing and writing, and a shell | required | 010 | — |
| H6 | Resume a finished subagent with a new message, keeping its context | optional | 013, 016, 025 | The next-action operation spawns a new agent told it is resuming (025 US3.6). The builder loses its context between rounds. |
| H7 | Run a command when an agent tries to finish, able to block the finish once with a message | optional | 005 US3 | No builder nudge. The Gate still decides. |
| H8 | A record of each subagent run: its prompts, its messages with model and token usage, its tool calls and results, and whether it finished | optional | 008, 019, 023 | Cost is `n/a`, no agent-run rows are written, and health has no run data. The dashboard says measurement is off. |
| H9 | Usage-limit data for the session, delivered periodically | optional | 018, 017 | The resume planner falls back to 5 hours from now. The dashboard says the host reports no limits. |
| H10 | A one-shot prompt scheduled in the session, which can be listed and deleted | optional | 018 | No automatic restart after a limit. The docs say so. |
| H11 | A project permission allowlist, so unattended runs don't stop on prompts | optional | 022 | Unattended runs stop on permission prompts. The install guide says so. |
| H12 | Background shell tasks that the host tracks (for dev servers) | optional | 013, 014 | Agents start servers the host's way and must still stop only their own, by PID. |
| H13 | A headless run: a command that runs one prompt (`/factory run`) in a new non-interactive session, with the project's permission allowlist, waits for the subagents it starts, and exits | optional | 026 | No unattended runner. The install guide says scheduling is unavailable. |

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Agent definitions are written once, then rendered for the host (Priority: P1)

Each agent (and the orchestrator) has one **portable definition**: neutral
metadata plus instructions that name no host. The adapter renders each one into
the file the host loads, where the host expects it, adding the adapter's short
**host notes** for that role (for example, how to spawn and resume agents on
this host).

**Independent Test**: render a fixture set of portable definitions with the
shipped adapter into a temporary folder, and compare the output with the
expected host files.

**Acceptance Scenarios**:

1. **Given** a portable definition with `name: reviewer-code`, tool classes
   `read, search, shell`, tier `medium` and no hook, **When** it is rendered,
   **Then** the host file is written at the adapter's location for agents, with
   the host's own metadata keys, the host's tool names for those classes, the
   host model that the configured `models` mapping gives `medium`, and the
   instructions unchanged, followed by the adapter's host notes for that role.
2. **Given** a portable definition that declares the `finish` hook, **When** it
   is rendered for a host without H7, **Then** the render succeeds without the
   hook and prints one warning line naming the agent.
3. **Given** a portable definition with an unknown key, an unknown tool class,
   an unknown tier or a `name` that differs from its file name, **When** it is
   rendered, **Then** the render fails with one line naming the file and the
   problem, and writes nothing.
4. **Given** rendered files that differ from what the render would write now,
   **When** the project checks run, **Then** they fail and name the stale file.
   Rendered files are committed, so the host loads them from a plain checkout.
5. **Given** a render target folder (for example `product/claude/` in a
   rebuild), **When** the render runs with it, **Then** every file goes where
   it would go inside the host folder, but under the target folder instead.
   The check in scenario 4 takes the same target.

---

### User Story 2 - Runs are measured through a neutral run log (Priority: P1)

The adapter reads the host's records of agent runs (H8) for one project and
yields **neutral run records**. Measurement (008), health (019) and evals (023)
read only these.

**Independent Test**: the adapter's conformance fixtures: raw host records in a
temporary host home, and the neutral records they must produce.

**Acceptance Scenarios**:

1. **Given** host records for a project, **When** the run log is requested,
   **Then** each subagent run becomes one record holding the fields in FR-006,
   and runs of other projects are left out.
2. **Given** a message that the host recorded several times (for example
   streaming updates), **Then** it appears once, by its message id.
3. **Given** a host message that no model produced (a synthetic message),
   **Then** it appears with no model and no usage.
4. **Given** a later prompt that the host wrapped in text of its own, **Then**
   the record holds the prompt with the wrapper removed, so it starts with what
   the orchestrator sent.
5. **Given** a run whose last message is a usage-limit error or another API
   error, **Then** that message's `error` is `limit` or `api-error`.
6. **Given** a host record the adapter can't parse, **Then** that run is left
   out, and the run log reports one warning line for it. Other runs are still
   returned.
7. **Given** a host without H8, **Then** the run log reports that measurement
   is unavailable, and returns no records. That is never an error.
8. **Given** the host home override, **Then** the adapter reads only from it,
   so tests never read real records.
9. **Given** a marker line (`RUN <id>`, 008 US5), **When** the orchestrator's
   session record is requested, **Then** the adapter returns the neutral
   record (FR-006, `agent` null) of a main session holding a tool result with
   any whole line equal to the marker, parsed like a subagent run (dedupe,
   synthetic messages, wrappers, error ends). When several main sessions hold
   one, it returns the session whose matching tool result is earliest (the
   first in path order on a tie). With no such session the record is none and
   there is no warning. A main session that holds the marker but can't be
   parsed is skipped with one warning line.
   A subagent transcript is never a session record, and the run log (scenario
   1) never includes a main session.

---

### User Story 3 - Models are chosen by tier (Priority: P1)

Routing (006) and agent definitions (010) name a model **tier**: `small`,
`medium` or `large`. The configuration maps each tier to a host model. Only that
mapping and the price rows name host models.

**Acceptance Scenarios**:

1. **Given** `models: {small: haiku, medium: sonnet, large: sonnet}`, **When**
   the tier `large` is resolved, **Then** the result is `sonnet`. **Given** a
   name that isn't a tier, **Then** resolving it fails with one line that
   lists the tiers.
2. **Given** a local override `models: {medium: <other model>}`, **Then**
   resolving `medium` gives that model. Rendering (US1) and routing (006) both
   resolve tiers through this one operation, so no agent instruction changes
   when the mapping does.
3. **Given** a `models` mapping without one of the three tiers, **When** the
   configuration loads, **Then** it fails, naming the missing tier.
4. **Given** a host model id from a run record, **When** it is shown in a row,
   a pattern or a grade, **Then** it is shown as the adapter's **short name**
   for that id.

---

### User Story 4 - Hooks, limits, scheduling and permissions go through the adapter (Priority: P2)

**Acceptance Scenarios**:

1. **Given** the builder tries to finish on a host with H7, **When** the host
   runs the finish hook, **Then** the adapter turns the host's hook input into
   the job id (from the `Job: <id>.` line of the agent's first prompt), calls
   the Gate's nudge (005 US3), and turns the result back into the host's way of
   blocking or allowing the finish.
2. **Given** usage-limit data from the host (H9), **When** the adapter's limits
   recorder runs, **Then** it translates it into neutral windows, which the
   core merges into the neutral limits snapshot (018 US1), and prints the
   short status line.
3. **Given** the planner's booking line (018), **Then** the orchestrator books,
   lists and deletes the one-shot prompt using the host mechanics from the
   adapter's host notes for the orchestrator. On a host without H10, it books
   nothing and says once per run that automatic restart is unavailable.
4. **Given** the shipped permission allowlist (022), **Then** it is the
   adapter's file in the host's own format. The allowed set is the one 022
   lists, expressed in tool classes and commands.

---

### User Story 5 - A new host is added without touching the core (Priority: P2)

**Acceptance Scenarios**:

1. **Given** an adapter, **When** the conformance suite runs against it,
   **Then** it checks: rendering the shared fixture definitions; translating
   the adapter's raw fixture records into the expected neutral records
   (dedupe, synthetic messages, wrappers, error ends, unparseable records);
   with H8, that the adapter has a session read and that its session cases
   `found`, `missing` and `bad` give the expected record and warnings (US2.9),
   and without H8 that no session record is available; translating fixture
   limits data; and that every declaration in FR-004 is present and well
   formed, the GenAI provider name (`genai_provider`, a non-empty string)
   included.
2. **Given** a core file that contains one of the active adapter's **host
   terms** (for example a vendor, host, model or host tool name), **When** the
   project checks run, **Then** they fail and name the file, the line and the
   term. Core files are the tools, the portable definitions, the dashboard and
   the core tests. The adapters' folder, the rendered files, the shipped
   configuration (`models` and the price rows) and the user docs are not core:
   the docs may name the hosts the factory has adapters for.
3. **Given** a second adapter added as a new folder, **When** `host` is set to
   it and the definitions are rendered, **Then** the core's own tests pass
   unchanged, because they use only neutral fixtures.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Only the adapter MAY read host-specific formats or name
  host-specific things. The core reads only neutral formats: portable
  definitions, neutral run records and the neutral limits snapshot.
- **FR-002**: A **portable definition** MUST have exactly these metadata keys:
  `name` (equal to its file name), `description`, `tools` (a list of tool
  classes), `tier` (`small`, `medium` or `large`), and optionally `hooks`
  (only `finish` is defined). The orchestrator's portable definition has only
  `name` and `description`. The instructions follow the metadata.
- **FR-003**: Tool classes MUST be: `read`, `search`, `shell`, `edit`, `write`,
  `agent` (spawn and resume subagents) and `message`. The adapter maps each
  class to the host's tool names. Instructions refer to tools by class ("the
  file-search tool"), never by host name.
- **FR-004**: An adapter MUST declare:
  - its name, which is the `host` setting's value;
  - the host folder and where agent definitions, the entry-point command and
    the permission allowlist go inside it;
  - the agent guide files the host reads (for example `AGENTS.md`, and
    `CLAUDE.md` for Claude Code), in the order agents should look for them;
  - which capabilities H1–H13 it supports;
  - its headless command for a prompt (H13), without any permission-skipping
    flag;
  - its token usage categories (the price row fields);
  - its GenAI provider name (`genai_provider`), the OpenTelemetry
    `gen_ai.provider.name` value that the export uses (027);
  - its permission-denial phrases (008 FR-008);
  - its short-name rule for host model ids;
  - its host terms (User Story 5);
  - its limit on concurrent subagents;
  - the environment variable that redirects the host home, and where in it
    the host keeps a project's run records: its subagent transcripts and, as
    `sessions`, its main-session transcripts (US2.9);
  - its host notes for each role.

  An adapter with H11 MAY also declare `render.permissions_tool_entries`: the
  allowlist entries one `factory/bin/factory_*.py` tool needs, as a non-empty
  list of distinct strings, each holding `{path}` exactly once, which stands
  for the tool's path. The Gate's new-tool allowance (005 US7) and the
  permission conformance test read it; without it, US7 never applies.
- **FR-005**: Rendering MUST be deterministic: the same definitions, the same
  configuration and the same adapter give byte-identical files. Rendered files
  MUST state that they are generated and from which source, in a form the host
  ignores.
- **FR-006**: A **neutral run record** MUST hold:
  - `id`, `agent` (the definition name; null in a session record, the
    orchestrator's own session, US2.9), `finished` (bool), and `start` and
    `end` (UTC, ISO 8601). `start` is when the agent got its first prompt (the
    `time` of the first `prompt` message), whatever entries the host writes
    before it, and the record's first timestamp when it has no prompt;
  - `messages`, in order. Each has an `id`, a `time` and a `role` (`prompt`,
    `agent` or `tool`):
    - `prompt` messages carry `text`. The first is the spawn prompt, and later
      ones are resumes and other messages sent to the agent.
    - `agent` messages carry `model` (absent when synthetic), `usage` (tokens
      per declared category), `text`, `error` (`limit`, `api-error` or
      absent) and `tool_calls`. Each tool call has an `id`, a `class`, the
      host `name`, and the `path` (file classes) or `command` (shell).
    - `tool` messages carry `call_id`, `ok` (bool) and the result's
      `first_line`.
- **FR-007**: The limits snapshot MUST be host-neutral: the update time, and a
  `short` and a `long` window (5 hours and weekly on Claude Code), each with a
  display name, the used percentage and the reset time, or empty.
- **FR-008**: The configuration MUST choose the adapter (`host`, 001). An
  unknown `host` fails configuration loading with one line listing the
  installed adapters.
- **FR-009**: The adapter's files are shipped files (021). The rendered host
  files are shipped too, and the shipped ones are rendered with the default
  `models`. A project with a local `models` override renders again after
  install and after each update (022, 021).

### Key Entities

- **Host adapter**: one folder per host, holding its declarations, its host
  notes, its permission allowlist and its translators, plus its conformance
  fixtures.
- **Portable definition**: the source of an agent or of the orchestrator.
- **Rendered definition**: the host file made from it. Generated, committed and
  never edited by hand.
- **Neutral run record**, **limits snapshot**: as in FR-006 and FR-007.
- **Model tier**: `small`, `medium` or `large`.

## Success Criteria *(mandatory)*

- **SC-001**: The core's tests use no host-format fixture. All host-format
  fixtures belong to the adapters' conformance suites.
- **SC-002**: The host-terms check passes on the whole core.
- **SC-003**: The shipped Claude Code adapter passes the conformance suite,
  and its rendered files make the factory behave as it did before this spec
  (the parity check in REBUILD.md).

## Assumptions

- Claude Code supports H1–H13. Its headless run is its print mode
  (`claude -p "/factory run"`). Its run records are its subagent transcripts
  with their metadata files, which aren't a documented interface, so the
  adapter treats every parse failure as a warning (US2.6).
- Rendering, not reading definitions at run time, is chosen because the host
  loads definitions itself, before the factory runs any code.
- The forge stays GitHub-specific. A forge adapter could follow the same
  pattern later.
