"""Upstream's CHANGELOG.md: its `## #<PR>` entries, their manual steps and their applied steps.

It parses text it is given and does no I/O, so factory/bin/update (which applies
the steps) and factory/bin/gate (which allows exactly what update applies) parse
the file the same way.

An entry's `### Manual steps` bullets are free text for a human; a bullet's
continuation lines are indented two spaces. Its `### Applied steps` bullets are
one line each, in one of two forms:

  - allow `<entry>`        add <entry> to permissions.allow in .claude/settings.json
  - gitignore `<line>`     add <line> as a line of .gitignore

The value is non-empty, has no backtick, no leading or trailing whitespace and
no control character. Any other non-blank line in an entry's `### Applied steps`
section is an error, recorded on the entry.
"""

import re
import unicodedata

APPLIED = re.compile(r"- (allow|gitignore) `([^`]+)`")


class Entry:
    def __init__(self, number):
        self.number = number
        self.manual = []  # [step text]
        self.applied = []  # [(kind, value)]
        self.errors = []  # [malformed line in ### Applied steps]


class ChangelogError(ValueError):
    pass


def valid_value(value):
    return value == value.strip() and not any(unicodedata.category(c) == "Cc" for c in value)


def parse(text):
    """The entries of CHANGELOG.md `text`, in file order: [Entry]."""
    entries, entry, section, bullet = [], None, None, False
    for line in text.splitlines():
        heading = re.match(r"## #(\d+)\b", line)
        if heading:
            entry = Entry(int(heading.group(1)))
            entries.append(entry)
            section, bullet = None, False
        elif line.startswith("## "):
            entry, section, bullet = None, None, False
        elif line.startswith("###"):
            title = line.strip()
            section = title if entry is not None and title in ("### Manual steps", "### Applied steps") else None
            bullet = False
        elif section is None or not line.strip():
            continue
        elif section == "### Applied steps":
            step = APPLIED.fullmatch(line)
            if step and valid_value(step.group(2)):
                entry.applied.append((step.group(1), step.group(2)))
            else:
                entry.errors.append(line)
        elif line.startswith("- "):
            entry.manual.append(line[2:].strip())
            bullet = True
        elif bullet and line.startswith("  "):
            entry.manual[-1] += " " + line.strip()
        else:
            bullet = False
    return entries


def new_entries(old_text, new_text):
    """The entries of `new_text` whose PR number `old_text` lacks, in the new file's order. None counts as empty."""
    old = {entry.number for entry in parse(old_text or "")}
    return [entry for entry in parse(new_text or "") if entry.number not in old]


def applied_steps(entries):
    """[(PR number, kind, value)] of `entries`, oldest entry first (the file is newest first), in bullet order.

    Raises ChangelogError naming the PR number and the line of the first malformed step."""
    for entry in entries:
        if entry.errors:
            raise ChangelogError(f"malformed applied step in #{entry.number}: {entry.errors[0]!r}")
    return [(entry.number, kind, value) for entry in reversed(entries) for kind, value in entry.applied]
