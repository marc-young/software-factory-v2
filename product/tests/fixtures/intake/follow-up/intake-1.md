DECISION: NEEDS-INFO
RISK: low
SURFACES: none
RESCOPED: no

## Summary
- You'd like the Ledger to list the jobs it knows.
- One choice is yours before we can build it: which jobs the list shows.

## Scope
A new Ledger command that prints one line per job with its id, stage and
round. Which jobs it lists waits on your answer below.

## Why
The Ledger keeps one record per job and only has a move command today. Merged
and rejected jobs keep their records, so the list could include them or not,
and the code doesn't say which you want.

## Questions
1. Should the list show finished (merged and rejected) jobs too, or only
   unfinished ones?
