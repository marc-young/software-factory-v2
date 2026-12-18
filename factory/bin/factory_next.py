"""The next-action operation (spec 025 User Stories 1, 2 and 3).

The Ledger's next command loads this module. It answers "what does the
orchestrator do now for this job?": it makes every move the job's files and
exit codes decide, through the Ledger's locked moves, then prints what to do.

    next <job>                  start or resume the job's current step
    next <job> <name>           the agent <name> has returned
    next <job> <name> --limit   the agent <name> ended with a usage-limit error

Output is zero or more "MOVED <id> #<issue>: <what>" lines, then the actions:
"SPAWN <agent> <model> <name>" and the prompt line, "RESUME <name>" and the
message line, "WAIT", "DONE <stage>" or "STOP <reason>". Every prompt and
message is one line that starts with the job header (010 FR-002).

A start call first empties next.running and next.live; a return removes the
name from next.running. Every SPAWN adds its name to running and live, every
RESUME to running. RESUME is printed only when the host adapter declares H6
and the name is in live; otherwise the builder is spawned with the same
prompt line. Before printing, the record is saved under the job's lock,
synced (derived fields, cost, agent runs) with that bookkeeping. The lock is
never held while a move, the Router, the Gate or the merge runs: each takes
it itself, and the record is read again after each.

With --limit nothing moves. When the host adapter declares H6 and the name
is in live, it is RESUME <name> with the builder's round prompt, or for any
other agent the job header, followed by "The usage limit has reset: carry on
with your step where you stopped."; this limit resume does not use up story
3's one missing-file resume. Otherwise the step's agent is spawned again,
the builder told it is resuming.

Story 3: an agent that returns without its required file, and a builder
whose build -> gate move the Ledger refuses, is resumed once with a message
saying what is missing or refused. The name then goes into next.resumed,
which every Ledger move clears; a second miss in the same stage visit is
STOP. The one resume is RESUME <name> when the host adapter declares H6 and
the name is in live; otherwise it is a SPAWN of the same agent, its prompt
followed by "You are resuming: <message>". Any other refused move is STOP.

The forge, the host adapter, the Gate and the Router are replaceable: the
Gate is a callable (jobs_dir, job, config) -> (exit code, line), the Router
a callable (jobs_dir, job, config) that records the routing. The Ledger passes
its merge (spec 007) as a callable too, so this module never imports the
Ledger (ADR 0214). ADR 0035 holds
the wording and the choices the spec leaves open; ADR 0039 those of story 3.
"""

import sys

sys.dont_write_bytecode = True

import json
import os
import re
from pathlib import Path

import factory_config
import factory_forge
import factory_gate
import factory_hosts
import factory_jobs as jobs
import factory_moves as moves
import factory_route
import factory_runs as runs

TOOL = jobs.TOOL
RESUME = "H6"
ARROW = "→"
JOB_NUMBER = re.compile(r"^(\d+)")
# FR-004: each agent's offset from the job's builder port.
PORT_OFFSETS = {"builder": 0, "reviewer-ux": 1, "reviewer-ui": 2}
# The agent type of each one-agent step.
STEP_AGENTS = {"intake": "intake", "spec": "spec-writer", "build": "builder",
               "approve": "approver"}
# The stages that end the job's run: DONE <stage>.
FINISHED = jobs.TERMINAL + jobs.WAITING
JOB_FILES = ("issue.md", "intake.md", "spec.md", "build.md")
RESUMING = ("A previous builder may have stopped partway through round {n}: read build.md "
            "and the commit log, then finish the round.")
LIMIT_RESET = " The usage limit has reset: carry on with your step where you stopped."


def one_line(text):
    return factory_config.one_line(text)


def next_of(record):
    """The record's next object (002 FR-015), with running, live and resumed as lists."""
    if not isinstance(record.get("next"), dict):
        record["next"] = {"running": [], "live": [], "resumed": [], "cause": ""}
    state = record["next"]
    for key in ("running", "live", "resumed"):
        if not isinstance(state.get(key), list):
            state[key] = []
    return state


def default_gate(hosts_dir, project_root, env):
    """The Gate as a callable, with factory_gate.main's exit codes: 0 pass, 1 fail, 2 error."""

    def run(jobs_dir, job, config):
        try:
            verdict, _, record, reasons, flaky = factory_gate.gate(
                jobs_dir, job, config, hosts_dir, project_root, env)
        except (factory_gate.GateError, jobs.UsageError, jobs.Refusal,
                factory_config.ConfigError, factory_hosts.HostError) as e:
            return 2, one_line(f"{factory_gate.TOOL}: {e}")
        except Exception as e:  # one line, never a stack trace
            return 2, one_line(f"{factory_gate.TOOL}: internal error: {type(e).__name__}: {e}")
        return (0 if verdict == "PASS" else 1), factory_gate.verdict_line(
            verdict, record, reasons, flaky)

    return run


def default_router(jobs_dir, job, config):
    factory_route.run(jobs_dir, job, config)


class NextAction:
    """One call of the operation. run() returns the lines to print."""

    def __init__(self, jobs_dir, job_dir, config, forge, adapter, gate, router, merge, hosts_dir,
                 project_root, env, err):
        self.jobs_dir = Path(jobs_dir)
        self.job_dir = Path(job_dir)
        self.id = self.job_dir.name
        self.config = config
        self.forge = forge
        self.adapter = adapter
        self.gate = gate
        self.router = router
        self.merge = merge
        self.hosts_dir = hosts_dir
        self.project_root = Path(project_root)
        self.env = env
        self.err = err
        self.record = {}
        self.moved = []
        self.actions = []
        self.spawned = []
        self.resumed = []
        self.retried = []

    def refuse(self, message):
        raise jobs.Refusal(one_line(f"{self.id}: {message}"))

    def load(self):
        self.record = jobs.read_record(self.job_dir)
        return self.record

    @property
    def stage(self):
        return self.record.get("stage")

    def round(self):
        current = jobs.round_number(self.record)
        if current is None:
            self.refuse(f"the record has no round number "
                        f"(found {json.dumps(self.record.get('round'))})")
        return current

    def routed(self):
        return jobs.routed_names(self.record)

    def run(self, name, limit):
        try:
            with jobs.job_lock(self.job_dir):
                record = jobs.read_record(self.job_dir)
                state = next_of(record)
                if name is None:
                    state["running"], state["live"] = [], []
                else:
                    state["running"] = [n for n in state["running"] if n != name]
                jobs.save_record(self.job_dir, record)
            self.load()
            if name is None:
                self.start()
            else:
                self.returned(name, limit)
        except (jobs.Refusal, jobs.UsageError, factory_forge.ForgeError) as e:
            self.stop(str(e))
        except Exception as e:  # one line, never a stack trace
            self.stop(f"{self.id}: internal error: {type(e).__name__}: {e}")
        self.save()
        return self.moved + self.actions

    def stop(self, reason):
        self.actions = [one_line(f"STOP {reason}")]
        self.spawned, self.resumed, self.retried = [], [], []

    def save(self):
        """FR-007: save the record synced, with the next bookkeeping, before printing."""
        try:
            with jobs.job_lock(self.job_dir):
                record = jobs.refresh(self.job_dir, jobs.read_record(self.job_dir))
                log = factory_hosts.run_log(self.adapter, self.project_root)
                rows = runs.agent_runs(self.job_dir, record, self.adapter, log, self.config)
                record["cost_usd"] = runs.runs_cost(log, rows)
                record["machine_seconds"], record["machine_phases"] = runs.machine_time(
                    self.job_dir, rows)
                state = next_of(record)
                for name in self.spawned + self.resumed:
                    if name not in state["running"]:
                        state["running"].append(name)
                for name in self.spawned:
                    if name not in state["live"]:
                        state["live"].append(name)
                for name in self.retried:
                    if name not in state["resumed"]:
                        state["resumed"].append(name)
                jobs.save_record(self.job_dir, record)
        except (jobs.Refusal, factory_hosts.HostError) as e:
            self.stop(f"the sync failed: {e}")
        except Exception as e:  # one line, never a stack trace
            self.stop(f"the sync failed: internal error: {type(e).__name__}: {e}")

    # ---- moves -----------------------------------------------------------------

    def move(self, to, what=None):
        """One locked Ledger move, then one MOVED line; its warnings go to stderr."""
        before = self.stage
        _, failed, warning = moves.make_move(self.job_dir, to, self.config, self.forge,
                                             self.project_root)
        self.load()
        if what is None:
            what = f"{before} {ARROW} {to}"
            if to == "build":
                what += f" (round {self.record.get('round')})"
        self.moved.append(self.moved_line(what))
        for line in (failed, warning):
            if line:
                print(one_line(f"{TOOL}: {line}"), file=self.err)

    def moved_line(self, what):
        return one_line(f"MOVED {self.id} #{self.record.get('issue')}: {what}")

    def done(self):
        self.actions.append(f"DONE {self.stage}")

    # ---- prompts ---------------------------------------------------------------

    def header(self):
        """The job header (010 FR-002)."""
        workspace = self.record.get("workspace")
        if not isinstance(workspace, str) or not workspace:
            self.refuse("the record names no workspace")
        path = Path(workspace)
        if not path.is_absolute():
            path = self.project_root.resolve() / path
        return (f"Job: {self.id}. Job folder: {self.job_dir.resolve().as_posix()}/. "
                f"Main checkout: {self.project_root.resolve().as_posix()}. "
                f"Worktree: {path.as_posix()}. Branch: factory/{self.id}. "
                f"Base: origin/{self.config['base_branch']}. Issue: #{self.record.get('issue')}.")

    def port(self, agent):
        """FR-004: base + step * n, plus the agent's offset."""
        ports = self.config.get("ports")
        values = []
        for key in ("base", "step"):
            value = ports.get(key) if isinstance(ports, dict) else None
            if not jobs.is_int(value):
                self.refuse(f"configuration ports.{key} must be an integer, "
                            f"found {json.dumps(value)}")
            values.append(value)
        match = JOB_NUMBER.match(self.id)
        if not match:
            self.refuse("the job id has no leading number to give its port")
        return values[0] + values[1] * int(match.group(1)) + PORT_OFFSETS[agent]

    def newest_feedback(self):
        """The newest feedback-<k>.md's name, or None."""
        numbers = [int(m.group(1)) for m in map(jobs.FEEDBACK_FILE.match, self.file_names())
                   if m]
        return f"feedback-{max(numbers)}.md" if numbers else None

    def file_names(self):
        try:
            return [p.name for p in self.job_dir.iterdir()]
        except OSError as e:
            self.refuse(f"{self.job_dir}: cannot list: {e.strerror or e}")

    def builder_prompt(self, resuming):
        """FR-003: the round, its port and what the round is for, from next.cause."""
        current = self.round()
        cause = next_of(self.record).get("cause") or ""
        last = current - 1
        parts = [self.header(), f"Build round {current}. Port: {self.port('builder')}."]
        if cause == "gate":
            parts.append(f"The gate failed in round {last}: read round-{last}/checks.md and "
                         f"round-{last}/checks.log, fix the failure, and update build.md for "
                         f"round {current}.")
        elif cause == "review":
            parts.append(f"Reviewers asked for changes in round {last}: address every "
                         f"VERDICT: CHANGES review in round-{last}/, and update build.md for "
                         f"round {current}.")
        elif cause.startswith("feedback-"):
            parts.append(f"A human gave feedback: read {cause}.md, address it, and update "
                         f"build.md for round {current}.")
        elif not cause and current > 1:
            newest = self.newest_feedback()
            also = f" and {newest}" if newest else ""
            parts.append(f"Read round {last}'s results in round-{last}/{also}, then update "
                         f"build.md for round {current}.")
        if resuming:
            parts.append(RESUMING.format(n=current))
        return one_line(" ".join(parts))

    def reviewer_prompt(self, reviewer):
        prompt = f"{self.header()} Review round {self.round()}."
        agent = f"reviewer-{reviewer}"
        if agent in PORT_OFFSETS:
            prompt += f" Port: {self.port(agent)}."
        return one_line(prompt)

    def job_files(self):
        """The Approver's files: (paths relative to the job folder, whether feedback exists)."""
        names = [name for name in JOB_FILES if (self.job_dir / name).is_file()]
        feedback = sorted((int(m.group(1)), m.group(0))
                          for m in map(jobs.FEEDBACK_FILE.match, self.file_names()) if m)
        names += [name for _, name in feedback]
        decisions = sorted((int(m.group(1)), m.group(0))
                           for m in map(jobs.DECISION_FILE.match, self.file_names()) if m)
        names += [name for _, name in decisions]
        rounds = sorted((int(name.split("-", 1)[1]), name) for name in self.file_names()
                        if runs.ROUND_FOLDER.match(name) and (self.job_dir / name).is_dir())
        for _, folder in rounds:
            if (self.job_dir / folder / "checks.md").is_file():
                names.append(f"{folder}/checks.md")
            names += [f"{folder}/{path.name}"
                      for path in sorted((self.job_dir / folder).iterdir(), key=lambda p: p.name)
                      if runs.REVIEW_FILE.match(path.name) and path.is_file()]
        return names, bool(feedback)

    def approver_prompt(self):
        pr = self.record.get("pr")
        if not jobs.is_int(pr):
            self.refuse(f"the record has no PR number (found {json.dumps(pr)}) for the Approver")
        names, feedback = self.job_files()
        prompt = (f"{self.header()} PR: #{pr}. Final round: {self.round()}. "
                  f"Job files: {', '.join(names)}.")
        if not feedback:
            prompt += " No feedback files."
        return one_line(prompt)

    # ---- actions ---------------------------------------------------------------

    def name_of(self, agent, reviewer=None):
        """FR-002: <agent>-<id>, or reviewer-<r>-<id>-r<N>."""
        if reviewer is not None:
            return f"reviewer-{reviewer}-{self.id}-r{self.round()}"
        return f"{agent}-{self.id}"

    def spawn(self, agent, reviewer=None, resuming=False):
        """SPAWN the step's agent with its prompt; the builder is told it is resuming."""
        model = "-"
        if reviewer is not None:
            agent = f"reviewer-{reviewer}"
            routed = self.record.get("routed")
            entry = routed.get(reviewer) if isinstance(routed, dict) else None
            model = entry.get("model") if isinstance(entry, dict) else None
            if not isinstance(model, str) or not model or model.split() != [model]:
                self.refuse(f"the routing records no model for reviewer {reviewer}")
            prompt = self.reviewer_prompt(reviewer)
        elif agent == "builder":
            prompt = self.builder_prompt(resuming)
        elif agent == "approver":
            prompt = self.approver_prompt()
        else:
            prompt = one_line(self.header())
        name = self.name_of(agent, reviewer)
        self.actions += [f"SPAWN {agent} {model} {name}", prompt]
        self.spawned.append(name)

    def resume_builder(self):
        """RESUME the builder with the round's prompt, or SPAWN it when it can't be resumed."""
        name = self.name_of("builder")
        if RESUME in self.adapter.capabilities and name in next_of(self.record)["live"]:
            self.actions += [f"RESUME {name}", self.builder_prompt(resuming=False)]
            self.resumed.append(name)
        else:
            self.spawn("builder")

    def retry(self, agent, reviewer, message, again):
        """US3: resume the returned agent once with <header> <message>; STOP <again> after that."""
        name = self.name_of(agent, reviewer)
        state = next_of(self.record)
        if name in state["resumed"]:
            self.refuse(again)
        if RESUME in self.adapter.capabilities and name in state["live"]:
            self.actions += [f"RESUME {name}", one_line(f"{self.header()} {message}")]
            self.resumed.append(name)
        else:
            self.spawn(agent, reviewer)
            self.actions[-1] = one_line(f"{self.actions[-1]} You are resuming: {message}")
        self.retried.append(name)

    def limit_reset(self, name, agent, reviewer):
        """US2.8: RESUME a live agent after a usage limit, or SPAWN it told it is resuming.

        The resume is not story 3's one resume: the name never goes into next.resumed.
        """
        if RESUME in self.adapter.capabilities and name in next_of(self.record)["live"]:
            if agent == "builder":
                message = self.builder_prompt(resuming=False) + LIMIT_RESET
            else:
                message = self.header() + LIMIT_RESET
            self.actions += [f"RESUME {name}", one_line(message)]
            self.resumed.append(name)
        else:
            self.spawn(agent, reviewer, resuming=True)

    def missing_file(self, agent, path):
        """US3.1: intake.md, spec.md or decision.md is missing."""
        self.retry(agent, None,
                   f"Your file {path} is missing. It is required: write it, then reply.",
                   f"{self.name_of(agent)} returned again without {path} after its one resume")

    def ledger_command(self, *args):
        """The installed Ledger command the agent definitions give, with the main checkout."""
        root = self.project_root.resolve().as_posix()
        return " ".join([f"python3 -B {root}/factory/bin/factory_ledger.py", *args])

    def spawn_reviewers(self, reviewers):
        for reviewer in reviewers:
            self.spawn(None, reviewer)

    # ---- the steps -------------------------------------------------------------

    def start(self):
        """User Story 1: start or resume the job's current step."""
        stage = self.stage
        if stage in STEP_AGENTS:
            self.spawn(STEP_AGENTS[stage], resuming=True)
        elif stage == "gate":
            self.run_gate()
        elif stage == "review":
            folder = self.job_dir / f"round-{self.round()}"
            missing = [r for r in self.routed() if not (folder / f"review-{r}.md").exists()]
            if missing:
                self.spawn_reviewers(missing)
            else:
                self.decide_reviews()
        elif stage == "merging":
            self.run_merge()
        elif stage == "needs-info" and self.replied():
            self.move("intake")
            self.spawn("intake")
        elif stage in FINISHED:
            self.done()
        else:
            self.refuse(f"the job is in an unknown stage {json.dumps(stage)}")

    def replied(self):
        """003 FR-005: the issue's author or the operator commented after the cutoff."""
        root, number = self.project_root, self.record.get("issue")
        author = self.forge.issue(root, number)["author"]
        comments = self.forge.issue_comments(root, number)
        return moves.author_replied(self.record, comments, author, self.forge.operator(root))

    def step_agents(self):
        """The names of the current step's agents: name -> (agent type, reviewer or None)."""
        stage = self.stage
        if stage in STEP_AGENTS:
            return {self.name_of(STEP_AGENTS[stage]): (STEP_AGENTS[stage], None)}
        if stage == "review" and jobs.round_number(self.record) is not None:
            return {self.name_of(None, r): (None, r) for r in self.routed()}
        return {}

    def returned(self, name, limit):
        """User Story 2: the agent <name> returned, or ended at a usage limit."""
        if self.stage in FINISHED:
            self.done()
            return
        agents = self.step_agents()
        if name not in agents:
            expected = ", ".join(agents) or "none"
            self.refuse(f"{name} is not an agent of the job's current step ({self.stage}); "
                        f"its agents: {expected}")
        agent, reviewer = agents[name]
        if limit:
            self.limit_reset(name, agent, reviewer)
        elif reviewer is not None:
            self.reviewer_returned(name, reviewer)
        else:
            {"intake": self.intake_returned, "spec-writer": self.spec_returned,
             "builder": self.builder_returned, "approver": self.approver_returned}[agent]()

    def intake_returned(self):
        text = jobs.read_text(self.job_dir / "intake.md")
        if text is None:
            self.missing_file("intake", "intake.md")
            return
        decision = jobs.header(text).get("DECISION")
        if decision == "ACCEPT":
            try:
                self.router(self.jobs_dir, self.id, self.config)
            except (factory_route.RouteError, jobs.Refusal, jobs.UsageError,
                    factory_config.ConfigError) as e:
                raise jobs.Refusal(one_line(str(e))) from None
            self.load()
            reviewers = ", ".join(self.routed())
            self.move("spec", f"intake ACCEPT {ARROW} spec (reviewers: {reviewers})")
            self.spawn("spec-writer")
        elif decision in ("NEEDS-INFO", "REJECT"):
            to = "needs-info" if decision == "NEEDS-INFO" else "rejected"
            self.move(to, f"intake {decision} {ARROW} {to}")
            self.done()
        elif decision is None:
            self.refuse("intake.md has no DECISION header; it needs ACCEPT, NEEDS-INFO or REJECT")
        else:
            self.refuse(f"intake.md says DECISION: {decision}; it needs ACCEPT, NEEDS-INFO or "
                        f"REJECT")

    def spec_returned(self):
        if not (self.job_dir / "spec.md").is_file():
            self.missing_file("spec-writer", "spec.md")
            return
        self.move("build")
        self.spawn("builder")

    def builder_returned(self):
        current = self.round()
        text = jobs.read_text(self.job_dir / "build.md")
        line = jobs.first_line(text) if text is not None else None
        name = self.name_of("builder")
        if line == f"STATUS: READY (round {current})":
            try:
                self.move("gate")
            except jobs.Refusal as e:
                reason = one_line(str(e))
                command = self.ledger_command("move", self.id, "gate")
                self.retry("builder", None, f"{command} refused: {reason}. Fix it, then reply.",
                           f"{name} was resumed once already, and the move to gate was "
                           f"refused again: {reason}")
                return
            self.run_gate()
        elif line == f"STATUS: BLOCKED (round {current})":
            self.move("needs-human")
            self.done()
        else:
            found = "no build.md" if line is None else f"build.md's first line '{line}'"
            self.retry("builder", None,
                       f"Build round {current}. Port: {self.port('builder')}. build.md has no "
                       f"STATUS line for round {current}. Finish round {current} and write "
                       f"build.md, then reply.",
                       f"{name} returned again with {found} after its one resume; build.md "
                       f"needs STATUS: READY (round {current}) or STATUS: BLOCKED "
                       f"(round {current})")

    def reviewer_returned(self, name, reviewer):
        path = f"round-{self.round()}/review-{reviewer}.md"
        if not (self.job_dir / path).is_file():
            command = self.ledger_command("review", self.id, reviewer)
            self.retry(None, reviewer,
                       f"Your review {path} is missing. It is required: save it with {command}, "
                       f"then reply.",
                       f"{name} returned again without {path} after its one resume")
            return
        running = next_of(self.record)["running"]
        if any(other != name and other in running for other in self.step_agents()):
            self.actions.append("WAIT")
            return
        self.decide_reviews()

    def approver_returned(self):
        text = jobs.read_text(self.job_dir / jobs.DECISION)
        if text is None:
            self.missing_file("approver", jobs.DECISION)
            return
        line = jobs.first_line(text)
        if line == jobs.APPROVE:
            self.run_merge()
        elif line == jobs.ESCALATE:
            self.move("needs-human")
            self.done()
        else:
            found = f"'{line}'" if line else "empty"
            self.refuse(f"{jobs.DECISION}'s first line is {found}; it needs "
                        f"{jobs.APPROVE} or {jobs.ESCALATE}")

    def last_round(self):
        """002 FR-005: round >= round_limit. An invalid limit is left to the move to refuse."""
        limit = self.record.get("round_limit")
        return not jobs.is_int(limit) or self.round() >= limit

    def back_to_build(self):
        """A failed round: the next round and the builder, or needs-human in the last round."""
        if self.last_round():
            self.move("needs-human")
            self.done()
        else:
            self.move("build")
            self.resume_builder()

    def run_gate(self):
        """US2.4: run the Gate and act on its exit code."""
        code, line = self.gate(self.jobs_dir, self.id, self.config)
        self.load()
        if code == 0:
            self.move("review")
            self.spawn_reviewers(self.routed())
        elif code == 1:
            self.back_to_build()
        else:
            self.refuse(f"the Gate couldn't decide the round: {line}")

    def decide_reviews(self):
        """US2.5: any CHANGES goes back to build; otherwise approve, which checks every review."""
        folder = self.job_dir / f"round-{self.round()}"
        if any(jobs.review_state(folder / f"review-{r}.md") == "CHANGES"
               for r in self.routed()):
            self.back_to_build()
        else:
            self.move("approve")
            self.spawn("approver")

    def run_merge(self):
        """007: the merge, its lines relayed as MOVED lines, then the stage it reached."""
        _, line, warnings = self.merge(self.jobs_dir, self.id, self.config, self.forge,
                                       self.hosts_dir, self.project_root, self.env)
        self.load()
        for text in [line] + list(warnings):
            self.moved.append(self.moved_line(text.removeprefix(f"{self.id}: ")))
        self.done()


def next_action(jobs_dir, job, name, limit, config, forge, adapter, gate, router, merge,
                hosts_dir, err, project_root=None, env=None):
    """The lines to print for one call. Raise UsageError for an unknown job."""
    jobs_dir = Path(jobs_dir)
    project_root = jobs_dir.parent.parent if project_root is None else Path(project_root)
    env = os.environ if env is None else env
    job_dir = jobs.find_job(jobs_dir, job)
    step = NextAction(jobs_dir, job_dir, config, forge, adapter, gate, router, merge, hosts_dir,
                      project_root, env, err)
    return step.run(name, limit)


def run_next(jobs_dir, job, name, limit, shipped_path, local_path, hosts_dir, forge, adapter,
             gate, router, merge, out, err):
    """The next command: exit 0 with actions printed, 1 no configuration or adapter, 2 usage."""
    jobs_dir = Path(jobs_dir)
    project_root = jobs_dir.parent.parent
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    try:
        jobs.find_job(jobs_dir, job)
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        if adapter is None:
            adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
        forge = factory_forge.Forge() if forge is None else forge
        gate = default_gate(hosts_dir, project_root, os.environ) if gate is None else gate
        router = default_router if router is None else router
        lines = next_action(jobs_dir, job, name, limit, config, forge, adapter, gate, router,
                            merge, hosts_dir, err, project_root)
    except jobs.UsageError as e:
        print(one_line(f"{TOOL}: {e}"), file=err)
        return 2
    except (jobs.Refusal, factory_config.ConfigError, factory_hosts.HostError) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    # MOVED lines hold an arrow: write UTF-8 whatever the console's encoding.
    if hasattr(out, "reconfigure"):
        out.reconfigure(encoding="utf-8")
    out.write("".join(f"{line}\n" for line in lines))
    out.flush()
    return 0
