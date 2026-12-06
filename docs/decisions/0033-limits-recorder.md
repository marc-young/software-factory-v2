# 0033: The limits recorder's core

## Context

Spec 018 User Story 1 has the host run a limits recorder periodically. It
saves the session's short and long usage-limit windows as the neutral limits
snapshot (024 FR-007) and prints one line such as `5h 42% · wk 18%`. Spec 024
FR-001 says the core reads only neutral formats, and US4.2 gives the
translation from the host's own data to the adapter. 024 FR-007 fixes the
snapshot's fields (each window's display name, used percentage and reset time,
plus the update time) but not their key names. US1.6 says two resets "within
one hour of each other" are the same window and "the higher use wins", and
018 FR-005 says the snapshot is ignored by version control. The specs leave
open the input format of the core, the key names, the exact boundaries, the
name shown when a window has no figure, what the recorder prints on stderr,
and how the snapshot is ignored.

## Decision

1. **The core is `product/factory/bin/factory_limits.py`, reading JSON on
   standard input.** The input is an object with optional keys `short` and
   `long`, each `null` or `{"name", "used_percentage", "resets_at"}`. The
   adapter's translator (024 US4.2) will produce this form. Until then it is
   the core's whole interface.
2. **Key names.** The snapshot `factory/limits.json` is
   `{"updated_at", "short", "long"}`, with windows in the input's form. Times
   are UTC as `YYYY-MM-DDTHH:MM:SSZ`; input reset times may carry any UTC
   offset and are normalised. The used percentage is saved as a float. The
   017 dashboard panel and the 018 US2 resume planner read these keys.
3. **Validation.** A window needs a non-empty string name, a finite number
   ≥ 0 that isn't a bool, and an ISO 8601 reset time with an offset. Anything
   else is treated as absent, in the input and in the saved snapshot alike.
4. **"Within one hour" means less than 3600 seconds apart, and a tie wins.**
   In the same window, an incoming window wins when its use is `>=` the saved
   one's, so a session confirming the same figure refreshes `updated_at`,
   which fits US1.8's "last confirmed".
5. **No valid incoming window means no rate-limit data (US1.2).** The saved
   snapshot is then neither read nor written, and both figures show `--`.
   A window cleared under US1.7 is saved only together with a winning window;
   with no winner, nothing is written (US1.8).
6. **The merge is a pure function**, `merge(incoming, saved, now) ->
   (merged, won)`, so the adapter and the planner can reuse it. `main` takes
   the snapshot path, the current time and the streams.
7. **Name fallback.** A window's display name is the incoming window's, else
   the saved window's, else the key (`short` or `long`). The core has no host
   names of its own; the adapter always supplies names.
8. **Silent stderr.** The recorder never writes to stderr and always exits 0
   with one line on stdout, even when the input is invalid or the snapshot
   can't be saved. A periodic status-line command has no reader for warnings,
   and US1.4 requires a line and exit 0. The `__main__` entry writes stdout as
   UTF-8 on every OS, for the `·` separator.
9. **Atomic writes** copy the Job Ledger's pattern (a temp file in the
   snapshot's folder, then `os.replace`, removing the temp file on any
   failure), without importing the ledger.
10. **FR-005 uses a tracked `product/factory/.gitignore` holding
    `/limits.json`**, not the local exclude of ADR 0018. The recorder runs
    every minute and shouldn't touch git, and a nested ignore file carries
    over unchanged when `product/` is promoted to the project root.

## Consequences

- The adapter's limits translator (024 US4.2) only has to emit the neutral
  input form and pipe it to the core. Its conformance fixtures are the only
  place host-format data appears.
- The planner (018 US2) and the dashboard (017 US3) read the key names above;
  changing them needs a new decision.
- When no window has data, the line shows the keys (`short -- · long --`)
  rather than the saved names, because the snapshot isn't read.
- A failing save is invisible except that the snapshot's `updated_at` stops
  moving.
