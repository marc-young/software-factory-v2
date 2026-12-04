# 0025: The Gate sets the checks mode

## Context

Spec 005 User Story 4 has the Gate tell the project checks which mode to run
in, through `FACTORY_CHECKS` (`fast` or `full`). The configuration's
`gate_checks_mode` is `full` when absent, or `auto`, and the config loader
already rejects anything else (spec 001). The Gate is not the only entry
point that runs the checks: the merge gate (spec 007), the finish nudge
(005 US3) and reruns (005 US5) do too, each with its own mode, and none of
them is built yet. ADR 0022 decision 7 ran the checks with "the caller's
environment unchanged" and left `FACTORY_CHECKS` to this story. The specs
leave open where the choice of mode lives, the names of its callers, and how
"absent" is put into the environment.

## Decision

1. **One shared rule.** `checks_mode(caller, mode)` in
   `product/factory/bin/factory_gate.py` returns the value of
   `FACTORY_CHECKS`, or `None` for "leave it unset". The callers are
   `CHECKS_CALLERS`: `gate`, `merge`, `nudge` and `rerun`. `mode` is the
   configured `gate_checks_mode`, `None` when absent.
   - `gate` and `merge`: `full` when the mode is absent or `"full"`, unset
     with `"auto"`.
   - `nudge`: always `fast`.
   - `rerun`: always `full`.
   The rule lives in the Gate module, not a new one: the merge gate and
   reruns are Gate entry points and import it from there.
2. **The rule validates.** Any mode other than absent, `"full"` or `"auto"`
   (a wrong case, an empty string, a non-string) raises `GateError` for every
   caller, and so does an unknown caller. It does not rely on the config
   loader, so an entry point that gets its configuration another way still
   exits 2. The nudge and rerun ignore the mode's value but still refuse an
   invalid one, because US4.4 says every Gate entry point exits 2.
3. **Before anything runs.** `gate()` resolves the mode first, before it
   reads the job, runs git or starts the checks, so an invalid mode writes
   nothing and runs nothing.
4. **A copied environment.** `checks_env(env, value)` returns a copy of the
   caller's environment with `FACTORY_CHECKS` set to the value, or removed
   when the value is `None`. `"auto"` removes the variable rather than
   setting it empty, because the spec says "absent". Neither `os.environ`
   nor the given mapping changes. `run_checks` passes the copy to the
   process as its environment; the shell is still found from the caller's
   `PATH`.
5. **Amends ADR 0022 decision 7.** "The caller's environment unchanged" now
   means every variable except `FACTORY_CHECKS`, which the Gate decides.

## Consequences

- With the default configuration the Gate always runs the full checks, even
  when the builder's shell left `FACTORY_CHECKS=fast` behind.
- With `"auto"` the project's checks script picks its own mode, and the Gate
  does not check what it did with the variable. A script that ignores
  `FACTORY_CHECKS` runs exactly as before.
- The merge gate, the nudge and reruns get their modes by calling the rule
  with their caller name; only the Gate calls it today, and the other
  branches are covered by unit tests until those entry points exist.
- The record, the printed line and the exit codes are unchanged.
