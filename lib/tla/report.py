"""Report TLA+ check results, for a terminal or for GitHub Actions.
    python3 lib/tla/report.py <results.tsv>

Reads the rows expect.sh appends when $RESULTS is set. On GitHub Actions:
  - a result that differs from its expectation is an error annotation on the
    property's line in the spec, and fails the run;
  - a known violation (expected VIOLATED, in a task spec) is a warning
    annotation, one per property, listing the constants it fails under;
  - the job summary gets a table per spec and every counterexample trace.
Library specs (lib/) expect VIOLATED for reachability witnesses, not bugs,
so those are reported in the table but not annotated.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
GITHUB = os.environ.get("GITHUB_ACTIONS") == "true"


@dataclass
class Row:
    spec: str
    kind: str
    name: str
    overrides: str
    defaults: str
    expected: str
    got: str
    out: str

    @property
    def matches(self) -> bool:
        return self.expected == self.got

    @property
    def is_library(self) -> bool:
        return self.spec.startswith("lib/")

    @property
    def label(self) -> str:
        if not self.matches:
            return "❌ differs"
        if self.got == "OK":
            return "✅ holds"
        return "🔎 witness" if self.is_library else "⚠️ known violation"


def read_rows(path: str) -> list[Row]:
    rows = []
    for line in Path(path).read_text().splitlines():
        if line.strip():
            rows.append(Row(*line.split("\t")))
    return rows


def definition_line(spec: str, name: str) -> int:
    for i, text in enumerate(Path(spec).read_text().splitlines(), 1):
        if re.match(rf"{re.escape(name)}\s*==", text):
            return i
    return 1


def trace(out: str) -> str:
    if not out or not Path(out).exists():
        return ""
    return subprocess.run(
        [sys.executable, str(HERE / "trace.py"), out], capture_output=True, text=True
    ).stdout


def escape(msg: str) -> str:  # workflow-command message escaping
    return msg.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def escape_prop(value: str) -> str:  # property values (file, title): also , and :
    return escape(value).replace(",", "%2C").replace(":", "%3A")


def annotate(rows: list[Row]) -> None:
    for r in rows:
        if not r.matches:
            msg = f"Expected {r.expected}, got {r.got}, with {r.overrides or 'the defaults'}."
            if r.got == "VIOLATED":
                msg += "\n" + trace(r.out)
            print(
                f"::error file={r.spec},line={definition_line(r.spec, r.name)},"
                f"title={escape_prop(f'{r.name}: expected {r.expected}, got {r.got}')}::{escape(msg)}"
            )
    known: dict[tuple[str, str], list[str]] = defaultdict(list)
    for r in rows:
        if r.matches and r.got == "VIOLATED" and not r.is_library:
            known[(r.spec, r.name)].append(r.overrides or "defaults")
    for (spec, name), settings in known.items():
        print(
            f"::warning file={spec},line={definition_line(spec, name)},"
            f"title={escape_prop(f'Known violation: {name}')}::"
            + escape("Violated with: " + "; ".join(settings) + ". See the job summary for traces.")
        )


def summary(rows: list[Row]) -> str:
    differ = [r for r in rows if not r.matches]
    known = [r for r in rows if r.matches and r.got == "VIOLATED" and not r.is_library]
    lines = [
        "# TLA+ model checks",
        "",
        f"**{len(rows)} checks: {len(rows) - len(differ)} as expected, {len(differ)} differ.** "
        f"Known violations in the baseline: {len(known)}.",
        "",
    ]
    by_spec: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        by_spec[r.spec].append(r)
    # Specs with surprises first, then tasks, then the library.
    order = sorted(by_spec, key=lambda s: (all(r.matches for r in by_spec[s]), s.startswith("lib/"), s))
    for spec in order:
        srows = by_spec[spec]
        lines += [f"## `{spec}`", "", f"Defaults: `{srows[0].defaults}`", ""]
        lines += ["| Result | Property | Constants | Expected | Got |", "|---|---|---|---|---|"]
        for r in srows:
            const = f"`{r.overrides}`" if r.overrides else "defaults"
            lines.append(f"| {r.label} | `{r.name}` | {const} | {r.expected} | {r.got} |")
        lines.append("")
        for r in srows:
            if r.got == "VIOLATED" and not (r.is_library and r.matches):
                lines += [
                    f"<details><summary>{r.label}: <code>{r.name}</code> with "
                    f"<code>{r.overrides or 'defaults'}</code></summary>",
                    "",
                    "```",
                    trace(r.out).rstrip(),
                    "```",
                    "</details>",
                    "",
                ]
    return "\n".join(lines) + "\n"


def main() -> int:
    rows = read_rows(sys.argv[1])
    differ = [r for r in rows if not r.matches]
    if GITHUB:
        annotate(rows)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(summary(rows))
    print(f"\n{len(rows)} checks: {len(rows) - len(differ)} as expected, {len(differ)} differ.")
    for r in differ:
        print(f"  differs: {r.spec} {r.name} {r.overrides}: expected {r.expected}, got {r.got}")
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
