"""Compare two JUnit XML reports and flag new failures, skips and missing tests."""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import NamedTuple

FAILURES = {"failure", "error"}
BLOCKING = {"regression", "changed_failure", "missing", "new_skip"}
NOT_RUN = {"skipped", "notrun", "disabled", "suppressed"}


class TestID(NamedTuple):
    suite: tuple[str, ...]
    classname: str
    name: str


class Result(NamedTuple):
    status: str
    kind: str = ""
    message: str = ""


Report = dict[TestID, Result]


class Collector:
    """XML parser target. Ignore text, including stack traces and captured output."""

    def __init__(self) -> None:
        self.report: Report = {}
        self.stack: list[str] = []
        self.suites: list[str] = []
        self.current: TestID | None = None
        self.skip_hint = False

    def doctype(self, name, pubid, system):
        raise ValueError("DOCTYPE is not supported")

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        tag = tag.rsplit("}", 1)[-1]
        parent = self.stack[-1] if self.stack else None
        if not parent and tag not in {"testsuite", "testsuites"}:
            raise ValueError("expected a testsuite or testsuites root")
        if tag == "testsuite":
            if parent not in {None, "testsuites", "testsuite"} or self.current:
                raise ValueError("unexpected nested suite")
            self.suites.append(attrs.get("name", ""))
        elif tag == "testcase":
            if parent != "testsuite" or self.current:
                raise ValueError("expected a testcase directly inside a testsuite")
            name = attrs.get("name", "")
            if not name.strip():
                raise ValueError("testcase has no name")
            key = TestID(tuple(self.suites), attrs.get("classname", ""), name)
            if key in self.report:
                raise ValueError(f"duplicate testcase {key!r}")
            self.current = key
            # GoogleTest can report disabled cases without a <skipped> child.
            self.skip_hint = any(attrs.get(k, "").lower() in NOT_RUN for k in ("status", "result"))
            self.report[key] = Result("passed")
        elif tag in {"failure", "error", "skipped"}:
            if parent != "testcase" or self.current is None:
                raise ValueError(f"unexpected {tag} outside a testcase")
            if self.report[self.current].status != "passed":
                raise ValueError(f"multiple outcomes for {self.current!r}")
            self.report[self.current] = Result(tag, attrs.get("type", ""), attrs.get("message", ""))
        self.stack.append(tag)

    def end(self, tag: str) -> None:
        closed = self.stack.pop()
        if closed == "testsuite":
            self.suites.pop()
        elif closed == "testcase" and self.current is not None:
            if self.skip_hint and self.report[self.current].status == "passed":
                self.report[self.current] = Result("skipped")
            self.current = None

    def close(self) -> Report:
        if not self.report:
            raise ValueError("no testcases found")
        return self.report


def read_report(path: Path) -> Report:
    parser = ET.XMLParser(target=Collector())
    try:
        with path.open("rb") as stream:
            while chunk := stream.read(65536):
                parser.feed(chunk)
        return parser.close()
    except (OSError, ET.ParseError, ValueError, LookupError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def classify(before: Result | None, after: Result | None, ignore_messages: bool) -> str:
    if after is None:
        return "missing"
    if after.status in FAILURES:
        if before is None or before.status not in FAILURES:
            return "regression"
        if before == after or (ignore_messages and before[:2] == after[:2]):
            return "persistent"
        return "changed_failure"
    if after.status == "skipped":
        return "unchanged" if before and before.status == "skipped" else "new_skip"
    if before is None:
        return "added"
    if before.status in FAILURES:
        return "recovered"
    return "resumed" if before.status == "skipped" else "unchanged"


def compare(baseline: Report, candidate: Report, *, ignore_messages: bool = False) -> dict:
    counts: Counter[str] = Counter()
    changes = []
    for key in sorted(baseline.keys() | candidate.keys()):
        before, after = baseline.get(key), candidate.get(key)
        change = classify(before, after, ignore_messages)
        counts[change] += 1
        if change != "unchanged":
            changes.append(
                {
                    "change": change,
                    "suite": list(key.suite),
                    "classname": key.classname,
                    "name": key.name,
                    "before": before.status if before else None,
                    "after": after.status if after else None,
                }
            )
    return {
        "ok": not BLOCKING.intersection(counts),
        "baseline_tests": len(baseline),
        "candidate_tests": len(candidate),
        "counts": dict(sorted(counts.items())),
        "changes": changes,
    }


def printable(text: str) -> str:
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in text)


def render(report: dict) -> str:
    lines = []
    for row in report["changes"]:
        parts = [*row["suite"], row["classname"], row["name"]]
        name = printable(" :: ".join(p for p in parts if p))
        transition = f"{row['before'] or 'absent'} -> {row['after'] or 'absent'}"
        lines.append(f"[{row['change']}] {name} ({transition})")
    counts = ", ".join(f"{n} {key}" for key, n in report["counts"].items())
    lines.append(
        f"{report['baseline_tests']} baseline, {report['candidate_tests']} candidate | {counts}"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="reference JUnit XML file")
    parser.add_argument("candidate", type=Path, help="new JUnit XML file")
    parser.add_argument("--json", action="store_true", help="print a JSON report")
    parser.add_argument(
        "--ignore-messages", action="store_true", help="ignore differences in failure messages"
    )
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        report = compare(
            read_report(args.baseline),
            read_report(args.candidate),
            ignore_messages=args.ignore_messages,
        )
    except ValueError as exc:
        print(f"junit-delta-check: {printable(str(exc))}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.json else render(report))
    return int(not report["ok"])


if __name__ == "__main__":
    sys.exit(main())
