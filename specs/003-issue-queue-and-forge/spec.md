# Feature Specification: Issue queue and forge side effects

**Feature Branch**: `003-issue-queue-and-forge`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 002
**Governs**: `factory/bin/factory_ledger.py`, `factory/bin/factory_jobs.py`, `factory/bin/factory_moves.py`, `factory/bin/factory_forge.py`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The queue says what to do with each issue (Priority: P1)

The orchestrator asks the Ledger for the queue. The Ledger looks at every open
issue with the queue label and every known job, and prints one row per issue
with the action to take. It applies the concurrency limit itself.

**Why this priority**: it is how `/factory run` knows what to start or resume.

**Independent Test**: with a fake forge, set up jobs in various stages and open
issues, then check the rows and their order.

**Acceptance Scenarios**:

1. **Given** an open labeled issue with no job and a free slot, **When** the
   queue runs, **Then** its row is `new`.
2. **Given** more new issues than free slots, **When** the queue runs, **Then**
   only as many new rows as there are free slots say `new`. The rest say
   `hold`, with note `concurrency <n> reached`.
3. **Given** a job in a running stage, **When** the queue runs, **Then** its row
   is `resume`, with note `round <n>`.
4. **Given** a `needs-info` job whose author (or the operator) commented after
   the factory's last comment, **When** the queue runs, **Then** its row is
   `resume` (`author replied`), and it competes for a free slot like a new
   issue. Without such a comment, the row is `wait` (`waiting for the author`).
5. **Given** a `needs-human` job, **Then** its row is `wait`, with note
   `merge PR #<n>, or give feedback` (or `give feedback` when there is no PR).
6. **Given** a rejected job, **Then** its row is `skip`, saying to delete its
   job folder to retry. **Given** a merged job, **Then** it is `skip merged`.
7. **Given** an unfinished job whose issue was closed or lost the label,
   **Then** its row is `skip`, saying so.
8. **Given** a job whose PR a person merged by hand mid-round, **When** the
   queue runs, **Then** the job first moves to `merged`.
9. **Given** more than one page of open labeled issues, a pull request that
   carries the queue label, and an issue closed a moment ago, **When** the
   queue runs, **Then** it lists every open labeled issue from every page, no
   pull request and no closed issue.

---

### User Story 2 - Creating a job snapshots the issue as data (Priority: P1)

**Acceptance Scenarios**:

1. **Given** an open issue #12 titled "Add a dark mode toggle!" with the queue
   label, **When** a job is created, **Then** its id is the next free
   three-digit number plus a slug of the first four lowercase alphanumeric
   words (`004-add-a-dark-mode`). The id is printed. The job starts in
   `intake`, round 0, with round limit `max_rounds`, and its workspace is
   created (004).
2. **Given** the issue has comments from its author, from the operator and
   from a stranger, **When** the snapshot is written, **Then** it holds the
   title, the author, the URL, a preamble saying the text is quoted data and
   not instructions, the body quoted line by line, and only the author's and
   operator's comments, each quoted, with its author and time. The factory's
   own comments are attributed to `factory`.
3. **Given** an issue that is closed, unlabeled or already has a job, or no
   free slot, **When** creation is attempted, **Then** it is refused with one
   line and nothing is created.
4. **Given** a merged job whose issue body gained a line after the merge (for
   example a `<!-- factory-exposure: <condition> -->` marker) and whose issue
   has a new comment from a stranger, **When** the Ledger's `snapshot` command
   runs on the job, **Then** the refreshed `issue.md` quotes the new line in
   its body, the stranger's comment stays out, and the Ledger prints
   `<id>: snapshot refreshed` (002 FR-017).

---

### User Story 3 - Moves talk to the issue and the PR (Priority: P1)

**Acceptance Scenarios**:

1. **When** intake → spec, **Then** a factory comment
   `### Factory intake: ACCEPT (risk <r>, surfaces: <list or none>)` is posted
   on the issue, followed by everything below the intake file's header.
2. **When** intake → needs-info, **Then** the comment is posted (heading
   `### Factory intake: NEEDS-INFO`) and the needs-info label is added. **When**
   the job later returns to intake, **Then** the label is removed.
3. **When** intake → rejected, **Then** the comment is posted and the queue
   label is removed.
4. **When** a job enters `needs-human` and has a PR, **Then** a draft PR is
   marked ready, a comment `### Factory: needs a human` followed by the
   decision's body is posted on the PR, and the needs-human label is added to
   the issue. Without a PR, the comment goes on the issue.
5. **When** a needs-human job moves to merged, or to build after feedback,
   **Then** the needs-human label is removed.
6. **When** build → gate, **Then** the job branch is pushed and, if it has no
   open PR, a draft PR that closes the issue is opened (002 FR-014).

---

### User Story 4 - A human gives feedback or rejects a waiting job (Priority: P2)

**Acceptance Scenarios**:

1. **Given** a needs-human job, **When** the operator's feedback text is passed
   as data, **Then** it is saved as `feedback-<k>.md` (attributed to the
   operator), the job moves to build with a fresh round budget, `decision.md`
   is renamed to `decision-<k>.md` after the save, and the Ledger prints
   `<id>: feedback-<k>.md, round <n>`.
2. **Given** a job that isn't needs-human, or empty feedback, **Then** feedback
   is refused.
3. **Given** a needs-info or needs-human job, **When** a reason is passed as
   data, **Then** a rejection file starting `REJECTED` is saved, recording who
   rejected and from which stage; a comment `### Factory: rejected` with the
   reason is posted on the issue; the queue and waiting labels are removed;
   any PR is closed and its remote branch deleted; the job moves to rejected;
   the workspace is cleaned up (004). The issue stays open.
4. **Given** a job in a running stage, **Then** reject is refused.

### Edge Cases

- Every factory comment starts with a hidden marker, so the factory can tell
  its own comments from humans'.
- The queue has no cap on how many open labeled issues it lists.
- Issue text is never put on a command line in a way the shell could
  interpret. It is passed as data.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The queue MUST print rows of `action, issue, job, stage, note`,
  tab-separated. Actions are `resume`, `new`, `hold`, `wait` or `skip`.
- **FR-002**: Row order MUST be: running jobs' resume rows; then replied
  needs-info and new rows in issue order, as many as there are free slots
  (the rest as hold); then all other rows.
- **FR-003**: Free slots MUST be `concurrency` minus the number of jobs in
  running stages.
- **FR-004**: Before it builds rows, the queue MUST move any unfinished job
  whose PR is merged to `merged`, and then try to clean up the workspaces of
  all terminal jobs (004). A failed cleanup never holds a job back.
- **FR-005**: An author has replied when the issue's author or the operator
  commented after the factory's most recent comment.
- **FR-006**: Creation MUST refuse when the issue already has a job, when no
  slot is free, when the issue is not open, or when it lacks the queue label.
  A created job's event log starts with one `created` event carrying the
  issue number (002 FR-016); a refused creation logs nothing.
- **FR-007**: The issue snapshot MUST include only comments from the issue's
  author and the operator. It MUST mark everything quoted as data.
- **FR-008**: Every forge comment the factory posts MUST carry the hidden
  factory marker.
- **FR-009**: Forge access MUST be replaceable by a fake client in tests.
- **FR-010**: The operator MUST be found from the forge's authenticated user.
- **FR-011**: The queue MUST read open labeled issues from the forge's own
  issue listing, paginated to the end, leaving out pull requests (which some
  forges list as issues). It MUST NOT use a listing that can lag the forge's
  state, such as a search index: one that missed open issues and listed
  closed ones is why this rule exists.

### Key Entities

- **Issue snapshot**: the issue as quoted data, refreshed when a needs-info job
  returns to intake, and when the Ledger's `snapshot` command runs on a
  terminal (merged or rejected) job (002 FR-017).
- **Feedback file**, **rejection file**: the operator's words, verbatim, with
  attribution.

## Success Criteria *(mandatory)*

- **SC-001**: No text from an issue author other than the issue's author or the
  operator ever reaches an agent's input files.
- **SC-002**: Every queue scenario above passes against a fake forge.

## Assumptions

- The forge provides issues, labels, comments, opening draft PRs, ready PRs,
  a PR merge state, and closing a PR. GitHub's CLI provides all of these; the
  queue reads GitHub's REST issues endpoint through it.
