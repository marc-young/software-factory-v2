"""The Router: which reviewers a job gets, and on which model tier (spec 006).

The Router syncs the job's derived fields (not its cost, which needs the host's
run records) through the Job Ledger, reads the risk and surfaces
from its intake, and looks them up in the configuration: the reviewer set
starts from routing[risk], then each surface's surface_reviewers entry merges
into it in the intake's order, a later tier overriding an earlier one. Each
tier is resolved to its host model, and the Ledger's record-routing operation
saves reviewer -> {tier, model} as the job's routed reviewers.

    python3 -B factory_route.py <job>

<job> is a job id or an issue number. Exit codes: 0 routed, 1 refused,
2 usage error (an unknown job included).
"""

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
from pathlib import Path

import factory_config
import factory_ledger

TOOL = "factory_route"
TABLES = ("routing", "surface_reviewers")


class RouteError(Exception):
    """A routing failure. Its message is the one line to print."""


def one_line(text):
    return factory_config.one_line(text)


def table(config, name):
    value = config.get(name)
    if not isinstance(value, dict):
        raise RouteError(one_line(f"{name} must be an object, found "
                                  f"{factory_config.json_type(value)}"))
    return value


def known(names):
    return ", ".join(names) or "none"


def route(config, risk, surfaces):
    """The ordered reviewer -> {tier, model} mapping for a risk and its surfaces."""
    routing, surface_reviewers = (table(config, name) for name in TABLES)
    if risk not in routing:
        shown = "(absent)" if risk is None else factory_config.quote(risk)
        raise RouteError(one_line(f"unknown risk {shown}; known: {known(routing)}"))
    for surface in surfaces:
        if surface not in surface_reviewers:
            raise RouteError(one_line(f"unknown surface {factory_config.quote(surface)}; "
                                      f"known: {known(surface_reviewers)}"))
    entries = [("routing", risk, routing[risk])]
    entries += [("surface_reviewers", surface, surface_reviewers[surface])
                for surface in surfaces]
    routed = {}
    for name, key, entry in entries:
        if not isinstance(entry, dict):
            raise RouteError(one_line(
                f"{name} {key} must be an object mapping reviewers to tiers, found "
                f"{factory_config.json_type(entry)}"
            ))
        for reviewer, tier in entry.items():
            try:
                model = factory_config.resolve_tier(config, tier)
            except factory_config.TierError as e:
                raise RouteError(one_line(f"{name} {key} reviewer {reviewer}: {e}")) from None
            routed[reviewer] = {"tier": tier, "model": model}
    return routed


def run(jobs_dir, job, config):
    """Sync the job, route it and record the routing. Return the id and routing."""
    job_id, record = factory_ledger.sync_fields(jobs_dir, job)
    job_dir = Path(jobs_dir) / job_id
    if factory_ledger.read_text(job_dir / "intake.md") is None:
        raise RouteError(f"{job_id}: no intake file intake.md; routing needs DECISION: "
                         f"{factory_ledger.ROUTING_DECISION}")
    intake = record["intake"]
    if intake["surfaces"] is None:
        raise RouteError(f"{job_id}: intake.md has no SURFACES header; routing needs it")
    try:
        routed = route(config, intake["risk"], intake["surfaces"])
    except RouteError as e:
        raise RouteError(f"{job_id}: {e}") from None
    if not routed:
        raise RouteError(f"{job_id}: the routing tables give no reviewers")
    job_id, record = factory_ledger.record_routing(jobs_dir, job_id, routed)
    return job_id, record["routed"]


def routed_line(job_id, routed):
    """<id>: reviewers <name> <tier> (<model>), ... in the recorded order."""
    reviewers = ", ".join(f"{name} {value['tier']} ({value['model']})"
                          for name, value in routed.items())
    return f"{job_id}: reviewers {reviewers}"


# ---- command line ------------------------------------------------------------

class Parser(argparse.ArgumentParser):
    def __init__(self, *args, out=None, err=None, **kwargs):
        self.out = out
        self.err = err
        super().__init__(*args, **kwargs)

    def print_help(self, file=None):
        super().print_help(file or self.out)

    def error(self, message):
        print(one_line(f"{TOOL}: {message}; {self.format_usage()}"), file=self.err)
        sys.exit(2)


def main(argv=None, jobs_dir=None, shipped_path=None, local_path=None, hosts_dir=None,
         out=None, err=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    parser = Parser(prog=TOOL, description="The Router: record a job's reviewers.",
                    out=out, err=err)
    parser.add_argument("job", help="a job id or an issue number")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code
    try:
        config = factory_config.load(
            TOOL, shipped_path, local_path,
            factory_config.HostRegistry(factory_config.HOSTS_DIR if hosts_dir is None
                                        else hosts_dir),
        )
        job_id, routed = run(factory_ledger.JOBS_DIR if jobs_dir is None else jobs_dir,
                             args.job, config)
    except factory_ledger.UsageError as e:
        print(one_line(f"{TOOL}: {e}"), file=err)
        return 2
    except (RouteError, factory_ledger.Refusal, factory_config.ConfigError) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    print(routed_line(job_id, routed), file=out)
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
