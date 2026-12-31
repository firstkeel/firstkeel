"""
Decide which of Grype's findings stop the production image.

Reads the JSON report of `grype --by-cve` and fails on a CVE that has a fix and
is either on CISA's Known Exploited Vulnerabilities list, or rated High or
Critical with an EPSS score - its chance of exploitation in the next 30 days -
of at least $EPSS_THRESHOLD. Every other fixable High or Critical CVE warns.
Unfixed ones are only counted: there is nothing to update to. Each finding
.grype.yaml ignores warns on every run, and one ignored without a reason fails.

  EPSS_THRESHOLD=0.1 python3 -I gate.py grype.json

Prints GitHub annotations and appends a table to $GITHUB_STEP_SUMMARY. Run by
the runner's own Python, so it uses the standard library only and runs on 3.12.
docs/architecture/development.md records why the gate stops where it does.
"""

import json
import os
import sys
from collections import Counter
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import NoReturn

SEVERE = frozenset({"High", "Critical"})

FIXES = (
    "Update the package: bump the base image's digest in .devcontainer/Dockerfile"
    " (Dependabot waits 7 days - edit the line yourself to skip that), upgrade the"
    " one package in the Dockerfile (apt-get install --only-upgrade <package>), or"
    " bump it in uv.lock. To ship it anyway, add the CVE to .grype.yaml with a"
    " reason."
)


class Verdict(Enum):
    BLOCKS = "blocks"
    WARNS = "warns"
    MINOR = "fixable below High"
    UNFIXED = "no fix yet"


@dataclass(frozen=True)
class Finding:
    cve: str
    severity: str
    package: str
    version: str
    kind: str
    fixed_in: tuple[str, ...]
    exploited: bool
    epss: float | None

    def verdict(self, threshold: float) -> Verdict:
        if not self.fixed_in:
            return Verdict.UNFIXED
        if self.exploited:
            return Verdict.BLOCKS
        if self.severity not in SEVERE:
            return Verdict.MINOR
        if self.epss is not None and self.epss >= threshold:
            return Verdict.BLOCKS
        return Verdict.WARNS

    def why(self) -> str:
        """
        Say what makes the finding matter, for its annotation and table row.

        Returns:
            str: `on CISA's known-exploited list`, else its severity and EPSS.
        """
        if self.exploited:
            return "on CISA's known-exploited list"
        epss = "no EPSS score" if self.epss is None else f"EPSS {self.epss:.1%}"
        return f"{self.severity}, {epss}"

    def line(self) -> str:
        fixed = (
            f"fixed in {', '.join(self.fixed_in)}" if self.fixed_in else "no fix yet"
        )
        return f"{self.package} {self.version} ({self.kind}), {fixed}: {self.why()}"


@dataclass(frozen=True)
class Ignored:
    finding: Finding
    reason: str
    explained: bool


class ReportError(Exception):
    """Grype's report isn't shaped as this gate expects."""


def fail(message: str) -> NoReturn:
    sys.stdout.write(f"::error::{escape(message)}\n")
    sys.exit(1)


def escape(text: str) -> str:
    """
    Escape an annotation's message, as GitHub's workflow commands require.

    Returns:
        str: The text with `%`, CR and LF percent-encoded.
    """
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def cell(text: str) -> str:
    return text.replace("|", "\\|")


def field(record: object, key: str) -> object:
    if not isinstance(record, dict):
        raise ReportError(f"expected an object holding `{key}`, got {record!r}")
    value: object = record.get(key)
    return value


def text(record: object, key: str) -> str:
    value = field(record, key)
    if not isinstance(value, str):
        raise ReportError(f"`{key}` should be a string, got {value!r}")
    return value


def items(record: object, key: str) -> list[object]:
    """
    Read a list that Grype may also leave out or write as null.

    Returns:
        list[object]: The entries, or an empty list when the key is absent.

    Raises:
        ReportError: When the key holds something other than a list.
    """
    value = field(record, key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise ReportError(f"`{key}` should be a list, got {value!r}")
    return value


def epss_score(vulnerability: object) -> float | None:
    """
    Read the highest EPSS score Grype attached to the CVE.

    Returns:
        float | None: The score, from 0 to 1, or None when FIRST hasn't scored it.

    Raises:
        ReportError: When a score isn't a number.
    """
    scores = [field(entry, "epss") for entry in items(vulnerability, "epss")]
    numbers = [score for score in scores if isinstance(score, (int, float))]
    if len(numbers) != len(scores):
        raise ReportError(f"an EPSS score isn't a number: {scores!r}")
    return max(numbers, default=None)


def finding(match: object) -> Finding:
    vulnerability = field(match, "vulnerability")
    artifact = field(match, "artifact")
    fix = field(vulnerability, "fix")
    fixed = text(fix, "state") == "fixed"
    return Finding(
        cve=text(vulnerability, "id"),
        severity=text(vulnerability, "severity"),
        package=text(artifact, "name"),
        version=text(artifact, "version"),
        kind=text(artifact, "type"),
        fixed_in=tuple(str(v) for v in items(fix, "versions")) if fixed else (),
        # The KEV catalogue's entries for the CVE, or null.
        exploited=bool(items(vulnerability, "knownExploited")),
        epss=epss_score(vulnerability),
    )


def ignored(match: object) -> Ignored:
    """
    Read a finding .grype.yaml ignored, with the reasons its rules give.

    Returns:
        Ignored: The finding and its rules' reasons. Unexplained when a rule
        naming the CVE gives no reason.
    """
    rules = items(match, "appliedIgnoreRules")
    # Only rules naming a CVE must explain themselves: Grype's own defaults
    # match on packages and carry no reason, which isn't the user's to fix.
    named = [rule for rule in rules if field(rule, "vulnerability")]
    reasons = [str(field(rule, "reason") or "") for rule in named]
    shown = "; ".join(reason for reason in reasons if reason)
    fallback = "no reason given" if named else "a rule of Grype's own"
    return Ignored(finding(match), reason=shown or fallback, explained=all(reasons))


def read_report(path: Path) -> tuple[list[Finding], list[Ignored]]:
    try:
        report: object = json.loads(path.read_text())
        matches = [finding(match) for match in items(report, "matches")]
        skipped = [ignored(match) for match in items(report, "ignoredMatches")]
    except FileNotFoundError:
        fail(f"No Grype report at {path} - the scan step writes it; check its log.")
    except (json.JSONDecodeError, ReportError) as error:
        fail(
            f"Grype's report {path} isn't what the gate reads ({error}) - a new"
            " Grype release may have changed its JSON; update gate.py to match."
        )
    return matches, skipped


def threshold() -> float:
    value = os.environ.get("EPSS_THRESHOLD", "")
    try:
        number = float(value)
    except ValueError:
        number = -1.0
    if not 0 <= number <= 1:
        fail(
            f"EPSS_THRESHOLD is {value!r} - set the action's epss-threshold input"
            " to a score from 0 to 1, such as 0.1 for 10%."
        )
    return number


def annotations(
    verdicts: list[tuple[Finding, Verdict]], skipped: list[Ignored]
) -> list[str]:
    lines = []
    for item, verdict in verdicts:
        if verdict is Verdict.BLOCKS:
            lines.append(
                f"::error title={item.cve} blocks the image::{escape(item.line())}"
            )
        elif verdict is Verdict.WARNS:
            lines.append(f"::warning title={item.cve}::{escape(item.line())}")
    for entry in skipped:
        # An opt-out stays visible on every run, not only the day it was added.
        message = f"{entry.finding.line()} - ignored: {entry.reason}"
        lines.append(f"::warning title={entry.finding.cve} ignored::{escape(message)}")
    return lines


def summary(
    verdicts: list[tuple[Finding, Verdict]], skipped: list[Ignored], limit: float
) -> str:
    """
    Write the job summary: what blocks, what warns, what was ignored, the rest counted.

    Returns:
        str: Markdown for $GITHUB_STEP_SUMMARY.
    """
    rows = [
        f"| {verdict.value} | {item.cve} | {cell(item.package)} {cell(item.version)}"
        f" | {cell(', '.join(item.fixed_in))} | {cell(item.why())} |"
        for item, verdict in verdicts
        if verdict in {Verdict.BLOCKS, Verdict.WARNS}
    ]
    rows += [
        f"| ignored | {entry.finding.cve} | {cell(entry.finding.package)}"
        f" {cell(entry.finding.version)} | {cell(', '.join(entry.finding.fixed_in))}"
        f" | {cell(entry.reason)} |"
        for entry in skipped
    ]
    counts = Counter(verdict for _, verdict in verdicts)
    lines = [
        "## Image scan",
        "",
        (
            "Fails on a fixable CVE that is on CISA's known-exploited list, or High"
            f" or Critical with an EPSS score of {limit:.0%} or more."
        ),
        "",
        ", ".join(f"{counts[verdict]} {verdict.value}" for verdict in Verdict)
        + f", {len(skipped)} ignored.",
    ]
    if rows:
        lines += [
            "",
            "| Verdict | CVE | Package | Fixed in | Why |",
            "| --- | --- | --- | --- | --- |",
            *rows,
        ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        fail("Usage: gate.py <grype.json> - the scan-image action passes the path.")
    limit = threshold()
    matches, skipped = read_report(Path(arguments[0]))
    verdicts = [(item, item.verdict(limit)) for item in matches]
    for line in annotations(verdicts, skipped):
        sys.stdout.write(line + "\n")
    report = summary(verdicts, skipped, limit)
    sys.stdout.write(report)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with Path(summary_path).open("a") as file:
            file.write(report)
    # Both at once, so one run names everything there is to fix.
    errors = []
    unexplained = sorted(
        {entry.finding.cve for entry in skipped if not entry.explained}
    )
    if unexplained:
        errors.append(
            f".grype.yaml ignores {', '.join(unexplained)} without a reason - give"
            " each rule a `reason:` saying why the image may ship with it."
        )
    blocking = sorted(
        {item.cve for item, verdict in verdicts if verdict is Verdict.BLOCKS}
    )
    if blocking:
        errors.append(f"{', '.join(blocking)} block the image. {FIXES}")
    if errors:
        fail("\n".join(errors))


if __name__ == "__main__":
    main()
