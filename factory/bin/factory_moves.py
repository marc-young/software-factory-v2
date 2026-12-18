"""The Job Ledger's moves layer, above the job core; factory_ledger.py runs it.

Moves talk to the issue and the PR (spec 003 User Story 3). A move checks the
labels it uses (labels.queue, labels.needs_info, labels.needs_human) before
anything is written, and makes its forge writes after the save, under the
lock and before the cleanup. A move out of intake posts a factory comment on
the issue, "### Factory intake: <DECISION>" and the intake body; needs-info
adds the needs-info label and rejected removes the queue label. Returning to
intake removes the needs-info label. Entering needs-human marks the job's PR
ready, posts "### Factory: needs a human" and decision.md's body on the PR
(on the issue without a PR) and adds the needs-human label; leaving it for
build or merged removes that label. Every comment starts with the marker
line. A forge write that fails never undoes the move: the Ledger still tries
the rest, prints the success line, one warning line on stderr naming every
failed write, and exits 0.

The queue (spec 003 User Story 1) says what to do with each issue. It first
moves every unfinished job whose recorded PR is merged to merged, through the
same locked move, and cleans up every terminal job; warnings go to stderr.
Then it prints one tab-separated row per job and per open queue-labeled issue
without a job: action (resume, new, hold, wait or skip), issue, job, stage,
note, with "-" for a missing value and no header. Running jobs' resume rows
come first; then replied needs-info jobs and new issues by issue number, as
many as there are free slots (the rest hold); then every other row. A forge
or configuration error prints no rows.

Each pass through build, gate and review is one round. Every move into build
starts a round: the round number goes up, round-<N>/ is created and the gate
and review fields are cleared. A gate failure or a review that asks for
changes goes back to build, except in the last round (round >= round_limit),
where it goes to needs-human and the Ledger escalates: it writes decision.md,
ESCALATE then a ## Why section. Feedback newer than decision.md moves the job
back to build and raises round_limit to the current round plus max_rounds;
after the save, the move renames decision.md to decision-<k>.md, k being the
newest feedback number.

The other moves need their own evidence (002 FR-004). build -> needs-human
needs build.md's first line STATUS: BLOCKED (round <current>) and a ## Blocked
section, which the Ledger writes into decision.md as ESCALATE, ## Why and that
text. gate -> review needs the round's gate record to say GATE: PASS for the
workspace HEAD, and sets every routed reviewer's review to pending. review ->
approve needs every routed reviewer's round-<N>/review-<r>.md to say VERDICT:
PASS; a missing, invalid or CHANGES review is refused, naming the reviewer.
approve -> needs-human needs decision.md's first line to be exactly ESCALATE.

A human answers a waiting job (spec 003 User Story 4), the text read from
standard input as data, never from the command line. Under the job's lock, the
Ledger checks the stage, the text (UTF-8, not empty or only whitespace; CRLF
and CR become LF) and the operator, writes the file, then makes the move. The
feedback command needs a needs-human job: it writes feedback-<k>.md (BY:
<operator>, a blank line, the text), k one more than the highest, and moves
the job to build; it prints "<id>: feedback-<k>.md, round <n>". The reject
command needs a needs-info or needs-human job: it writes rejection.md
(REJECTED, BY: <operator>, FROM: <stage>, a blank line, the reason) and moves
the job to rejected. A refused feedback or reject leaves no new or changed
file. The move from a waiting stage to rejected needs rejection.md starting
REJECTED; after the save it posts "### Factory: rejected" and the reason on
the issue, removes the queue label and the waiting stage's label and, when the
record has a PR, closes it and deletes the remote branch factory/<id>. The
issue stays open.

The orchestrator talks to the forge for a human with two more commands (spec
016 User Story 3), each reading the text from standard input as data, UTF-8
with CRLF and CR made LF. The answer command needs a needs-info job and a text
that is not empty and whose first line is not the marker: it posts the text
unchanged, without the marker, on the job's issue, so it counts as a reply
(spec 003 FR-005), and prints "<id>: answered issue #<n>". It changes no job
file and makes no move. The request command takes the first line, stripped,
as a title and the rest as the body, both needed: it creates the issue, adds
the queue label and prints the issue number. A failed label write after the
issue exists is refused with the issue number, to be labeled by hand.
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import functools
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import factory_forge
from factory_jobs import (
    APPROVE, CHANGES, DECISION, ESCALATE, EVENTS, FEEDBACK_FILE, INTAKE_DECISIONS, INTAKE_FILE,
    NO_ROUND_LINE, NONE, READY_LINE, REJECTED, REJECTION, REMOTE, RESET_MOVES, RUNNING,
    SNAPSHOT, STAGES, TERMINAL, TOOL, WAITING, Refusal, UsageError, all_jobs, append_event,
    below_header, build_summary, cleanup, config_label, config_positive, create_settings,
    decision_body, find_job, first_line, gate_verdict, git, git_text, head_commit, header,
    intake_comment, is_int, is_legal, job_lock, job_records, kept_comments, label_effect,
    log_refusal, number_changelog, one_line, push, read_record, read_text, remote_branch_commit,
    report_section, review_state, round_number, routed_names, save_record, snapshot, spec_title,
    sweep, utc_now, write_text,
)


# ---- moves -----------------------------------------------------------------

class Move:
    def __init__(self, job_dir, record, to, config, forge, project_root):
        self.job_dir = Path(job_dir)
        self.id = self.job_dir.name
        self.record = record
        self.stage = record.get("stage")
        self.to = to
        self.config = config
        self.forge = forge
        self.project_root = Path(project_root)
        self.intake = ""
        self.rejection = ""
        self.effects = []
        # For the move event: the round the move leaves, and the ## Why it wrote.
        self.from_round = round_number(record)
        self.escalation = None
        # Set by check_feedback: the newest feedback number, for keep_decision.
        self.feedback = None
        # Set by the merge command (spec 007): its moves, and an escalation's reason.
        self.by_merge = False
        self.why = None

    def refuse(self, message):
        raise Refusal(one_line(f"{self.id}: {message}"))

    @property
    def round(self):
        value = self.record.get("round")
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            self.refuse(f"the record has no round number (found {json.dumps(value)})")
        return value

    @property
    def branch(self):
        return f"factory/{self.id}"

    def workspace(self):
        value = self.record.get("workspace")
        if not isinstance(value, str) or not value:
            self.refuse("the record names no workspace")
        path = Path(value)
        if not path.is_absolute():
            path = self.project_root / path
        if not path.is_dir():
            self.refuse(f"workspace {path.as_posix()} does not exist")
        return path

    def reset_workspace(self):
        """004 FR-001: put the workspace, on factory/<id>, at a freshly fetched origin/<base>."""
        workspace = self.workspace().as_posix()
        code, out = git(workspace, "symbolic-ref", "-q", "--short", "HEAD", check=False)
        if code != 0:
            self.refuse(f"workspace {workspace} has a detached HEAD; it must be on {self.branch}")
        found = out.decode("utf-8", "replace").strip()
        if found != self.branch:
            self.refuse(f"workspace {workspace} is on branch {found}; it must be on {self.branch}")
        base = self.config["base_branch"]
        remote_ref = f"refs/remotes/{REMOTE}/{base}"
        git(workspace, "fetch", "-q", REMOTE, f"+refs/heads/{base}:{remote_ref}")
        git(workspace, "reset", "-q", "--hard", remote_ref)

    def run(self):
        """Check the move and make it. Return the new record."""
        if not is_legal(self.stage, self.to):
            self.refuse(f"{self.stage} -> {self.to} is not a legal transition")
        labels = self.check_labels()
        if self.stage == "gate" and self.to != "merged":
            self.check_gate_commit()
        cause = escalation = fetched = None
        if self.to == "merged":
            self.check_merged()
        elif self.stage == "intake":
            self.check_intake_decision()
        elif (self.stage, self.to) == ("build", "gate"):
            self.publish()
        elif (self.stage, self.to) == ("spec", "build"):
            cause = self.check_spec()
        elif (self.stage, self.to) in (("gate", "build"), ("gate", "needs-human")):
            cause, escalation = self.check_gate_failure()
        elif (self.stage, self.to) in (("review", "build"), ("review", "needs-human")):
            cause, escalation = self.check_review_changes()
        elif (self.stage, self.to) == ("needs-human", "build"):
            cause = self.check_feedback()
        elif (self.stage, self.to) == ("needs-info", "intake"):
            fetched = self.check_return()
        elif self.stage in WAITING and self.to == "rejected":
            self.check_rejection()
        elif (self.stage, self.to) == ("approve", "merging"):
            self.check_approval()
        elif (self.stage, self.to) == ("merging", "needs-human"):
            escalation = self.check_merge_failure()
        elif (self.stage, self.to) == ("build", "needs-human"):
            escalation = self.check_blocked()
        elif (self.stage, self.to) == ("gate", "review"):
            self.check_gate_pass()
        elif (self.stage, self.to) == ("review", "approve"):
            self.check_reviews_pass()
        elif (self.stage, self.to) == ("approve", "needs-human"):
            self.check_escalation()
        if (self.stage, self.to) in RESET_MOVES:
            self.reset_workspace()
        # Every check has passed: from here on the move only writes.
        if self.to == "needs-human" and escalation is not None:
            write_text(self.job_dir / DECISION, f"ESCALATE\n\n## Why\n{escalation}\n")
            self.escalation = escalation
        if fetched is not None:
            self.keep_intake()
            write_text(self.job_dir / SNAPSHOT, snapshot(*fetched))
        if self.to == "build":
            self.start_round(cause)
        self.record["stage"] = self.to
        ended = self.to in TERMINAL or self.to in WAITING
        self.record["ended_at"] = utc_now() if ended else None
        self.next_state()["resumed"] = []
        self.effects = self.forge_effects(labels)
        return self.record

    # ---- forge side effects (spec 003 User Story 3) ---------------------------

    def check_labels(self):
        """The labels this move's forge writes use, checked before anything is written.

        Return a dict from the labels key (queue, needs_info, needs_human) to the name.
        """
        move = (self.stage, self.to)
        keys = []
        if move in (("intake", "needs-info"), ("needs-info", "intake")):
            keys.append("needs_info")
        if self.to == "rejected" and self.stage in ("intake",) + WAITING:
            keys.append("queue")
        if move == ("needs-info", "rejected"):
            keys.append("needs_info")
        if self.to == "needs-human" or move in (("needs-human", "build"),
                                                ("needs-human", "merged"),
                                                ("needs-human", "rejected")):
            keys.append("needs_human")
        labels = {}
        for key in keys:
            try:
                labels[key] = config_label(self.config, key)
            except Refusal as e:
                self.refuse(str(e))
        posts = self.stage == "intake" and self.to in INTAKE_DECISIONS
        if (keys or posts) and not is_int(self.record.get("issue")):
            self.refuse(f"the record has no issue number "
                        f"(found {json.dumps(self.record.get('issue'))})")
        return labels

    def forge_effects(self, labels):
        """The forge writes to make after the save, in order: (what, call) pairs."""
        root, forge, issue = self.project_root, self.forge, self.record.get("issue")
        on_issue = f"issue #{issue}"
        effects = []
        if self.stage == "intake" and self.to in INTAKE_DECISIONS:
            body = intake_comment(self.to, self.intake)
            effects.append((f"post the intake comment on {on_issue}",
                            lambda: forge.comment(root, issue, body)))
            if self.to == "needs-info":
                effects.append(label_effect(forge, True, root, issue, labels["needs_info"]))
            if self.to == "rejected":
                effects.append(label_effect(forge, False, root, issue, labels["queue"]))
        if (self.stage, self.to) == ("needs-info", "intake"):
            effects.append(label_effect(forge, False, root, issue, labels["needs_info"]))
        if self.to == "needs-human":
            pr = self.record.get("pr")
            target, where = (pr, f"PR #{pr}") if is_int(pr) else (issue, on_issue)
            if is_int(pr):
                effects.append((f"mark PR #{pr} ready for review",
                                lambda: forge.mark_ready(root, pr)))
            effects.append((f"post the needs-human comment on {where}",
                            lambda: forge.comment(root, target, self.needs_human_comment())))
            effects.append(label_effect(forge, True, root, issue, labels["needs_human"]))
        if self.stage == "needs-human" and self.to in ("build", "merged"):
            effects.append(label_effect(forge, False, root, issue, labels["needs_human"]))
        if self.stage in WAITING and self.to == "rejected":
            body = f"{factory_forge.MARKER}\n### Factory: rejected\n\n"
            body += below_header(self.rejection)
            waiting = labels["needs_info" if self.stage == "needs-info" else "needs_human"]
            effects += [(f"post the rejection comment on {on_issue}",
                         lambda: forge.comment(root, issue, body)),
                        label_effect(forge, False, root, issue, labels["queue"]),
                        label_effect(forge, False, root, issue, waiting)]
            pr = self.record.get("pr")
            if is_int(pr):
                effects += [(f"close PR #{pr}", lambda: forge.close_pr(root, pr)),
                            (f"delete the remote branch {self.branch}",
                             lambda: forge.delete_branch(root, self.branch))]
        return effects

    def needs_human_comment(self):
        text = read_text(self.job_dir / DECISION) or ""
        return f"{factory_forge.MARKER}\n### Factory: needs a human\n\n{decision_body(text)}"

    def make_effects(self):
        """Make every forge write, after the save. Never raises.

        Return None, or the one warning line naming every write that failed.
        """
        failed = []
        for what, call in self.effects:
            try:
                call()
            except (factory_forge.ForgeError, Refusal) as e:
                failed.append(f"{what}: {e}")
            except Exception as e:  # the move is saved: one warning, never a stack trace
                failed.append(f"{what}: {type(e).__name__}: {e}")
        if not failed:
            return None
        what = "; couldn't ".join(failed)
        return one_line(f"{self.id}: moved to {self.to}, but couldn't {what}; do it by hand")

    def log_move(self, cause):
        """Append the saved move's event, after the save. Never raises.

        Return None, or the one warning line when the append failed.
        """
        fields = {"from": self.stage, "to": self.to, "cause": cause}
        if self.stage == "gate":
            try:
                found = gate_verdict(self.job_dir, self.from_round)
            except Refusal:
                found = ""
            fields["gate"] = (found.split() or [None])[0]
        if self.to in WAITING:
            fields["reason"] = self.escalation
        if self.to == "merged":
            pr = self.record.get("pr")
            fields["pr"] = pr if is_int(pr) else None
        try:
            append_event(self.job_dir, "move", self.record, fields)
        except OSError as e:
            return one_line(f"{self.id}: moved to {self.to}, but couldn't append to {EVENTS}: "
                            f"{e.strerror or e}")
        return None

    # ---- needs-info -> intake (002 FR-004) ------------------------------------

    def check_return(self):
        """needs-info -> intake: a free slot, then the issue read again.

        Return the snapshot's arguments: (issue, comments, operator).
        """
        try:
            concurrency = config_positive(self.config, "concurrency")
            running = sum(1 for record in job_records(self.job_dir.parent)
                          if record.get("stage") in RUNNING)
        except Refusal as e:
            self.refuse(str(e))
        if running >= concurrency:
            self.refuse(f"no free slot to return to intake: {running} running job(s), "
                        f"concurrency {concurrency}")
        number = self.record["issue"]
        try:
            issue = self.forge.issue(self.project_root, number)
            operator = self.forge.operator(self.project_root)
            comments = self.forge.issue_comments(self.project_root, number)
        except factory_forge.ForgeError as e:
            self.refuse(str(e))
        return issue, comments, operator

    def keep_intake(self):
        """Rename intake.md to intake-<k>.md, k one more than the highest kept one."""
        path = self.job_dir / "intake.md"
        if not path.is_file():
            return
        try:
            names = [p.name for p in self.job_dir.iterdir()]
        except OSError as e:
            self.refuse(f"{self.job_dir}: cannot list: {e.strerror or e}")
        numbers = [int(m.group(1)) for m in map(INTAKE_FILE.match, names) if m]
        kept = self.job_dir / f"intake-{max(numbers, default=0) + 1}.md"
        try:
            os.replace(path, kept)
        except OSError as e:
            self.refuse(f"{path}: cannot rename to {kept.name}: {e.strerror or e}")

    def keep_decision(self):
        """needs-human -> build, after the save: rename decision.md to decision-<k>.md.

        k is the newest feedback number. Never raises: return None, or the one
        warning line when the rename failed.
        """
        if self.feedback is None:
            return None
        kept = f"decision-{self.feedback}.md"
        try:
            os.replace(self.job_dir / DECISION, self.job_dir / kept)
        except OSError as e:
            return one_line(f"{self.id}: moved to {self.to}, but couldn't rename {DECISION} to "
                            f"{kept}: {e.strerror or e}")
        return None

    def next_state(self):
        """The record's next object (FR-015), created empty when it has none."""
        if not isinstance(self.record.get("next"), dict):
            self.record["next"] = {"running": [], "live": [], "resumed": [], "cause": ""}
        return self.record["next"]

    def start_round(self, cause):
        """FR-006: the next round number, its folder, cleared gate and reviews.

        The round number is checked before: by check_spec, or by self.round.
        """
        number = self.record.get("round", 0) + 1
        folder = self.job_dir / f"round-{number}"
        try:
            folder.mkdir(exist_ok=True)
        except OSError as e:
            self.refuse(f"{folder}: cannot create: {e.strerror or e}")
        self.record["round"] = number
        self.record["gate"] = None
        self.record["reviews"] = {}
        self.next_state()["cause"] = cause

    def round_limit(self):
        value = self.record.get("round_limit")
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            self.refuse(f"the record has no valid round_limit (found {json.dumps(value)})")
        return value

    def check_last_round(self):
        """FR-005: a failure goes to needs-human in the last round, else to build."""
        current, limit = self.round, self.round_limit()
        if current >= limit and self.to == "build":
            self.refuse(f"round {current} of {limit} is the last round; go to needs-human")
        if current < limit and self.to == "needs-human":
            self.refuse(f"round {current} of {limit} is not the last round; go to build")
        return current, limit

    def check_spec(self):
        """spec -> build: the spec file exists. Round 1 gets the first round_limit."""
        if read_text(self.job_dir / "spec.md") is None:
            self.refuse("no spec file spec.md; build needs the spec")
        value = self.record.get("round", 0)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            self.refuse(f"the record has no valid round number (found {json.dumps(value)})")
        limit = self.record.get("round_limit")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            self.record["round_limit"] = self.config["max_rounds"]
        return "spec"

    def check_gate_failure(self):
        """gate -> build / needs-human: the round's gate record says FAIL."""
        name = f"round-{self.round}/checks.md"
        found = header(read_text(self.job_dir / name)).get("GATE")
        if found is None:
            self.refuse(f"gate record {name} has no GATE header; {self.to} needs GATE: FAIL")
        words = found.split()
        if not words or words[0] != "FAIL":
            self.refuse(f"gate record {name} says GATE: {found}; {self.to} needs GATE: FAIL")
        current, limit = self.check_last_round()
        why = (f"The gate failed in the last round (round {current} of {limit}). "
               f"The gate record is {name}.")
        return "gate", why

    def check_review_changes(self):
        """review -> build / needs-human: a routed reviewer asked for changes."""
        current = self.round
        routed = self.record.get("routed")
        changes = []
        for name in routed if isinstance(routed, dict) else ():
            text = read_text(self.job_dir / f"round-{current}" / f"review-{name}.md")
            if text is not None and first_line(text) == CHANGES:
                changes.append(name)
        if not changes:
            self.refuse(
                f"no routed reviewer asked for changes in round {current}; "
                f"{self.to} needs a review that says {CHANGES}"
            )
        current, limit = self.check_last_round()
        files = ", ".join(f"round-{current}/review-{name}.md" for name in changes)
        why = (f"Reviewers asked for changes in the last round (round {current} of {limit}): "
               f"{', '.join(changes)}. Their reviews: {files}.")
        return "review", why

    def check_feedback(self):
        """needs-human -> build: the newest feedback file is newer than decision.md."""
        newest = None
        try:
            names = [p.name for p in self.job_dir.iterdir()]
        except OSError as e:
            self.refuse(f"{self.job_dir}: cannot list: {e.strerror or e}")
        for name in names:
            match = FEEDBACK_FILE.match(name)
            if match and (newest is None or int(match.group(1)) > newest[0]):
                newest = (int(match.group(1)), name)
        if newest is None:
            self.refuse(f"no feedback file feedback-<k>.md; build needs feedback newer than "
                        f"{DECISION}")
        decision = self.job_dir / DECISION
        if not decision.is_file():
            self.refuse(f"no decision file {DECISION}; build needs feedback newer than it")
        try:
            newer = (self.job_dir / newest[1]).stat().st_mtime_ns > decision.stat().st_mtime_ns
        except OSError as e:
            self.refuse(f"cannot read the modification times: {e.strerror or e}")
        if not newer:
            self.refuse(f"{newest[1]} is not newer than {DECISION}; build needs newer feedback")
        self.record["round_limit"] = self.round + self.config["max_rounds"]
        self.feedback = newest[0]
        return f"feedback-{newest[0]}"

    def check_rejection(self):
        """needs-info / needs-human -> rejected: rejection.md starts REJECTED (002 FR-004)."""
        text = read_text(self.job_dir / REJECTION)
        if text is None:
            self.refuse(f"no rejection file {REJECTION}; rejected needs it, starting {REJECTED}")
        line = first_line(text)
        if line != REJECTED:
            found = f"'{line}'" if line else "empty"
            self.refuse(f"{REJECTION}'s first line is {found}; rejected needs {REJECTED}")
        self.rejection = text

    def operator_file(self, data):
        """The feedback or rejection file the operator's text makes: (name, content).

        Checked before anything is written: the stage, the text (UTF-8, not
        empty or only whitespace, CRLF and CR made LF) and the operator.
        """
        if self.to == "build" and self.stage != "needs-human":
            self.refuse(f"the job is in {self.stage}; feedback needs the job in needs-human")
        if self.to == "rejected" and self.stage not in WAITING:
            self.refuse(f"the job is in {self.stage}; reject needs the job in needs-info or "
                        f"needs-human")
        what = "feedback" if self.to == "build" else "reason"
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            self.refuse(f"the {what} is not UTF-8")
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip():
            self.refuse(f"the {what} is empty")
        try:
            operator = self.forge.operator(self.project_root)
        except factory_forge.ForgeError as e:
            self.refuse(str(e))
        if self.to == "rejected":
            return REJECTION, f"{REJECTED}\nBY: {operator}\nFROM: {self.stage}\n\n{text}"
        try:
            names = [p.name for p in self.job_dir.iterdir()]
        except OSError as e:
            self.refuse(f"{self.job_dir}: cannot list: {e.strerror or e}")
        numbers = [int(m.group(1)) for m in map(FEEDBACK_FILE.match, names) if m]
        return f"feedback-{max(numbers, default=0) + 1}.md", f"BY: {operator}\n\n{text}"

    def check_approval(self):
        """approve -> merging: only the merge command, and decision.md says APPROVE."""
        if not self.by_merge:
            self.refuse(f"merging is entered only by the merge command: "
                        f"factory_ledger.py merge {self.id}")
        text = read_text(self.job_dir / DECISION)
        if text is None:
            self.refuse(f"no decision file {DECISION}; merging needs it to say {APPROVE}")
        line = first_line(text)
        if line != APPROVE:
            found = f"'{line}'" if line else "empty"
            self.refuse(f"{DECISION}'s first line is {found}; merging needs {APPROVE}")

    def check_merge_failure(self):
        """merging -> needs-human: only the merge command, with its reason (007 FR-004)."""
        if not self.by_merge or not self.why:
            self.refuse(f"merging -> needs-human is made only by the merge command, with its "
                        f"reason: factory_ledger.py merge {self.id}")
        return self.why

    def check_blocked(self):
        """build -> needs-human: build.md is BLOCKED for this round; its ## Blocked is the why."""
        current = self.round
        needed = f"STATUS: BLOCKED (round {current})"
        text = read_text(self.job_dir / "build.md")
        if text is None:
            self.refuse(f"no build report build.md; needs-human needs {needed}")
        line = first_line(text)
        if line != needed:
            found = f"'{line}'" if line else "empty"
            self.refuse(f"build.md's first line is {found}; needs-human needs {needed}")
        blocked = report_section(text, "## Blocked")
        if not blocked:
            self.refuse("build.md has no ## Blocked section to give as the reason")
        return blocked

    def check_gate_pass(self):
        """gate -> review: the round's gate record says PASS; every routed review is pending."""
        name = f"round-{self.round}/checks.md"
        found = header(read_text(self.job_dir / name)).get("GATE")
        if found is None:
            self.refuse(f"gate record {name} has no GATE header; review needs GATE: PASS")
        words = found.split()
        if not words or words[0] != "PASS":
            self.refuse(f"gate record {name} says GATE: {found}; review needs GATE: PASS")
        self.record["reviews"] = {reviewer: "pending" for reviewer in routed_names(self.record)}

    def check_reviews_pass(self):
        """review -> approve: every routed reviewer's review says VERDICT: PASS."""
        current = self.round
        routed = routed_names(self.record)
        if not routed:
            self.refuse("no routed reviewers recorded; approve needs their reviews")
        for name in routed:
            path = f"round-{current}/review-{name}.md"
            state = review_state(self.job_dir / path)
            if state == "pending":
                self.refuse(f"reviewer {name} has no review {path}; approve needs every "
                            f"routed review to say VERDICT: PASS")
            if state == "invalid":
                self.refuse(f"reviewer {name}'s review {path} has no valid verdict; approve "
                            f"needs every routed review to say VERDICT: PASS")
            if state == "CHANGES":
                self.refuse(f"reviewer {name}'s review {path} says {CHANGES}; approve needs "
                            f"every routed review to say VERDICT: PASS")

    def check_escalation(self):
        """approve -> needs-human: decision.md's first line is exactly ESCALATE."""
        text = read_text(self.job_dir / DECISION)
        if text is None:
            self.refuse(f"no decision file {DECISION}; needs-human needs it to say {ESCALATE}")
        line = first_line(text)
        if line != ESCALATE:
            found = f"'{line}'" if line else "empty"
            self.refuse(f"{DECISION}'s first line is {found}; needs-human needs {ESCALATE}")

    def check_merged(self):
        """-> merged: the job's recorded PR is merged on the forge (002 FR-004)."""
        pr = self.record.get("pr")
        if not is_int(pr):
            self.refuse("no PR recorded; merged needs the job's PR merged on the forge")
        try:
            merged = self.forge.pr_merged(self.project_root, pr)
        except factory_forge.ForgeError as e:
            self.refuse(str(e))
        if not merged:
            self.refuse(f"PR #{pr} is not merged; merged needs the job's PR merged on the forge")

    def check_intake_decision(self):
        needed = INTAKE_DECISIONS[self.to]
        text = read_text(self.job_dir / "intake.md")
        if text is None:
            self.refuse(f"no intake file intake.md; {self.to} needs DECISION: {needed}")
        found = header(text).get("DECISION")
        if found is None:
            self.refuse(f"intake.md has no DECISION header; {self.to} needs DECISION: {needed}")
        if found != needed:
            self.refuse(f"intake.md says DECISION: {found}; {self.to} needs DECISION: {needed}")
        self.intake = text
        if self.to == "spec":
            routed = self.record.get("routed")
            if not isinstance(routed, dict) or not routed:
                self.refuse("no routed agents recorded; spec needs the routing recorded")

    def check_gate_commit(self):
        name = f"round-{self.round}/checks.md"
        text = read_text(self.job_dir / name)
        if text is None:
            self.refuse(f"no gate record {name}; run the gate again")
        commit = header(text).get("COMMIT")
        if not commit:
            self.refuse(f"gate record {name} has no COMMIT line; run the gate again")
        head = head_commit(self.workspace())
        if commit != head:
            self.refuse(
                f"gate record {name} names commit {commit}, but the workspace HEAD is "
                f"{head}; run the gate again"
            )

    def check_build_report(self):
        current = self.round
        needed = f"STATUS: READY (round {current})"
        text = read_text(self.job_dir / "build.md")
        if text is None:
            self.refuse(f"no build report build.md; gate needs {needed}")
        line = first_line(text)
        match = READY_LINE.match(line)
        if match:
            if int(match.group(1)) != current:
                self.refuse(
                    f"build.md is READY for round {match.group(1)}, but the job is in "
                    f"round {current}; gate needs {needed}"
                )
            return text
        if NO_ROUND_LINE.match(line):
            self.refuse(f"build.md's first line '{line}' names no round; gate needs {needed}")
        found = f"'{line}'" if line else "empty"
        self.refuse(f"build.md's first line is {found}; gate needs {needed}")

    def check_workspace(self, workspace, base_ref):
        code, out = git(workspace, "symbolic-ref", "-q", "--short", "HEAD", check=False)
        if code != 0:
            self.refuse(f"workspace {workspace} has a detached HEAD; it must be on {self.branch}")
        found = out.decode("utf-8", "replace").strip()
        if found != self.branch:
            self.refuse(f"workspace {workspace} is on branch {found}; it must be on {self.branch}")
        status = git_text(workspace, "status", "--porcelain", "--untracked-files=all")
        if status:
            entries = status.splitlines()
            more = f" and {len(entries) - 1} more" if len(entries) > 1 else ""
            self.refuse(
                f"workspace {workspace} has uncommitted changes: {entries[0].strip()}{more}"
            )
        code, _ = git(workspace, "rev-parse", "-q", "--verify", f"{base_ref}^{{commit}}",
                      check=False)
        if code != 0:
            self.refuse(f"workspace {workspace} has no remote base {base_ref}")
        ahead = git_text(workspace, "rev-list", "--count", f"{base_ref}..HEAD")
        if ahead == "0":
            self.refuse(f"branch {self.branch} has no commit on top of {base_ref}")

    def publish(self):
        """build -> gate: check the evidence, then publish the branch (FR-014)."""
        report = self.check_build_report()
        base = self.config["base_branch"]
        base_ref = f"{REMOTE}/{base}"
        workspace = self.workspace()
        self.check_workspace(workspace, base_ref)
        spec = read_text(self.job_dir / "spec.md")
        if spec is None:
            self.refuse("no spec file spec.md to title the PR")
        title = spec_title(spec)
        if not title:
            self.refuse("spec.md has no '# ' heading to title the PR")
        summary = build_summary(report)
        if not summary:
            self.refuse("build.md has no ## Summary section for the PR body")
        issue = self.record.get("issue")
        if not isinstance(issue, int) or isinstance(issue, bool):
            self.refuse(f"the record has no issue number (found {json.dumps(issue)})")

        push(workspace, self.branch)
        try:
            prs = self.forge.open_prs(workspace, self.branch)
            if len(prs) > 1:
                numbers = ", ".join(f"#{pr['number']}" for pr in prs)
                self.refuse(f"branch {self.branch} has more than one open PR: {numbers}")
            if prs:
                pr = prs[0]
            else:
                body = f"Closes #{issue}\n\n{summary}"
                pr = self.forge.create_draft_pr(workspace, base, self.branch, title, body)
            number_changelog(workspace, base_ref, self.branch, pr["number"])
            head = head_commit(workspace)
            remote = remote_branch_commit(workspace, self.branch)
            if head != remote:
                self.refuse(
                    f"the remote {self.branch} is at {remote or 'nothing'}, "
                    f"but the workspace HEAD is {head}"
                )
            prs = self.forge.open_prs(workspace, self.branch)
            if len(prs) > 1:
                numbers = ", ".join(f"#{p['number']}" for p in prs)
                self.refuse(f"branch {self.branch} has more than one open PR: {numbers}")
        except factory_forge.ForgeError as e:
            self.refuse(str(e))
        self.record["pr"] = pr["number"]
        self.record["pr_url"] = pr["url"]
        self.record["branch"] = self.branch


def move(jobs_dir, job, to, config, forge, project_root=None, cause="move"):
    """Move a job under its lock, or raise Refusal.

    Checks and evidence, then the local writes, then the save, then the move
    event (cause), then the forge writes (still under the lock), then the
    terminal cleanup. Return the job
    id, the saved record, the forge writes' warning and the cleanup's warning
    (each None when there is none). A failed forge write never undoes the move.
    """
    jobs_dir = Path(jobs_dir)
    project_root = jobs_dir.parent.parent if project_root is None else project_root
    job_dir = find_job(jobs_dir, job)
    record, failed, warning = make_move(job_dir, to, config, forge, project_root, cause=cause)
    return job_dir.name, record, failed, warning


def make_move(job_dir, to, config, forge, project_root, by_merge=False, why=None,
              cause="move"):
    """move() for a found job folder. by_merge and why are the merge command's evidence.

    The event log gets a move event after the save, with cause, or a refused
    event with cause as the operation. Return the saved record, the forge
    writes' warning (with a failed event append's, joined by "; ") and the
    cleanup's warning.
    """
    with job_lock(job_dir):
        before = None
        try:
            before = read_record(job_dir)
            step = Move(job_dir, dict(before), to, config, forge, project_root)
            step.by_merge, step.why = by_merge, why
            record = step.run()
            save_record(job_dir, record)
        except Refusal as e:
            log_refusal(job_dir, cause, before, to, e)
            raise
        failed = join_warnings(step.keep_decision(), step.log_move(cause), step.make_effects())
    warning = cleanup(project_root, job_dir.name) if record["stage"] in TERMINAL else None
    return record, failed, warning


def join_warnings(*warnings):
    """The warning lines that are not None, joined by "; ", or None."""
    return "; ".join(w for w in warnings if w) or None


def operator_move(jobs_dir, job, to, data, config, forge, project_root=None):
    """The feedback (to build) and reject (to rejected) commands, or raise Refusal.

    Under the job's lock: check the stage, the operator's text and the
    operator, write the feedback or rejection file, then make the move as
    move() does, logged with the cause feedback or reject. A refused move puts
    the file back as it was, then logs the refusal. Return the job
    id, the file's name, the saved record, the forge writes' warning and the
    cleanup's warning.
    """
    jobs_dir = Path(jobs_dir)
    project_root = jobs_dir.parent.parent if project_root is None else project_root
    job_dir = find_job(jobs_dir, job)
    cause = "feedback" if to == "build" else "reject"
    with job_lock(job_dir):
        before = None
        try:
            before = read_record(job_dir)
            step = Move(job_dir, dict(before), to, config, forge, project_root)
            name, text = step.operator_file(data)
            path = job_dir / name
            try:
                previous = path.read_bytes()
            except FileNotFoundError:
                previous = None
            except OSError as e:
                step.refuse(f"{path}: cannot read: {e.strerror or e}")
            try:
                write_text(path, text)
                record = step.run()
                save_record(job_dir, record)
            except BaseException:
                with contextlib.suppress(OSError):
                    if previous is None:
                        path.unlink()
                    else:
                        path.write_bytes(previous)
                raise
        except Refusal as e:
            log_refusal(job_dir, cause, before, to, e)
            raise
        failed = join_warnings(step.keep_decision(), step.log_move(cause), step.make_effects())
    warning = cleanup(project_root, job_dir.name) if record["stage"] in TERMINAL else None
    return job_dir.name, name, record, failed, warning


def answer(jobs_dir, job, data, forge, project_root=None):
    """The answer command (spec 016 US3.5): post the operator's words on the issue.

    The job must be in needs-info. The words are posted unchanged, without the
    marker, so they count as a reply (spec 003 FR-005); words whose first line
    is the marker are refused. Nothing in the job folder changes. Return the
    job id and the issue number, or raise Refusal.
    """
    jobs_dir = Path(jobs_dir)
    project_root = jobs_dir.parent.parent if project_root is None else project_root
    job_dir = find_job(jobs_dir, job)
    prefix = f"{job_dir.name}: "
    record = read_record(job_dir)
    stage = record.get("stage")
    if stage != "needs-info":
        raise Refusal(one_line(f"{prefix}the job is in {stage}; answer needs the job in "
                               f"needs-info"))
    issue = record.get("issue")
    if not is_int(issue):
        raise Refusal(one_line(f"{prefix}the record has no issue number (found "
                               f"{json.dumps(issue)})"))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refusal(f"{prefix}the answer is not UTF-8") from None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise Refusal(f"{prefix}the answer is empty")
    if text.split("\n", 1)[0].strip() == factory_forge.MARKER:
        raise Refusal(f"{prefix}the answer's first line is the factory marker "
                      f"{factory_forge.MARKER}; an answer must not start with it")
    try:
        forge.reply(project_root, issue, text)
    except factory_forge.ForgeError as e:
        raise Refusal(one_line(f"{prefix}{e}")) from None
    return job_dir.name, issue


def request(jobs_dir, data, config, forge, project_root=None):
    """The request command (spec 016 US3.6): create a queue-labeled issue.

    The text's first line, stripped, is the title; everything after the first
    LF is the body, unchanged. Return the new issue number, or raise Refusal.
    """
    jobs_dir = Path(jobs_dir)
    project_root = jobs_dir.parent.parent if project_root is None else project_root
    queue_label = config_label(config, "queue")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refusal("the request is not UTF-8") from None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    title, _, body = text.partition("\n")
    title = title.lstrip("﻿").strip()
    if not title:
        raise Refusal("the request has no title on its first line")
    if not body.strip():
        raise Refusal("the request has no body after its title line")
    try:
        number = forge.create_issue(project_root, title, body)["number"]
    except factory_forge.ForgeError as e:
        raise Refusal(str(e)) from None
    try:
        forge.add_label(project_root, number, queue_label)
    except factory_forge.ForgeError as e:
        raise Refusal(one_line(f"created issue #{number}, but could not add the label "
                               f"{queue_label}: {e}; add the label by hand")) from None
    return number


# ---- queue -----------------------------------------------------------------

def utc_time(value):
    """An ISO 8601 time as an aware UTC datetime, or None when it isn't one."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def author_replied(record, comments, author, operator):
    """FR-005: the author or the operator commented after the cutoff.

    The cutoff is the latest factory comment, or the record's ended_at (the
    time the job entered needs-info) when the issue has none yet.
    """
    kept = []
    for attribution, created, _ in kept_comments(comments, author, operator):
        when = utc_time(created)
        if when is None:
            raise Refusal(one_line(f"issue {record.get('issue')}: comment time {created!r} "
                                   f"is not an ISO 8601 time"))
        kept.append((attribution == "factory", when))
    factory = [when for is_factory, when in kept if is_factory]
    cutoff = max(factory) if factory else utc_time(record.get("ended_at"))
    if cutoff is None:
        return False
    return any(not is_factory and when > cutoff for is_factory, when in kept)


def merged_pre_pass(jobs_dir, project_root, config, forge, err):
    """FR-004: move every unfinished job whose PR is merged, then clean up.

    The move is the locked, evidence-checked move. A refused move (a race),
    a failed forge write after the move and every cleanup warning is one
    stderr line; a forge error before any move is raised.
    """
    for folder in all_jobs(jobs_dir):
        try:
            record = read_record(folder)
        except Refusal:
            continue
        pr = record.get("pr")
        if record.get("stage") in TERMINAL or not is_int(pr):
            continue
        if not forge.pr_merged(project_root, pr):
            continue
        try:
            # The sweep below retries the move's cleanup and prints its warning.
            _, _, failed, _ = move(jobs_dir, folder.name, "merged", config, forge,
                                   project_root, cause="queue")
        except (Refusal, UsageError) as e:
            print(one_line(f"{TOOL}: {e}"), file=err)
            continue
        if failed:
            print(one_line(f"{TOOL}: {failed}"), file=err)
    sweep(jobs_dir, project_root, err)


def row_key(row):
    """Sort rows by issue number, then by job id."""
    return (int(row[1]) if row[1].isdigit() else sys.maxsize, row[2])


def job_row(action, note, job_id, record):
    """A job's row: (action, issue, job, stage, note), "-" for a missing value."""
    issue = record.get("issue")
    stage = record.get("stage")
    return (action, str(issue) if is_int(issue) else NONE, job_id,
            stage if isinstance(stage, str) and stage else NONE, note)


def queue_rows(jobs_dir, project_root, concurrency, label, forge):
    """The rows in FR-002 order: running resumes, candidates, then the rest."""
    jobs = []
    for folder in all_jobs(jobs_dir):
        try:
            jobs.append((folder.name, read_record(folder)))
        except Refusal:
            continue
    listed = {item["number"] for item in forge.open_issues(project_root, label)
              if item["state"] == "open" and label in item["labels"]}
    operator = []
    running, candidates, rest = [], [], []
    for job_id, record in jobs:
        stage = record.get("stage")
        issue = record.get("issue")
        row = functools.partial(job_row, job_id=job_id, record=record)
        if stage == "merged":
            rest.append(row("skip", "merged"))
        elif stage == "rejected":
            rest.append(row("skip", f"rejected: delete {(Path(jobs_dir) / job_id).as_posix()} "
                                    f"to retry"))
        elif stage not in STAGES or not is_int(issue):
            rest.append(row("skip", "invalid record: no known stage or issue number"))
        elif issue not in listed:
            state = forge.issue(project_root, issue)["state"]
            rest.append(row("skip", "issue closed" if state != "open"
                            else f"issue lost the label {label}"))
        elif stage in RUNNING:
            running.append(row("resume", f"round {record.get('round', 0)}"))
        elif stage == "needs-info":
            author = forge.issue(project_root, issue)["author"]
            comments = forge.issue_comments(project_root, issue)
            if not operator:
                operator.append(forge.operator(project_root))
            if author_replied(record, comments, author, operator[0]):
                candidates.append(row("resume", "author replied"))
            else:
                rest.append(row("wait", "waiting for the author"))
        else:
            pr = record.get("pr")
            rest.append(row("wait", f"merge PR #{pr}, or give feedback" if is_int(pr)
                            else "give feedback"))
    named = {record.get("issue") for _, record in jobs}
    candidates += [("new", str(number), NONE, NONE, NONE)
                   for number in listed if number not in named]
    # FR-003: a running job holds its slot even when its issue is closed or unlabeled.
    held = sum(1 for _, record in jobs if record.get("stage") in RUNNING)
    free = max(0, concurrency - held)
    candidates.sort(key=row_key)
    candidates[free:] = [("hold",) + row[1:4] + (f"concurrency {concurrency} reached",)
                         for row in candidates[free:]]
    return sorted(running, key=row_key) + candidates + sorted(rest, key=row_key)


def queue(jobs_dir, config, forge, err, project_root=None):
    """The queue (spec 003 User Story 1): the pre-pass, then the rows.

    Return a list of (action, issue, job, stage, note); raise Refusal on a
    configuration or forge error.
    """
    jobs_dir = Path(jobs_dir)
    project_root = jobs_dir.parent.parent if project_root is None else project_root
    concurrency, _, _, label = create_settings(config)
    try:
        merged_pre_pass(jobs_dir, project_root, config, forge, err)
        return queue_rows(jobs_dir, project_root, concurrency, label, forge)
    except factory_forge.ForgeError as e:
        raise Refusal(str(e)) from None
