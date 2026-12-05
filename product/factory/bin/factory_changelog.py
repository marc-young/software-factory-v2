"""The changelog parser (spec 021 FR-008, FR-009).

The one parser of the factory's changelog, for the updater and for the
Gate's applied-step allowance (005 US6). It takes text and does no I/O.

An entry starts at a line `## #<digits>`, followed by `:` or the end of the
line. Any other level-one or level-two heading, `## #PRNUM:` included, starts
no entry and ends the current one, so its steps are never read. Inside an
entry, `### Manual steps` and `### Applied steps` sections run until the next
line that starts with `#`.

    manual    a bullet starts with `- `; a line indented exactly two spaces
              continues the previous bullet, joined with one space
    applied   each non-blank line is exactly ``- allow `<value>` `` or
              ``- gitignore `<value>` ``; the value is non-empty and has no
              backtick, no leading or trailing whitespace and no control
              character. Every other non-blank line is malformed.
"""

import sys

sys.dont_write_bytecode = True

import re
import unicodedata
from dataclasses import dataclass, field

ENTRY = re.compile(r"## #([0-9]+)(?::|$)")
TOP_HEADING = re.compile(r"#{1,2}(?:\s|$)")
MANUAL = "### Manual steps"
APPLIED = "### Applied steps"
APPLIED_STEP = re.compile(r"- (allow|gitignore) `([^`]*)`")


@dataclass
class Entry:
    """One changelog entry: applied steps are (kind, value), malformed the raw lines."""
    pr: int
    manual: list = field(default_factory=list)
    applied: list = field(default_factory=list)
    malformed: list = field(default_factory=list)


def valid_value(value):
    return (value != "" and value == value.strip() and "`" not in value
            and not any(unicodedata.category(c) == "Cc" for c in value))


def parse(text):
    """The entries of a changelog's text, in file order."""
    entries = []
    entry = None
    section = None
    for line in text.split("\n"):
        if line.endswith("\r"):
            line = line[:-1]
        if line.startswith("#"):
            section = None
            match = ENTRY.match(line)
            if match:
                entry = Entry(int(match.group(1)))
                entries.append(entry)
            elif TOP_HEADING.match(line):
                entry = None
            elif entry is not None and line.rstrip() == MANUAL:
                section = "manual"
            elif entry is not None and line.rstrip() == APPLIED:
                section = "applied"
            continue
        if section == "manual":
            if line.startswith("- "):
                entry.manual.append(line[2:].strip())
            elif (line.startswith("  ") and not line.startswith("   ")
                  and line.strip() and entry.manual):
                entry.manual[-1] = f"{entry.manual[-1]} {line.strip()}"
        elif section == "applied" and line.strip():
            match = APPLIED_STEP.fullmatch(line)
            if match and valid_value(match.group(2)):
                entry.applied.append((match.group(1), match.group(2)))
            else:
                entry.malformed.append(line)
    return entries


def new_entries(entries, base_entries):
    """The entries whose PR number the base's entries lack; a base of None has none."""
    if base_entries is None:
        return list(entries)
    known = {entry.pr for entry in base_entries}
    return [entry for entry in entries if entry.pr not in known]
