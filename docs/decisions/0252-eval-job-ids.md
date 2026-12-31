# 0252: Reviewer evals: each eval job has its own number

## Context

The job id of a prepared case was its `source_job` (ADR 0053, point 2), while
the printed ux and ui port came from the case's position in `--list` (point
5). The browser tool computes the port from the job id's number, so it opened
another port than the one printed. A planted case and its control share a
`source_job`, so they also shared a browser session and a screenshot folder.

## Decision

1. **Job id.** The job id is `<position>-<slug>`: the case's 1-based position
   in `--list` order, zero-padded to three digits, then `source_job` without
   its leading digits and the hyphen after them. The issue number is the
   position. This replaces the job id part of ADR 0053, point 2. The port
   rule of point 5 is unchanged, and now equals the browser tool's.
2. **Grading.** `eval_grade.py` takes a prepared case's job from the one
   folder under `<root>/<folder>/factory/jobs/`. It does not recompute the
   position, which changes when a case that sorts earlier is added, and the
   format of `prepared.json` stays `{folder: case}`. No such single folder is
   an unreadable prepared case: exit 1.

## Consequences

- Cases that share a `source_job` have their own session, screenshot folder
  and port.
- The id still never shows the case name, which would reveal a planted defect.
- Preparing a case again after cases were added can give it another id. The
  rebuild removes the old checkout, so nothing stale remains.
- Positions above 999 are not handled: the browser tool takes three digits.
