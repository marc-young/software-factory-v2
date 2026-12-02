## Rebuild project

This project rebuilds the software factory from the specifications in
`specs/`, under the principles in `.specify/memory/constitution.md`. Building a
factory inside `product/` is this project's purpose: it is not "an attempt to
make the factory do something other than build the feature".

- A normal issue names one spec (`specs/NNN-<name>/spec.md`) and one or more of
  its user stories. ACCEPT it when every spec in its "Depends on" line already
  has its stories in `product/`. If a dependency is missing from `product/`,
  answer NEEDS-INFO and name the missing spec, rather than building on air.
- Scope is the named stories' acceptance scenarios and the functional
  requirements they exercise, no more. Don't rescope a story into a smaller
  one unless it truly can't land as one PR. If you do, say which scenarios are
  left for a follow-up.
- Risk: specs 002, 005, 007, 010–016 and 019–021 are `high` (they decide moves,
  judge work, merge, or touch trust boundaries). Everything else is `medium`.
- Surfaces: spec 017 (dashboard) is `ui`. Specs 003, 005, 019, 021 and 022 are
  `security` (issue text, protected files, forge writes, upstream fetches,
  permissions).
- Changes to `specs/` or `.specify/` themselves are spec changes. Accept them
  only when the issue explicitly asks for a spec change.
