#!/usr/bin/env python3
"""Check that a release is consistent, and print its notes.

    tools/check_release.py                 version, CHANGELOG and README agree
    tools/check_release.py --tag v1.3.2    ... and so does the tag
    tools/check_release.py --notes         print the CHANGELOG section of the version

The version lives in bitchr/__init__.py. The first section of CHANGELOG.md
must be "## <version> — <YYYY-MM-DD>" and the README status line must name
the same version. Exit status 1, with the reason, when something differs.
"""

import argparse
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_RE = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.M)
HEADING_RE = re.compile(r"^## (\S+) — (\d{4}-\d{2}-\d{2})\s*$", re.M)
STATUS_RE = re.compile(r"^Status: \*\*([^*]+)\*\*", re.M)
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+((a|b|rc)\d+)?$")


def version() -> str:
    m = VERSION_RE.search((ROOT / "bitchr" / "__init__.py").read_text(encoding="utf-8"))
    if not m:
        sys.exit("bitchr/__init__.py: no __version__")
    return m.group(1)


def changelog_sections() -> list[tuple[str, str, str]]:
    """(version, date, body) for every section, newest first."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    heads = list(HEADING_RE.finditer(text))
    out = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        out.append((m.group(1), m.group(2), text[m.end():end].strip()))
    return out


def problems(v: str, tag: str | None) -> list[str]:
    errs = []
    if not SEMVER_RE.match(v):
        errs.append(f"__version__ {v!r} is not X.Y.Z (optionally aN, bN, rcN)")
    sections = changelog_sections()
    if not sections:
        errs.append("CHANGELOG.md: no '## X.Y.Z — YYYY-MM-DD' section")
    else:
        top, day, body = sections[0]
        if top != v:
            errs.append(f"CHANGELOG.md: first section is {top}, __version__ is {v}")
        try:
            date.fromisoformat(day)
        except ValueError:
            errs.append(f"CHANGELOG.md: {day!r} is not a date")
        if not body:
            errs.append(f"CHANGELOG.md: section {top} is empty")
        seen = [s[0] for s in sections]
        dups = sorted({x for x in seen if seen.count(x) > 1})
        if dups:
            errs.append(f"CHANGELOG.md: sections repeated: {', '.join(dups)}")
    m = STATUS_RE.search((ROOT / "README.md").read_text(encoding="utf-8"))
    if m and m.group(1) != v:
        errs.append(f"README.md: 'Status: **{m.group(1)}**', __version__ is {v}")
    if tag is not None and tag != f"v{v}":
        errs.append(f"tag {tag} does not match __version__ {v} (expected v{v})")
    return errs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tag", help="the git tag being released, e.g. v1.3.2")
    ap.add_argument("--notes", action="store_true", help="print the release notes of the version")
    a = ap.parse_args(argv)
    v = version()
    errs = problems(v, a.tag)
    if errs:
        for e in errs:
            print(f"error: {e}", file=sys.stderr)
        return 1
    if a.notes:
        print(changelog_sections()[0][2])
    else:
        print(f"bitchr {v}: version, CHANGELOG and README agree" + (f", tag {a.tag} too" if a.tag else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
