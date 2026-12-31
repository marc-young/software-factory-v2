# 0246: The gate record lists test changes

## Context

Issue #246 asks the Gate to list test changes. The job's spec settles the
setting and the record, but not how "a file on both sides" is told apart from a
side that is no blob, or when the setting is checked.

## Decision

1. **Both sides** is read from the diff status: any status but `A` and `D`. A
   side that is no blob (a gitlink) then counts as having no lines, so a file
   replaced by one shows its lost assertion lines.
2. **The setting is checked first**, with `gate_checks_mode`, before the job is
   read or git runs.

## Consequences

- A bad `test_changes` stops every Gate run, whatever the branch changed.
- The finish nudge and the other tools ignore the setting.
