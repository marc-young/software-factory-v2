# 0045: The orchestrator talks to the user (`/factory <anything>`)

## Context

Spec 016 US3 lists seven things the orchestrator does with words that are not
`/factory run` or `/factory run <n>`: answer a question, list what needs the
user, relay feedback, reject, answer a needs-info question, file a new feature,
and ask when it is unclear. ADR 0036 decision 3 held all of them back with a
one-line reply. Feedback and reject already exist as Ledger commands reading
standard input (ADR 0023). Two forge writes had no tool: posting the user's
answer on a needs-info issue, and creating a labeled issue for a new feature.
The forge client's `comment` always puts the factory marker first, and an
operator comment that starts with the marker is the factory's own comment, so
it is the reply cutoff, not a reply (spec 003 FR-005, FR-008). The user's words
are untrusted text: a command argument or a heredoc a shell reads could run
them.

## Decision

1. **The orchestrator classifies the words by its instructions**, into exactly
   one of the seven behaviours, and asks the user when the job or the kind is
   unclear (do nothing else). No code classifies them. A question is answered
   from `summary`, the job record and the job's files; reading a whole file is
   allowed only there, so FR-006 now reads "only by their first line, except
   when answering a user's question". "What needs me" shows, per `wait` row,
   the question from `decision.md` (needs-human) or `intake.md` (needs-info).
2. **Two new Ledger commands**, not a forge command line: the Ledger already
   loads the configuration (the queue label), has the forge client and its
   test fake, reads operator text from standard input, and is in the
   permission allowlist.
   - `answer <job>` needs a needs-info job and a non-empty UTF-8 text (CRLF
     and CR become LF). It posts the text unchanged on the job's issue and
     prints `<id>: answered issue #<n>`. It writes no job file, makes no move,
     changes no label and takes no job lock, so the job folder stays exactly
     as it was. The orchestrator then makes the next-action start call, which
     sees the reply and moves the job to intake (025 US1.6).
   - `request` reads the title on the first line (stripped) and the body after
     the first LF, unchanged; both must be non-empty. It creates the issue
     with `create_issue`, adds `labels.queue` and prints the issue number
     alone. The orchestrator then does `/factory run <n>`.
3. **The answer is posted without the marker**, through a new forge method,
   `reply`: the same comments endpoint as `comment`, the body on stdin,
   unchanged. `comment` keeps adding the marker and now calls `reply`. A text
   whose first line, stripped, is the marker is refused, since it would count
   as the factory's own comment.
4. **Label failure policy**: when the label write fails after the issue
   exists, `request` exits 1 with one line naming the created issue number and
   saying the label must be added by hand. Nothing deletes the issue, and the
   orchestrator does not run `/factory run <n>` (`create` would refuse an
   unlabeled issue).
5. **A new-feature issue is the user's own request, not a proposal** under
   FR-008, whose proposals are 019's improvement proposals; so it gets the
   queue label.
6. **`/factory eval reviewers [<reviewer>]` and `/factory diagnose`** get one
   line saying the command is not available yet, until 023 and 019 build them.
   The end-of-run offer of `/factory diagnose` after a `PATTERN` line stays.
7. **Words reach the Ledger only on standard input.** The portable definition
   says so in neutral terms. The host notes say how on this host: write the
   text with the file-writing tool to a new file outside the checkout (the
   session's scratchpad or temporary folder), then run the Ledger command with
   standard input redirected from that file; never put the words in the
   command text, a heredoc or an `echo`. The `request` title is an
   argument-list element to the forge client, never shell-interpreted; the
   body goes on stdin.

## Consequences

- The orchestrator never writes a job file or record: every write goes through
  the Ledger's `feedback`, `reject`, `answer` and `request`.
- No permission entry and no changelog entry: `factory_ledger.py` is already
  allowed, and installed projects get the changed files through the updater.
- A misclassification is possible, since the orchestrator judges by
  instructions; the unclear case asks rather than guesses, and `answer`
  refuses a job that is not in needs-info.
- A failed label write leaves an unlabeled issue that the user labels by hand.
