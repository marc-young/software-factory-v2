# 0050: File or apply a diagnosis's fix

## Context

Spec 019 User Story 3 turns a diagnosis (ADR 0049) into action, with humans in
control: `proposals`, `propose`, `propose-upstream`, `apply` and `mode`, the
open-proposal and free-slot filtering that US2's opening paragraph gives
`/factory diagnose`, and the orchestrator's handling of each diagnosis
(US3.9). Constitution IV says only a human adds the queue label, X says only a
human edits the project-owned layer, and SC-001 and SC-002 say no run-record
text reaches the build queue without a human and a bad run never opens more
than `max_open_proposals` proposals. The spec names commands but no tool, and
leaves open the label's home, the meaning of "forge repository URL", the
upstream body, the exit code of a declined confirmation and several parser
details.

## Decision

1. **One new tool, `factory_diagnosis.py`, with five subcommands.** Health's
   flag-style interface would clash with subcommands, and one tool keeps
   everything that reads a diagnosis behind one parser (FR-001 to FR-005).
   Exit codes: 0 done, 1 a refusal or failure (one line), 2 a usage error.
   Arguments are parsed by hand, so `--yes` is accepted only by `apply` and
   no option is abbreviated.
2. **The human-only commands are in an allowlisted tool.** The 022 allowlist
   rule (`test_permissions`) gives every `factory_*.py` tool its two entries,
   so the guards for `apply` and `propose-upstream` are the orchestrator's
   FR-008 rule, apply's confirmation (skipped only by `--yes`) and
   propose-upstream's always-on confirmation. Splitting them into a tool
   without an allowlist entry would break the 022 rule. **This is a security
   trade-off for a human to weigh.**
3. **`--diagnose` reads the forge.** US1.6 limits only plain health to files,
   and plain health and `--json` still never call the forge. Putting the
   filter in health keeps decision logic out of the orchestrator, as ADR 0049
   planned. A row whose pattern has an open proposal (the lowest-numbered
   one is named) prints `SKIP <who> <kind>: proposal #<n> is open`; after
   that and the existing skips, rows past the free slots print
   `SKIP <who> <kind>: no free proposal slot`. A forge failure is one line,
   exit 1.
4. **The slot cap counts every `DIAGNOSE` row**, project-scope ones included,
   because the scope is not known before the diagnosis exists.
5. **The orchestrator reads a diagnosis's header lines**, up to the first
   blank line, to choose between propose, mode and FIX: none, as US3.9
   requires. The header is short tool-format data and holds no run-record
   text. This loosens constitution III's first-line reading for diagnoses
   only, and the Rules line says so. **This is a product decision for a human
   to confirm.**
6. **An open `factory:proposed` issue without a marker still uses a slot**,
   because SC-002 caps open proposals, not marked ones. `proposals` shows
   `?` for its who and kind. With several marker lines, the last one counts.
7. **The label `factory:proposed` is a constant** (`factory_health.PROPOSED_LABEL`,
   shared by both tools), not configuration: 001 FR-006 defines no such key,
   and 019 names the label literally. `max_open_proposals` is read from the
   merged config's `health` object (default 2) and checked by
   `factory_health.settings` like the other thresholds; health's `--json`
   thresholds are unchanged, and a bad value fails plain health too.
8. **Forge operations.** The forge client gains `labeled_issues` (open
   issues with a label and their bodies), `ensure_label` (lists the labels and
   creates the missing one through the REST labels endpoint),
   `create_labeled_issue` and `create_repo_issue`. The title goes as one
   `--title=<title>` argument; every body goes on stdin. `issues` now shares
   its listing code with `labeled_issues`, unchanged in behaviour.
9. **A forge repository URL** is `https://github.com/<owner>/<repo>` with an
   optional `.git` or trailing `/`, no userinfo, query or fragment, and owner
   and repo of `[A-Za-z0-9._-]` (not `.` or `..`), the form
   `factory_update.DEFAULT_UPSTREAM` uses; the forge client takes
   `<owner>/<repo>`. An empty or non-string `upstream_url` is no usable URL.
10. **The upstream issue body is only the Root cause, Fix and Prediction
    sections, with no marker.** Summary and Evidence quote run records,
    which must not leave the project.
11. **Declining a confirmation exits 1**, so a script can tell that nothing
    was filed or applied. Only `y` or `yes`, case and surrounding spaces
    ignored, confirms; end of input declines.
12. **Apply refuses FIX: none, and mode fails on it.** A FIX: none Local
    change says `None.` and has no block, so mode would otherwise print a
    misleading `MANUAL`. Mode and apply share one function for the
    diagnosis-only checks, so their messages are identical.
13. **Additions targets are `factory/local/<name>.md` with `<name>` matching
    `[a-z][a-z0-9-]*`.** Mode reads nothing but the diagnosis, so it can't
    check the name against the installed agents.
14. **The install-mode line** is `filed <url> (upstream: python3 -B
    factory/bin/factory_diagnosis.py propose-upstream <diagnosis>)`, and the
    install note is the body's first paragraph.
15. **Parser details.** With FIX: none, the Issue's title and body and the
    Local change's blocks are not parsed (those sections say `None.`). Text
    other than blank lines between the header and `## Summary` is refused.
    Sections are recognised only as exact `## <name>` lines of the FR-001
    names; any other `##` line is content. The Category is one line. Apply
    commits only its targets, with `git commit -- <targets>`, and prints
    `committed <short>: Local rule: <who> <kind>`.
16. **This replaces ADR 0049 item 8's interim ending.** `/factory diagnose` no
    longer ends by listing the written paths: it handles each diagnosis by its
    header and ends with one line per pattern.

## Consequences

- No text from a run record reaches the build queue without a human: propose
  adds only `factory:proposed`, and the orchestrator never adds a label or
  runs `apply` or `propose-upstream` (016 FR-008).
- A merged fix of a proposal is found by health's marker matching (US1.7),
  because the marker is the body's last line, quoted as its own line in the
  job's issue snapshot.
- `apply`'s rule marker (`<!-- factory-rule: <diagnosis name> -->`) is what
  spec 020's rules report will read.
- No changelog entry: the repository has no changelog yet (ADRs 0042 and
  0049). Installed projects get the new allowlist entries with the rendered
  settings.
