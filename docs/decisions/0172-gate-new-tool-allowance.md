# 0172: The Gate lets a branch that adds a factory tool add its allowlist entries

## Context

Spec 022 US2.1 requires an allowlist entry per launcher form for every
`factory/bin/factory_*.py` tool, and the render copies the allowlist source to
the host permission settings, which the Gate guards as factory-owned
(ADR 0024). So a branch that adds a tool could not pass the Gate: the rendered
settings it must change were always a hit. ADR 0044 built the first narrow
exception, the applied-step allowance for an update branch (005 US6). This
job adds a second one (005 US7). The specs leave open where the Gate gets the
host's entry form without naming a host term in a core file, how it learns
which tools a branch adds, what happens to a branch that also deletes a tool,
and whether the entries must keep a fixed order.

## Decision

1. **An adapter declaration, `render.permissions_tool_entries`.** The entry
   form is a host fact, so it comes from the adapter's declarations (024
   FR-004), like `permissions_path`: a non-empty list of distinct strings,
   each holding `{path}` exactly once. The shipped adapter declares one
   template per launcher form. The Gate reads it from the adapter it already
   loads from the main checkout's hosts folder, never from the workspace, and
   the permission conformance test builds its expected list from the same
   declaration, so the two can never expect different forms. The name sits
   next to `permissions_path` and `permissions_source` under `render`.
2. **The entries come from the diff.** The tools are the status `A` paths of
   `git diff --name-status --no-renames` from the merge base that match
   `factory/bin/factory_<name>.py`, case-sensitive, where `<name>` is one or
   more ASCII letters, digits and underscores, as every existing tool's name
   is. The spec only excluded `/`, but the path goes straight into a
   permission rule and the record: a name holding `*`, a space, `:`, `)` or a
   line break would widen the rule far beyond one tool's launcher (a
   `factory_*.py` entry would match any path) or break the record's lines. An
   added path with any other name is no tool, so it gives no allowance.
   The allowed list is every template with `{path}` replaced by every such
   path. Nothing else the branch wrote is read for the list, so a branch can't
   allow itself an entry by writing it anywhere.
3. **A deleted tool refuses the allowance.** A branch that deletes any
   `factory/bin/factory_*.py` gets no allowance and keeps the hit, which names
   the deleted tool. With `--no-renames` this is how a renamed tool is
   refused: removing or rewriting the old tool's entries is out of scope, and
   a rename would otherwise look like a new tool whose old entries linger.
4. **Any order, all of them.** The entries may be appended in any order (the
   conformance test compares sorted lists), but every derived entry must be
   appended exactly once and none may be present at the base. The rest of the
   file is compared as strictly typed JSON with ADR 0044's code
   (`settings_at()`, `appended_entries()`), which now takes the "not listed"
   wording as a parameter.
5. **Never on an update branch.** US7 is considered only when
   `factory/UPSTREAM` is unchanged, so the two allowances never meet; an
   update branch keeps US6 alone. A branch that adds no tool keeps today's
   plain hit.
6. **Record lines.** A refused allowance reads
   `factory-owned (no new-tool allowance: <reason>)`; an applied one adds
   `allowed: <file> adds ... (entries for the new tools ...)` and the Summary
   line `- <file> only adds the allowlist entries for the new tools ...`. The
   `Allowance` tuple gains a `tools` field, `None` for US6.

## Consequences

- A branch that adds a factory tool can pass the Gate with the entries 022
  requires, and the spec writer, intake and builder rules allow exactly that.
- An adapter without the declaration gives no allowance, and a hit that says
  so; the neutral fixture adapter has none.
- A branch that removes or renames a tool still needs a human, as before.
- The Approver escalates every PR whose final-round gate record has the
  new-tool `allowed:` line (015 scenario 9), so a new tool's run permission
  never merges without a human. The rule is in the shipped approver
  definition, not a local addition, because every project that ships the
  allowance needs it, and `factory/local/` is factory-owned.
