"""The Job Ledger: the only writer of job records (spec 002).

The next command (spec 025 User Stories 1 and 2, in factory_next.py) makes
every move a job's files and exit codes decide (routing, the intake
decisions, spec -> build, build -> gate, the Gate, the review decision, the
merge), then prints zero or more "MOVED <id> #<issue>: <what>" lines and the
next action: SPAWN <agent> <model> <name> and the prompt line, RESUME <name>
and the message line, WAIT, DONE <stage> or STOP <reason>. It saves the
record, synced, with its next bookkeeping before it prints, and writes UTF-8.

The merge command (spec 007) is the only way the factory merges a job's PR.
It needs a job in approve or merging with an integer pr, a merge_method of
merge, squash or rebase (merge when absent), the needs-human label configured
and the workspace present; otherwise it refuses and changes nothing. It first
asks the forge whether the PR is merged: if it is, the job moves straight to
merged. Otherwise approve -> merging (decision.md's first line exactly
APPROVE); a merging job resumes the whole flow from the start. In the
workspace, never the main checkout, it fetches origin/<base> and runs git merge
--no-edit origin/<base> on factory/<id>; a conflict is aborted. The Gate is
skipped only when the sync left HEAD unchanged, round-<N>/checks.md says GATE:
PASS with COMMIT: HEAD, and merge_gate is changed or absent: merge then writes
round-<N>/merge-checks.md as GATE: PASS, COMMIT: <HEAD> and a ## Summary line
saying why. Otherwise the Gate runs again as a merge-time run, which writes
round-<N>/merge-checks.md and merge-checks.log. After a PASS it pushes only
factory/<id>, checks that the remote branch is at merge-checks.md's COMMIT,
marks the PR ready and merges it on the forge with merge_method, guarded by
that commit. Then it deletes the remote branch (a deletion that fails while the
branch still exists is a warning) and moves the job to merged, which cleans the
workspace up; it prints "<id>: merged PR #<n>". Every failure once the job is
in merging writes decision.md (ESCALATE, ## Why and the reason), moves the job
to needs-human and prints "<id>: needs-human: <reason>". The job lock is held
only during each move, never while the checks run. The plain move command
refuses -> merging and merging -> needs-human: they need merge's evidence.

    python3 -B factory_ledger.py move <job> <stage>
    python3 -B factory_ledger.py sync <job>
    python3 -B factory_ledger.py live [job ...]
    python3 -B factory_ledger.py review <job> <reviewer>  < review text
    python3 -B factory_ledger.py feedback <job>  < feedback text
    python3 -B factory_ledger.py reject <job>  < reason
    python3 -B factory_ledger.py answer <job>  < answer text
    python3 -B factory_ledger.py request  < title line, then body
    python3 -B factory_ledger.py summary [job ...]
    python3 -B factory_ledger.py create <issue>
    python3 -B factory_ledger.py cleanup
    python3 -B factory_ledger.py queue
    python3 -B factory_ledger.py merge <job>
    python3 -B factory_ledger.py next <job> [<name> [--limit]]
    python3 -B factory_ledger.py run-start
    python3 -B factory_ledger.py run-end <id>

<job> is a job id or an issue number; <issue> is an issue number. run-end
exits 2 for a malformed <id>, 1 for an unknown one or a configuration or
adapter failure, else 0. Exit codes:
0 moved, synced, saved, summarized, created, cleaned up or queue printed
(feedback, reject, answer and request included; merge reaching merged or
needs-human), 1 refused, 2 usage
error (an unknown job or a non-numeric issue included). cleanup exits 0 even
with warnings. live exits 0 when it refreshed (a bad stuck_runs only adds a
stderr line) and 1 for an unknown job or any error, saving nothing for an
unknown job. next exits 0 whenever it printed an action, STOP included, 1
when the configuration or the host adapter can't be loaded, and 2 for a usage
error or an unknown job.
"""

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import json
import os
import subprocess
from pathlib import Path

import factory_config
import factory_forge
import factory_gate
import factory_hosts
import factory_next
from factory_jobs import (
    ISSUE_NUMBER, JOBS_DIR, REMOTE, TOOL, Refusal, UsageError, config_label, create, find_job,
    git, git_text, head_commit, header, is_int, job_lock, log_refusal, one_line, push,
    read_record, read_text, refresh_snapshot, refusal_line, remote_branch_commit, round_number,
    run_cleanup, run_review, run_summary, write_text,
)
from factory_moves import Move, answer, make_move, move, operator_move, queue, request
from factory_runs import run_live, run_run_end, run_run_start, run_sync


# ---- merge (spec 007) --------------------------------------------------------

MERGE_STAGES = ("approve", "merging")
MERGE_METHODS = ("merge", "squash", "rebase")
MERGE_RECORD = "merge-checks.md"
CONFLICT = "CONFLICT"


class MergeFailure(Exception):
    """A failure once the job is in merging (007 FR-004).

    reason is one line; detail, when there is one, goes below it in decision.md.
    """

    def __init__(self, reason, detail=""):
        super().__init__(one_line(reason))
        self.reason = one_line(reason)
        self.detail = detail


def git_output(workspace, *args):
    """Run git in the workspace; return (exit code, stdout and stderr as one text)."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        done = subprocess.run(
            ["git", "-C", str(workspace)] + list(args),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
        )
    except OSError as e:
        raise Refusal(one_line(f"cannot run git: {e.strerror or e}")) from None
    return done.returncode, done.stdout.decode("utf-8", "replace")


def merge_settings(job_dir, record, config, project_root):
    """merge's checks before the job enters merging. Return (pr, method, round, workspace)."""
    job_id = Path(job_dir).name
    stage = record.get("stage")
    if stage not in MERGE_STAGES:
        raise Refusal(one_line(f"{job_id}: the job is in {stage}; merge needs the job in "
                               f"approve or merging"))
    pr = record.get("pr")
    if not is_int(pr):
        raise Refusal(one_line(f"{job_id}: the record has no PR number (found "
                               f"{json.dumps(pr)}); merge needs the job's PR"))
    method = config.get("merge_method", "merge")
    if not isinstance(method, str) or method not in MERGE_METHODS:
        choices = " or ".join(json.dumps(m) for m in MERGE_METHODS)
        raise Refusal(one_line(f"{job_id}: configuration merge_method must be {choices}, "
                               f"found {json.dumps(method)}"))
    try:
        config_label(config, "needs_human")
    except Refusal as e:
        raise Refusal(one_line(f"{job_id}: {e}")) from None
    current = round_number(record)
    if current is None:
        raise Refusal(one_line(f"{job_id}: the record has no round number (found "
                               f"{json.dumps(record.get('round'))})"))
    workspace = Move(job_dir, record, "merging", config, None, project_root).workspace()
    return pr, method, current, workspace


def check_merge_workspace(workspace, branch):
    """The workspace is on the job branch with nothing uncommitted, or MergeFailure."""
    code, out = git(workspace, "symbolic-ref", "-q", "--short", "HEAD", check=False)
    found = out.decode("utf-8", "replace").strip()
    if code != 0 or found != branch:
        raise MergeFailure(f"workspace {workspace} is not on {branch} "
                           f"(found {found or 'a detached HEAD'})")
    status = git_text(workspace, "status", "--porcelain", "--untracked-files=all")
    if status:
        raise MergeFailure(f"workspace {workspace} has uncommitted changes: "
                           f"{status.splitlines()[0].strip()}")


def sync_with_base(workspace, branch, base):
    """007 FR-002: merge a freshly fetched origin/<base> into the branch in the workspace.

    On a conflict the merge is aborted and MergeFailure carries git's output.
    """
    try:
        git(workspace, "fetch", "-q", REMOTE, f"+refs/heads/{base}:refs/remotes/{REMOTE}/{base}")
    except Refusal as e:
        raise MergeFailure(f"fetching {REMOTE}/{base} failed: {e.detail or e}") from None
    code, output = git_output(workspace, "merge", "--no-edit", f"{REMOTE}/{base}")
    if code != 0:
        git(workspace, "merge", "--abort", check=False)
        conflicts = [line.strip() for line in output.splitlines() if line.startswith(CONFLICT)]
        found = "; ".join(conflicts) or one_line(output) or f"exit {code}"
        raise MergeFailure(
            f"syncing {branch} with {REMOTE}/{base} failed, so the merge was aborted: {found}",
            "```\n" + output.rstrip("\n") + "\n```",
        )


def skip_reason(folder, current, head, before, base, config):
    """007 FR-003: why the Gate may be skipped, or None when it must run again."""
    text = read_text(folder / "checks.md")
    fields = header(text) if text is not None else {}
    mode = config.get("merge_gate")
    if (head != before or fields.get("GATE", "").split()[:1] != ["PASS"]
            or fields.get("COMMIT") != head or mode not in (None, "changed")):
        return None
    setting = "changed" if mode else "absent, which means changed"
    return (f"Gate skipped: syncing with {REMOTE}/{base} changed nothing, "
            f"round-{current}/checks.md says PASS for commit {head}, and merge_gate is "
            f"{setting}.")


def gate_for_merge(jobs_dir, job_id, folder, current, head, before, config, hosts_dir,
               project_root, env):
    """Skip the Gate or run it as a merge-time run; return the commit merge-checks.md passed."""
    reason = skip_reason(folder, current, head, before, config["base_branch"], config)
    if reason is not None:
        write_text(folder / MERGE_RECORD,
                   f"GATE: PASS\nCOMMIT: {head}\n\n## Summary\n- {reason}\n")
        return head
    try:
        verdict, gated, path, reasons = factory_gate.merge_run(
            jobs_dir, job_id, config, hosts_dir, project_root, env)
    except (factory_gate.GateError, Refusal, UsageError, factory_config.ConfigError,
            factory_hosts.HostError) as e:
        raise MergeFailure(f"the merge-time Gate couldn't run: {e}") from None
    if verdict != "PASS":
        raise MergeFailure(f"the merge-time Gate failed: {'; '.join(reasons)}; see {path}")
    return gated


def merge_steps(job_dir, workspace, pr, method, current, config, forge, hosts_dir,
                project_root, env, warnings):
    """From merging: sync, the Gate or its skip, push, ready, the forge merge, delete.

    Raise MergeFailure, or Refusal from a git command, on any failure before
    the forge merged the PR. A failed branch deletion is only a warning.
    """
    job_dir = Path(job_dir)
    branch = f"factory/{job_dir.name}"
    base = config["base_branch"]
    ws = workspace.as_posix()
    check_merge_workspace(ws, branch)
    before = head_commit(ws)
    sync_with_base(ws, branch, base)
    gated = gate_for_merge(job_dir.parent, job_dir.name, job_dir / f"round-{current}", current,
                       head_commit(ws), before, config, hosts_dir, project_root, env)
    try:
        push(ws, branch)
    except Refusal as e:
        raise MergeFailure(f"pushing {branch} failed: {e.detail or e}") from None
    remote = remote_branch_commit(ws, branch)
    if remote != gated:
        raise MergeFailure(f"the remote {branch} is at {remote or 'nothing'}, but "
                           f"{MERGE_RECORD} passed commit {gated}")
    try:
        forge.mark_ready(ws, pr)
    except factory_forge.ForgeError as e:
        raise MergeFailure(f"couldn't mark PR #{pr} ready: {e}") from None
    try:
        forge.merge_pr(ws, pr, method, gated)
    except factory_forge.ForgeError as e:
        raise MergeFailure(f"the forge couldn't merge PR #{pr}: {e}") from None
    try:
        forge.delete_branch(ws, branch)
    except factory_forge.ForgeError as e:
        try:
            left = remote_branch_commit(ws, branch)
        except Refusal:
            left = "unknown"
        if left:
            warnings.append(one_line(f"{job_dir.name}: merged PR #{pr}, but couldn't delete "
                                     f"the remote branch {branch}: {e}; do it by hand"))


def merge(jobs_dir, job, config, forge, hosts_dir, project_root=None, env=None):
    """The merge command (spec 007): merge an approved job's PR through the forge.

    Return (job id, the line to print, [warning lines]); raise Refusal before
    the job enters merging. Each stage change is a locked move, logged with
    the cause merge; the lock is not held while the checks run. A refusal of
    merge's own (not a refused move, which is logged already) is logged too.
    """
    jobs_dir = Path(jobs_dir)
    project_root = jobs_dir.parent.parent if project_root is None else project_root
    env = os.environ if env is None else env
    job_dir = find_job(jobs_dir, job)
    try:
        return merge_job(job_dir, config, forge, hosts_dir, project_root, env)
    except Refusal as e:
        if not e.logged:
            with contextlib.suppress(OSError), job_lock(job_dir):
                try:
                    record = read_record(job_dir)
                except Refusal:
                    record = None
                log_refusal(job_dir, "merge", record, None, e)
        raise


def merge_job(job_dir, config, forge, hosts_dir, project_root, env):
    """merge() for a found job folder."""
    job_id = job_dir.name
    record = read_record(job_dir)
    pr, method, current, workspace = merge_settings(job_dir, record, config, project_root)
    entered = record["stage"] == "merging"
    warnings = []

    def step(to, why=None):
        _, failed, warning = make_move(job_dir, to, config, forge, project_root, True, why,
                                       cause="merge")
        warnings.extend(w for w in (failed, warning) if w)

    try:
        try:
            merged = forge.pr_merged(project_root, pr)
        except factory_forge.ForgeError as e:
            raise MergeFailure(f"couldn't read whether PR #{pr} is merged: {e}") from None
        if not merged:
            if not entered:
                step("merging")
                entered = True
            merge_steps(job_dir, workspace, pr, method, current, config, forge, hosts_dir,
                        project_root, env, warnings)
        step("merged")
        return job_id, f"{job_id}: merged PR #{pr}", warnings
    except (MergeFailure, Refusal) as e:
        if not entered:
            if isinstance(e, Refusal):
                raise
            raise Refusal(one_line(f"{job_id}: {e}")) from None
        failure = e if isinstance(e, MergeFailure) else MergeFailure(
            str(e).removeprefix(f"{job_id}: "))
    why = failure.reason + (f"\n\n{failure.detail}" if failure.detail else "")
    step("needs-human", why)
    return job_id, f"{job_id}: needs-human: {failure.reason}", warnings


def run_merge(jobs_dir, job, shipped_path, local_path, hosts_dir, forge, out, err):
    """The merge command: exit 0 on merged or needs-human, 1 refused, 2 usage error."""
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    try:
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        forge = factory_forge.Forge() if forge is None else forge
        _, line, warnings = merge(jobs_dir, job, config, forge, hosts_dir)
    except UsageError as e:
        print(one_line(f"{TOOL}: {e}"), file=err)
        return 2
    except (Refusal, factory_config.ConfigError) as e:
        print(refusal_line(e), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    print(line, file=out)
    for warning in warnings:
        print(one_line(f"{TOOL}: {warning}"), file=err)
    return 0


# ---- command line ------------------------------------------------------------

class Parser(argparse.ArgumentParser):
    def __init__(self, *args, out=None, err=None, **kwargs):
        self.out = out
        self.err = err
        super().__init__(*args, **kwargs)

    def print_help(self, file=None):
        super().print_help(file or self.out)

    def error(self, message):
        print(one_line(f"{TOOL}: {message}"), file=self.err)
        sys.exit(2)


def main(argv=None, jobs_dir=None, shipped_path=None, local_path=None, hosts_dir=None,
         forge=None, adapter=None, out=None, err=None, inp=None, gate=None, router=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    parser = Parser(prog=TOOL, description="The Job Ledger: move jobs between stages.",
                    out=out, err=err)
    commands = parser.add_subparsers(dest="command", metavar="command", required=True)
    move_parser = commands.add_parser(
        "move", help="move a job to a stage", description="Move a job to a stage.",
        out=out, err=err,
    )
    move_parser.add_argument("job", help="a job id or an issue number")
    move_parser.add_argument("stage", help="the stage to move to")
    sync_parser = commands.add_parser(
        "sync", help="refresh a job's derived fields, cost, agent runs and metrics, running "
                     "the project metrics script",
        description="Refresh a job's derived fields from its files, its cost and its agent-run "
                    "log from the host's run records, its Factory metrics group, and its "
                    "project metrics from the project metrics script factory/metrics.sh, "
                    "when there is one.",
        out=out, err=err,
    )
    sync_parser.add_argument("job", help="a job id or an issue number")
    live_parser = commands.add_parser(
        "live", help="refresh the running-agents snapshot of jobs",
        description="Refresh the running-agents snapshot (running_agents) of the named jobs, "
                    "or of every job not in a terminal stage, from the host's run records, "
                    "and print '<id>: <n> running' per job. Runs no metrics script, forge "
                    "or git.",
        out=out, err=err,
    )
    live_parser.add_argument("job", nargs="*",
                             help="a job id or an issue number (default: every unfinished job)")
    review_parser = commands.add_parser(
        "review", help="save a reviewer's review, read from standard input",
        description="Save a routed reviewer's review for the job's current round. "
                    "The review text is read from standard input.", out=out, err=err,
    )
    review_parser.add_argument("job", help="a job id or an issue number")
    review_parser.add_argument("reviewer", help="the routed reviewer's name")
    feedback_parser = commands.add_parser(
        "feedback", help="give feedback on a needs-human job, read from standard input",
        description="Save the operator's feedback, read from standard input, as "
                    "feedback-<k>.md and move the needs-human job back to build.",
        out=out, err=err,
    )
    feedback_parser.add_argument("job", help="a job id or an issue number")
    reject_parser = commands.add_parser(
        "reject", help="reject a waiting job, the reason read from standard input",
        description="Save the operator's reason, read from standard input, as rejection.md "
                    "and move the needs-info or needs-human job to rejected.",
        out=out, err=err,
    )
    reject_parser.add_argument("job", help="a job id or an issue number")
    answer_parser = commands.add_parser(
        "answer", help="answer a needs-info job's question, read from standard input",
        description="Post the operator's answer, read from standard input, unchanged and "
                    "without the factory marker, on the needs-info job's issue. Changes no "
                    "job file.",
        out=out, err=err,
    )
    answer_parser.add_argument("job", help="a job id or an issue number")
    snapshot_parser = commands.add_parser(
        "snapshot", help="refresh a merged or rejected job's issue snapshot from the forge",
        description="Rewrite the merged or rejected job's issue.md from the forge's issue and "
                    "comments, with the same quoting and comment rules as create, and append "
                    "a snapshot event when it changed. Changes no other job file.",
        out=out, err=err,
    )
    snapshot_parser.add_argument("job", help="a job id or an issue number")
    commands.add_parser(
        "request", help="file a new queue-labeled issue, read from standard input",
        description="Create an issue from standard input: the first line is its title, "
                    "the rest its body. Then add the queue label and print the issue number.",
        out=out, err=err,
    )
    summary_parser = commands.add_parser(
        "summary", help="print a table of jobs",
        description="Print a table of jobs and their total cost; saves nothing.",
        out=out, err=err,
    )
    summary_parser.add_argument("job", nargs="*",
                                help="a job id or an issue number (default: every job)")
    create_parser = commands.add_parser(
        "create", help="create the job for an issue",
        description="Create the job for an open, queue-labeled issue: its folder, record, "
                    "issue snapshot and workspace.",
        out=out, err=err,
    )
    create_parser.add_argument("issue", help="an issue number")
    commands.add_parser(
        "cleanup", help="clean up every terminal job",
        description="Remove the worktree and local branch of every job in a terminal stage. "
                    "Prints only warnings and always exits 0.",
        out=out, err=err,
    )
    merge_parser = commands.add_parser(
        "merge", help="merge an approved job's PR",
        description="Move an approved job to merging, sync its branch with the base, run "
                    "the Gate again unless nothing changed, push, and merge its PR on the "
                    "forge. Any failure moves the job to needs-human.",
        out=out, err=err,
    )
    merge_parser.add_argument("job", help="a job id or an issue number")
    next_parser = commands.add_parser(
        "next", help="make a job's moves and print its next action",
        description="Make every move the job's files and exit codes decide, then print MOVED "
                    "lines and the next action: SPAWN, RESUME, WAIT, DONE or STOP. Without "
                    "<name>, start or resume the job's current step; with <name>, the agent "
                    "<name> returned; with --limit, it ended with a usage-limit error.",
        out=out, err=err,
    )
    next_parser.add_argument("job", help="a job id or an issue number")
    next_parser.add_argument("name", nargs="?", metavar="<name>",
                             help="the agent that returned, for example builder-<id>")
    next_parser.add_argument("--limit", action="store_true",
                             help="the agent <name> ended with a usage-limit error")
    commands.add_parser(
        "queue", help="print what to do with each issue",
        description="Move jobs whose PR is merged to merged, clean up terminal jobs, then "
                    "print one tab-separated row per job and per open queue-labeled issue: "
                    "action, issue, job, stage, note.",
        out=out, err=err,
    )
    commands.add_parser(
        "run-start", help="start a run summary and print its run id",
        description="Write a new run summary factory/logs/runs/<run id>.json with the run's "
                    "start time and print RUN <run id>.",
        out=out, err=err,
    )
    run_end_parser = commands.add_parser(
        "run-end", help="end a run summary with the orchestrator's usage",
        description="Set the run summary's end time and the orchestrator's usage, turns, "
                    "peak context and cost from the host's record of its session, then print "
                    "the cost and peak context. Changes no job file.",
        out=out, err=err,
    )
    run_end_parser.add_argument("run_id", metavar="<id>", help="the run id run-start printed")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code
    if args.command == "create" and not ISSUE_NUMBER.fullmatch(args.issue):
        print(one_line(f"{TOOL}: the issue must be a number, found {args.issue!r}"), file=err)
        return 2
    if args.command == "sync":
        return run_sync(JOBS_DIR if jobs_dir is None else jobs_dir, args.job, shipped_path,
                        local_path, hosts_dir, adapter, out, err)
    if args.command == "live":
        return run_live(JOBS_DIR if jobs_dir is None else jobs_dir, args.job, shipped_path,
                        local_path, hosts_dir, adapter, out, err)
    if args.command == "summary":
        return run_summary(JOBS_DIR if jobs_dir is None else jobs_dir, args.job, out, err)
    if args.command == "run-start":
        return run_run_start(JOBS_DIR if jobs_dir is None else jobs_dir, out, err)
    if args.command == "run-end":
        return run_run_end(JOBS_DIR if jobs_dir is None else jobs_dir, args.run_id, shipped_path,
                           local_path, hosts_dir, adapter, out, err)
    if args.command == "review":
        return run_review(JOBS_DIR if jobs_dir is None else jobs_dir, args.job, args.reviewer,
                          sys.stdin.buffer if inp is None else inp, out, err)
    if args.command == "cleanup":
        return run_cleanup(JOBS_DIR if jobs_dir is None else jobs_dir, err)
    if args.command == "merge":
        return run_merge(JOBS_DIR if jobs_dir is None else jobs_dir, args.job, shipped_path,
                         local_path, hosts_dir, forge, out, err)
    if args.command == "next":
        if args.limit and args.name is None:
            print(f"{TOOL}: --limit needs the agent <name>", file=err)
            return 2
        return factory_next.run_next(JOBS_DIR if jobs_dir is None else jobs_dir, args.job,
                                     args.name, args.limit, shipped_path, local_path,
                                     hosts_dir, forge, adapter, gate, router, merge, out, err)
    failed = warning = None
    try:
        config = factory_config.load(
            TOOL, shipped_path, local_path,
            factory_config.HostRegistry(factory_config.HOSTS_DIR if hosts_dir is None
                                        else hosts_dir),
        )
        forge = factory_forge.Forge() if forge is None else forge
        if args.command == "create":
            job_id, record, failed = create(JOBS_DIR if jobs_dir is None else jobs_dir,
                                            int(args.issue), config, forge)
        elif args.command == "queue":
            rows = queue(JOBS_DIR if jobs_dir is None else jobs_dir, config, forge, err)
        elif args.command in ("feedback", "reject"):
            data = (sys.stdin.buffer if inp is None else inp).read()
            to = "build" if args.command == "feedback" else "rejected"
            job_id, name, record, failed, warning = operator_move(
                JOBS_DIR if jobs_dir is None else jobs_dir, args.job, to, data, config, forge)
        elif args.command == "answer":
            data = (sys.stdin.buffer if inp is None else inp).read()
            job_id, issue = answer(JOBS_DIR if jobs_dir is None else jobs_dir, args.job, data,
                                   forge)
        elif args.command == "snapshot":
            job_id, changed, warning = refresh_snapshot(
                JOBS_DIR if jobs_dir is None else jobs_dir, args.job, forge)
        elif args.command == "request":
            data = (sys.stdin.buffer if inp is None else inp).read()
            issue = request(JOBS_DIR if jobs_dir is None else jobs_dir, data, config, forge)
        else:
            job_id, record, failed, warning = move(JOBS_DIR if jobs_dir is None else jobs_dir,
                                                   args.job, args.stage, config, forge)
    except UsageError as e:
        print(one_line(f"{TOOL}: {e}"), file=err)
        return 2
    except (Refusal, factory_config.ConfigError) as e:
        print(refusal_line(e), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    if args.command == "queue":
        for row in rows:
            print("\t".join(row), file=out)
        return 0
    if args.command == "answer":
        print(f"{job_id}: answered issue #{issue}", file=out)
        return 0
    if args.command == "snapshot":
        print(f"{job_id}: snapshot {'refreshed' if changed else 'unchanged'}", file=out)
        if warning:
            print(one_line(f"{TOOL}: {warning}"), file=err)
        return 0
    if args.command == "request":
        print(issue, file=out)
        return 0
    if args.command == "feedback":
        print(f"{job_id}: {name}, round {record['round']}", file=out)
    else:
        print(f"{job_id}: {record['stage']} (round {record.get('round', 0)})", file=out)
    if failed:
        print(one_line(f"{TOOL}: {failed}"), file=err)
    if warning:
        print(one_line(f"{TOOL}: {warning}"), file=err)
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
