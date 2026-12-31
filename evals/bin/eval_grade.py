"""Reviewer evals: grade the saved reviews (spec 023 US3).

    python3 -B eval_grade.py           grade every prepared case
    python3 -B eval_grade.py --save    grade, then rewrite the baseline

For every case eval_prepare recorded under the eval root, in case-name order,
it takes the eval job from the one folder under <folder>/factory/jobs/ of the
checkout recorded for the case. For every reviewer routed to that job, the
grade reads the review's verdict and matches the case's expected findings by
keyword only: no model call, no agent. It prints one row per case and reviewer,
then one summary row per reviewer and model, each followed by a comparison with
the committed baseline when there is one. Cost comes from the host adapter's
run log, or is n/a. --save rewrites the baseline from this grade. It never runs
a Job Ledger command and writes nothing but the baseline under --save.

Exit codes: 0 graded (a baseline warning included), 1 no prepared cases, bad
arguments, an unreadable prepared case, configuration or adapter, or a failed
save. Every failure is one line on stderr. Nothing under evals/ ships.
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import hashlib
import json
import re
import subprocess
from datetime import date
from pathlib import Path

EVALS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EVALS_DIR.parent / "factory" / "bin"))
sys.path.insert(0, str(EVALS_DIR / "bin"))

import eval_cases
import eval_prepare
import factory_hosts
import factory_jobs
import factory_runs

TOOL = "eval_grade"
BASELINE_FILE = "baseline.json"
REVIEWER_PREFIX = "reviewer-"
ITEM = re.compile(r"^\s*\d+[.)]\s")
FINDINGS_HEADING = "## Findings"
CASE_HEADER = ("case", "reviewer", "model", "expect", "verdict", "result", "cost")
SUMMARY_HEADER = ("reviewer", "model", "cases", "caught", "missed", "false alarms",
                  "no review", "cost")
COUNTED = ("caught", "missed", "false_alarms", "no_review")
RESULT_KEYS = {"caught": "caught", "missed": "missed", "false alarm": "false_alarms",
               "no review": "no_review"}
UNKNOWN_MARK = "*"
FOOTNOTE = "* some costs are unknown (n/a) and left out of the total"
NOT_AVAILABLE = "n/a"
NO_VERDICT = "-"


class GradeError(Exception):
    """A failure that ends the grade: exit 1."""


def one_line(text):
    return eval_cases.one_line(text)


# ---- the prepared cases ------------------------------------------------------

def read_json(path, what):
    try:
        return json.loads(Path(path).read_bytes().decode("utf-8"))
    except FileNotFoundError:
        raise GradeError(f"{what} is missing") from None
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise GradeError(one_line(f"{what} can't be read: {e}")) from None


def read_case(cases_root, case):
    """(expect, findings) from the case's case.json."""
    folder = Path(cases_root) / case
    if not case or Path(case).name != case or not folder.is_dir():
        raise GradeError(f"{case}: case folder {folder} is missing")
    record = read_json(folder / eval_cases.CASE_FILE, f"{case}: {eval_cases.CASE_FILE}")
    findings = record.get("findings", []) if isinstance(record, dict) else None
    if (not isinstance(record, dict) or record.get("expect") not in eval_cases.EXPECTS
            or not isinstance(record.get("source_job"), str)
            or not isinstance(findings, list)
            or not all(isinstance(f, dict) and isinstance(f.get("file"), str)
                       and isinstance(f.get("keywords"), list) for f in findings)):
        raise GradeError(f"{case}: {eval_cases.CASE_FILE} is not a valid case; "
                         f"check it with tests.test_eval_cases")
    return record


def read_job(root, folder, case):
    """(job dir, routed {reviewer: model}) of the prepared eval job."""
    if not folder or Path(folder).name != folder:
        raise GradeError(f"{case}: prepared folder {eval_cases.quote(folder)} is not valid")
    jobs = Path(root) / folder / "factory" / "jobs"
    try:
        found = [path for path in jobs.iterdir() if path.is_dir()]
    except OSError as e:
        raise GradeError(one_line(f"{case}: {jobs} can't be read: {e.strerror or e}")) from None
    if len(found) != 1:
        raise GradeError(one_line(f"{case}: {jobs} must hold one job folder, "
                                  f"found {len(found)}"))
    job_dir = found[0]
    job = read_json(job_dir / "job.json", f"{case}: {job_dir / 'job.json'}")
    routed = job.get("routed") if isinstance(job, dict) else None
    if (not isinstance(routed, dict)
            or not all(isinstance(v, dict) and isinstance(v.get("model"), str)
                       for v in routed.values())):
        raise GradeError(f"{case}: {job_dir / 'job.json'} has no valid routed reviewers")
    return job_dir, {name: value["model"] for name, value in routed.items()}


def prepared_cases(root, cases_root):
    """[(case, record, job dir, routed)] for every prepared case, in case-name order."""
    root = Path(root)
    if not root.is_dir():
        raise GradeError(f"no prepared cases: {root} doesn't exist; prepare them with "
                         f"eval_prepare.py")
    prepared = eval_prepare.read_prepared(root)
    if not prepared:
        raise GradeError(f"no prepared cases in {root}; prepare them with eval_prepare.py")
    cases = []
    for folder, case in sorted(prepared.items(), key=lambda item: (str(item[1]), item[0])):
        if not isinstance(case, str):
            raise GradeError(one_line(f"{root / eval_prepare.RECORD_FILE}: folder {folder} "
                                      f"holds {json.dumps(case)}, not a case name"))
        record = read_case(cases_root, case)
        job_dir, routed = read_job(root, folder, case)
        cases.append((case, record, job_dir, routed))
    return cases


# ---- grading -----------------------------------------------------------------

def review_verdict(path):
    """PASS or CHANGES from the review's first line, or None for no usable review."""
    try:
        text = Path(path).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return factory_jobs.VERDICTS.get(factory_jobs.first_line(text))


def finding_items(text):
    """The numbered items under the review's ## Findings heading, lowercased, / for \\."""
    items, inside = [], False
    for line in text.lstrip("﻿").splitlines():
        if line.startswith("## "):
            inside = line.rstrip() == FINDINGS_HEADING
            continue
        if not inside:
            continue
        if ITEM.match(line):
            items.append([line])
        elif items:
            items[-1].append(line)
    return ["\n".join(item).lower().replace("\\", "/") for item in items]


def matched(finding, items):
    path = finding["file"].lower().replace("\\", "/")
    names = {path, path.rsplit("/", 1)[-1]}
    keywords = [k.lower() for k in finding["keywords"] if isinstance(k, str) and k]
    return any(any(name in item for name in names) and any(k in item for k in keywords)
               for item in items)


def result_of(expect, verdict, findings, review):
    if verdict is None:
        return "no review"
    if expect == "PASS":
        return "pass" if verdict == "PASS" else "false alarm"
    if verdict != "CHANGES":
        return "missed"
    try:
        items = finding_items(Path(review).read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError):
        return "no review"
    return "caught" if all(matched(f, items) for f in findings) else "missed"


def row_cost(log, adapter, prices, reviewer, job_dir):
    """The reviewer's cost on this eval job, or None when it is unknown."""
    if not log.available:
        return None
    since = factory_runs.file_mtime(job_dir / "job.json")
    tie = f"Job folder: {job_dir.resolve().as_posix()}/"
    categories = adapter.declarations.get("usage_categories") or []
    total, found = 0.0, False
    for run in log.records:
        start = factory_runs.record_time(run.get("start"))
        if (run.get("agent") != REVIEWER_PREFIX + reviewer or not factory_runs.tied(run, tie)
                or since is None or start is None or start < since):
            continue
        found = True
        for message in run.get("messages") or ():
            if message.get("role") == "agent" and message.get("model") is not None:
                try:
                    total += factory_runs.message_cost(job_dir.name, message, categories,
                                                       prices)
                except factory_jobs.Refusal:
                    return None
    return round(total, 2) if found else None


def grade(cases, adapter, log, prices):
    """One row per case and reviewer: a dict with the table's cells and the raw cost."""
    rows = []
    for case, record, job_dir, routed in cases:
        for reviewer, model in routed.items():
            review = job_dir / "round-1" / f"review-{reviewer}.md"
            verdict = review_verdict(review)
            cost = row_cost(log, adapter, prices, reviewer, job_dir)
            rows.append({
                "case": case, "reviewer": reviewer,
                "model": factory_hosts.short_name(adapter, model),
                "expect": record["expect"], "verdict": verdict or NO_VERDICT,
                "result": result_of(record["expect"], verdict, record.get("findings", []),
                                    review),
                "cost": cost,
            })
    return rows


def summarize(rows):
    """One group per (reviewer, model), in first-appearance order."""
    groups = {}
    for row in rows:
        group = groups.setdefault((row["reviewer"], row["model"]), {
            "reviewer": row["reviewer"], "model": row["model"], "cases": 0,
            "costs": [], **{key: 0 for key in COUNTED}})
        group["cases"] += 1
        group["costs"].append(row["cost"])
        key = RESULT_KEYS.get(row["result"])
        if key:
            group[key] += 1
    return list(groups.values())


def money(cost):
    return NOT_AVAILABLE if cost is None else f"${cost:.2f}"


def group_cost(costs):
    known = [cost for cost in costs if cost is not None]
    if len(known) == len(costs):
        return money(round(sum(known), 2))
    return (money(round(sum(known), 2)) if known else NOT_AVAILABLE) + UNKNOWN_MARK


def padded(table):
    widths = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
    return ["  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip()
            for row in table]


# ---- the baseline ------------------------------------------------------------

def definition_hash(source, reviewer):
    try:
        data = (Path(source) / "agents" / f"{REVIEWER_PREFIX}{reviewer}.md").read_bytes()
    except OSError:
        return None
    return hashlib.sha256(data).hexdigest()


def well_formed(entry):
    """Whether a baseline reviewers entry has the fields a comparison reads."""
    counts = ("cases", "caught", "missed", "false_alarms")
    return (isinstance(entry, dict)
            and all(isinstance(entry.get(key), str) for key in ("reviewer", "model"))
            and all(isinstance(entry.get(key), int) and not isinstance(entry.get(key), bool)
                    for key in counts)
            and isinstance(entry.get("definition_sha256"), (str, type(None))))


def read_baseline(path, err):
    """The baseline's reviewer entries, or None when there is none or it can't be read."""
    path = Path(path)
    if not path.exists():
        return None
    try:
        baseline = json.loads(path.read_bytes().decode("utf-8"))
        entries = baseline.get("reviewers") if isinstance(baseline, dict) else None
        if not isinstance(entries, list):
            raise ValueError("not a JSON object with a reviewers list")
        for entry in entries:
            if not well_formed(entry):
                raise ValueError("a reviewers entry doesn't have the expected shape")
    except (OSError, UnicodeDecodeError, ValueError) as e:
        reason = e.strerror if isinstance(e, OSError) and e.strerror else e
        print(one_line(f"{TOOL}: warning: {path}: can't be read: {reason}"), file=err)
        return None
    return entries


def delta(now, then):
    return f"{now - then:+d}"


def comparison(group, entries, digest):
    same = [e for e in entries if e["reviewer"] == group["reviewer"]]
    if not same:
        return f"vs baseline: {group['reviewer']} is not in the baseline"
    entry = next((e for e in same if e["model"] == group["model"]), same[0])
    model = ("same" if entry["model"] == group["model"]
             else f"{entry['model']} -> {group['model']}")
    cases = "same" if entry["cases"] == group["cases"] else f"{entry['cases']} -> {group['cases']}"
    definition = ("same" if digest is not None and entry["definition_sha256"] == digest
                  else "changed")
    return (f"vs baseline: caught {delta(group['caught'], entry['caught'])}, "
            f"missed {delta(group['missed'], entry['missed'])}, "
            f"false alarms {delta(group['false_alarms'], entry['false_alarms'])}, "
            f"definition {definition}, model {model}, cases {cases}")


def baseline_record(cases, groups, digests, commit):
    return {
        "date": date.today().isoformat(),
        "commit": commit,
        "cases": sorted(case for case, *_ in cases),
        "reviewers": [{
            "reviewer": group["reviewer"], "model": group["model"],
            "definition_sha256": digests[group["reviewer"]], "cases": group["cases"],
            **{key: group[key] for key in COUNTED},
        } for group in groups],
    }


def head_commit(repo):
    try:
        done = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                              capture_output=True, stdin=subprocess.DEVNULL)
    except OSError as e:
        raise GradeError(one_line(f"git failed: {e.strerror or e}")) from None
    if done.returncode != 0:
        raise GradeError(one_line(f"git rev-parse HEAD failed in {repo}: "
                                  f"{done.stderr.decode('utf-8', 'replace')}"))
    return done.stdout.decode("utf-8").strip()


# ---- the report --------------------------------------------------------------

def report(rows, groups, entries, digests):
    lines = padded([CASE_HEADER] + [
        (row["case"], row["reviewer"], row["model"], row["expect"], row["verdict"],
         row["result"], money(row["cost"])) for row in rows])
    summary = padded([SUMMARY_HEADER] + [
        (group["reviewer"], group["model"], str(group["cases"]), str(group["caught"]),
         str(group["missed"]), str(group["false_alarms"]), str(group["no_review"]),
         group_cost(group["costs"])) for group in groups])
    lines += ["", summary[0]]
    for group, line in zip(groups, summary[1:]):
        lines.append(line)
        if entries is not None:
            lines.append(comparison(group, entries, digests[group["reviewer"]]))
    if any(cost is None for group in groups for cost in group["costs"]):
        lines.append(FOOTNOTE)
    return lines


def run(save, root, cases_root, repo, source, baseline, adapter, err):
    """The lines to print, and the baseline text to save (or None)."""
    cases = prepared_cases(root, cases_root)
    config = eval_prepare.load_config(source)
    if adapter is None:
        try:
            adapter = factory_hosts.load_adapter(config["host"], Path(source) / "hosts")
        except factory_hosts.HostError as e:
            raise GradeError(one_line(str(e))) from None
    repo = eval_prepare.repository_of(EVALS_DIR) if repo is None else Path(repo)
    log = factory_hosts.run_log(adapter, repo)
    rows = grade(cases, adapter, log, config.get("prices_usd_per_mtok") or {})
    groups = summarize(rows)
    digests = {group["reviewer"]: definition_hash(source, group["reviewer"])
               for group in groups}
    entries = read_baseline(baseline, err)
    lines = report(rows, groups, entries, digests)
    text = None
    if save:
        record = baseline_record(cases, groups, digests, head_commit(repo))
        text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    return lines, text


# ---- command line ------------------------------------------------------------

def parse(argv, out, err):
    parser = eval_prepare.Parser(prog=TOOL, description="Grade the reviewer eval cases.",
                                 out=out, err=err)
    parser.add_argument("--save", action="store_true",
                        help="rewrite the baseline from this grade")
    return parser.parse_args(argv)


def main(argv=None, root=None, cases_root=None, repo=None, source=None, baseline=None,
         adapter=None, out=None, err=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    root = eval_prepare.DEFAULT_ROOT if root is None else Path(root)
    cases_root = eval_prepare.CASES_ROOT if cases_root is None else Path(cases_root)
    source = eval_prepare.SOURCE_FACTORY if source is None else Path(source)
    baseline = Path(cases_root) / BASELINE_FILE if baseline is None else Path(baseline)
    try:
        try:
            args = parse(argv, out, err)
        except SystemExit as e:  # --help
            return e.code
        lines, text = run(args.save, root, cases_root, repo, source, baseline, adapter, err)
    except (GradeError, eval_prepare.UsageError, eval_prepare.PrepareError) as e:
        print(one_line(f"{TOOL}: {e}"), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    for line in lines:
        print(line, file=out)
    if text is None:
        return 0
    try:
        eval_prepare.write_text(baseline, text)
    except OSError as e:
        print(one_line(f"{TOOL}: {baseline}: can't be written: {e.strerror or e}"), file=err)
        return 1
    print(f"saved baseline {baseline}", file=out)
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
