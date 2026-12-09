"""The whole flow for a code change: align the model, check it, turn violations into tests.

    uv run Tasks/LoyaltyPoints/pipeline.py [--base REF] [--model M] [--rounds N] [--no-tests]

  1. align     Does the model still follow the code? check_traces.sh samples
               runs of python/loyalty.py and checks them against
               tla/LoyaltyPoints.tla. If any is rejected, an agent (headless
               Claude Code, prompt lib/llm/model_update.md) updates the model,
               given the code diff against REF (default HEAD) and the
               rejections; it may edit only the spec, the defaults line of
               the .expect file and the label table. Then alignment is
               checked again, here, not taken from the agent: up to N rounds.
  2. check     expect.sh: every property under every setting in the .expect
               file, with one TLC worker so counterexamples are shortest.
  3. tests     Every counterexample (a violated invariant, or a liveness
               property: a loop) is replayed and shrunk (the mechanical
               shrinker of conventional_test.py; loops are kept whole);
               counterexamples that shrink to the same scenario are one bug
               seen under several settings. One per scenario becomes a harness
               test (python/counterexample_to_test.py), and an agent writes a
               conventional test for it, gated (conventional_test.py).

Stops at the first step that fails to finish. The model update and the tests
are left in the working tree for review. With --report PATH, what happened is
also written there as JSON (for lib/experiments/run.py): keys "align",
"check", "tests", "stopped" and "cost_usd".
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.stdout.reconfigure(line_buffering=True)  # keep our lines in order with subprocesses

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE / "python"))
EXPECT = HERE / "tla" / "LoyaltyPoints.expect"
SPEC = HERE / "tla" / "LoyaltyPoints.tla"
ALLOWED = ["Tasks/LoyaltyPoints/tla/LoyaltyPoints.tla", "Tasks/LoyaltyPoints/tla/LoyaltyPoints.expect",
           "Tasks/LoyaltyPoints/python/sim.py"]
SCHEMA = {
    "type": "object",
    "properties": {"change": {"type": "string"}, "aligned": {"type": "boolean"}, "notes": {"type": "string"}},
    "required": ["change", "aligned", "notes"],
}
REPORT: dict = {"align": {}, "check": {}, "tests": {}, "stopped": None, "cost_usd": 0.0}


def sh(*cmd: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env={**os.environ, **(env or {})})


def banner(text: str) -> None:
    print(f"\n== {text}", flush=True)


# -- 1. align ------------------------------------------------------------------------


def align(seed: int) -> tuple[bool, str]:
    """Trace validation of the code against the model. Returns (aligned, report)."""
    out = sh("Tasks/LoyaltyPoints/check_traces.sh", "-n", "40", "--seed", str(seed)).stdout
    summary = re.search(r"\d+ traces: .*", out)
    rejected = re.findall(r"REJECTED .*?(?=\nREJECTED|\nERROR|\n\n\d+ traces)", out, re.S)
    report = (summary.group(0) if summary else out[-500:]) + "\n" + "\n".join(rejected[:3])
    aligned = bool(summary) and ", 0 rejected, 0 errors" in summary.group(0)
    REPORT["align"].setdefault("samples", []).append(
        {"seed": seed, "summary": summary.group(0) if summary else None, "aligned": aligned})
    return aligned, report


def snapshot() -> dict[str, str]:
    """Every file git sees as changed or new, with a hash of its content."""
    out = sh("git", "status", "--porcelain", "--untracked-files=all").stdout
    files = {}
    for line in out.splitlines():
        path = line[3:]
        p = ROOT / path
        files[path] = hashlib.sha1(p.read_bytes()).hexdigest() if p.exists() else "deleted"
    return files


def requirement_lines() -> list[str]:
    return [line for line in EXPECT.read_text().splitlines() if not line.startswith("defaults")]


def update_model(base: str, rejections: str, model: str) -> dict:
    import sim  # the label table, for the prompt

    labels = "ACTIONS = " + json.dumps({f"{op} {coll}": a for (op, coll), a in sim.ACTIONS.items()}, indent=1)
    diff = sh("git", "diff", base, "--", "Tasks/LoyaltyPoints/python/loyalty.py", "Tasks/LoyaltyPoints/python/store.py").stdout
    text = (ROOT / "lib" / "llm" / "model_update.md").read_text().format(
        expect_file="tla/LoyaltyPoints.expect",
        allowed_files=", ".join(ALLOWED),
        max_runs=4,
        align_cmd="Tasks/LoyaltyPoints/check_traces.sh -n 30",
        diff=diff or "(no diff against the base: the model may have been out of line already)",
        loyalty_py=(HERE / "python" / "loyalty.py").read_text(),
        expect=EXPECT.read_text(),
        spec=SPEC.read_text(),
        labels=labels,
        rejections=rejections,
    )
    proc = sh("claude", "-p", text, "--model", model, "--output-format", "json", "--no-session-persistence",
              "--json-schema", json.dumps(SCHEMA),
              "--allowedTools", "Read", "Glob", "Grep", *[f"Edit({f})" for f in ALLOWED],
              *[f"Write({f})" for f in ALLOWED], "Bash(Tasks/LoyaltyPoints/check_traces.sh:*)",
              "--disallowedTools", "WebFetch", "WebSearch", "Agent", "Task")
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"error": proc.stderr[-500:]}
    return {"answer": out.get("structured_output"), "cost_usd": out.get("total_cost_usd"), "turns": out.get("num_turns")}


# -- 2. check ------------------------------------------------------------------------


def check() -> list[list[str]]:
    """expect.sh with one TLC worker; returns the rows that differ from expectations."""
    with tempfile.NamedTemporaryFile(suffix=".tsv", delete=False) as f:
        results = f.name
    sh("lib/tla/expect.sh", rel(SPEC), rel(EXPECT), env={"RESULTS": results, "TLC_WORKERS": "1"})
    rows = [line.split("\t") for line in Path(results).read_text().splitlines() if line.strip()]
    os.unlink(results)
    return [r for r in rows if r[5] != r[6]]


def rel(p: Path) -> str:
    return str(p.relative_to(ROOT))


# -- main ----------------------------------------------------------------------------


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="HEAD", help="the code change is the diff against this")
    p.add_argument("--model", default="sonnet")
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--no-tests", action="store_true", help="stop after the TLC checks")
    p.add_argument("--report", type=Path, help="write what happened here, as JSON")
    args = p.parse_args()
    try:
        return run(args)
    finally:
        if args.report:
            REPORT["cost_usd"] = round(REPORT["cost_usd"], 4)
            args.report.write_text(json.dumps(REPORT, indent=1) + "\n")


def stop(stage: str, code: int) -> int:
    REPORT["stopped"] = stage
    return code


def run(args: argparse.Namespace) -> int:
    A, C, T = REPORT["align"], REPORT["check"], REPORT["tests"]

    banner("1. align: does the model follow the code?")
    aligned, report = align(seed=0)
    print(report)
    A["rejected"] = not aligned
    A["rounds"] = []
    for round in range(1, args.rounds + 1):
        if aligned:
            break
        print(f"\n-- round {round}: the model is out of line; asking an agent to update it")
        before, requirements = snapshot(), requirement_lines()
        ans = update_model(args.base, report, args.model)
        a = ans.get("answer") or {}
        REPORT["cost_usd"] += ans.get("cost_usd") or 0
        A["rounds"].append({"change": a.get("change"), "notes": a.get("notes"), "cost_usd": ans.get("cost_usd"),
                            "turns": ans.get("turns"), "error": ans.get("error")})
        print(f"   agent (${ans.get('cost_usd') or 0:.2f}, {ans.get('turns')} turns): {a.get('change') or ans}")
        if a.get("notes"):
            print(f"   notes: {a['notes']}")
        after = snapshot()
        touched = sorted(f for f in set(before) | set(after) if before.get(f) != after.get(f))
        stray = [f for f in touched if f not in ALLOWED]
        A["rounds"][-1]["touched"] = touched
        if stray or requirement_lines() != requirements:
            A["rounds"][-1]["out_of_scope"] = stray or ["requirement lines of the .expect file"]
            print(f"   REJECTED: changed {stray or 'the requirement lines of the .expect file'}; "
                  "undo it and look at the agent's change by hand")
            return stop("align: edit out of scope", 1)
        print(f"   changed: {touched or 'nothing'}")
        aligned, report = align(seed=round)  # a fresh sample, not the one the agent saw
        print("   alignment, checked here: " + report)
    A["aligned"] = aligned
    A["model_diff"] = sh("git", "diff", "--", *ALLOWED).stdout
    A["model_change"] = changed_lines(A["model_diff"])
    A["files_changed"] = sh("git", "diff", "--name-only", "--", *ALLOWED).stdout.split()
    if not aligned:
        print("\nthe model does not follow the code: stopping")
        return stop("align: not aligned", 1)
    print("the model follows the code")
    if A["model_diff"]:
        print("\nmodel update for review:\n" + A["model_diff"])

    banner("2. check: TLC, every property of the .expect file")
    differ = check()
    C["differ"] = [{"kind": kind, "name": name, "overrides": overrides, "expected": expected, "got": got}
                   for spec, kind, name, overrides, defaults, expected, got, out in differ]
    C["violated"] = sorted({d["name"] for d in C["differ"] if d["got"] == "VIOLATED"})
    if not differ:
        print("every property holds as expected: done")
        return stop("check: all as expected", 0)
    violations = []
    for spec, kind, name, overrides, defaults, expected, got, out in differ:
        print(f"   expected {expected}, got {got}: {kind} {name} {overrides}")
        if got == "VIOLATED" and out:  # an invariant, or a liveness property (a loop)
            n = len(re.findall(r"^State \d+:", (ROOT / out).read_text(), re.M))
            violations.append((n, name, overrides or "defaults", out))
    if args.no_tests:
        return stop("check: violations (--no-tests)", 1)

    banner("3. tests: one per distinct scenario among the counterexamples")
    import conventional_test as ct  # its shrinker; also puts python/ on the path

    staging = HERE / "python" / "generated" / "staging"
    shutil.rmtree(staging, ignore_errors=True)
    scenarios: dict[str, list[tuple[str, str, Path]]] = {}
    for n, name, setting, out in sorted(violations):  # shortest first: it represents its scenario
        r = sh("uv", "run", "--quiet", "Tasks/LoyaltyPoints/python/counterexample_to_test.py", out,
               "--out-dir", str(staging), env={"VIRTUAL_ENV": ""})
        m = re.search(r"wrote (\S+\.py)", r.stdout)
        if not m:
            why = r.stdout.strip() or r.stderr.strip()[-300:]
            T.setdefault("no_test", []).append({"property": name, "setting": setting, "why": why})
            print(f"   {name} ({setting}): no test: " + why)
            continue
        cx_file = Path(m.group(1)).with_suffix(".json")
        cx = json.loads(cx_file.read_text())
        config, schedule = ct.shrink(cx, *ct.load(cx))
        key = f"{config}: " + ", ".join(map(str, schedule))
        scenarios.setdefault(key, []).append((name, setting, cx_file))
    chosen = []
    T["scenarios"] = []
    for key, members in scenarios.items():
        name, setting, cx_file = members[0]
        print(f"\n   scenario: {key}\n     breaks: " + "; ".join(f"{n} ({st})" for n, st, _ in members))
        for suffix in (".py", ".json"):
            dest = HERE / "python" / "counterexamples" / cx_file.with_suffix(suffix).name
            shutil.move(cx_file.with_suffix(suffix), dest)
        chosen.append(str(dest))
        T["scenarios"].append({"scenario": key, "breaks": [f"{n} ({st})" for n, st, _ in members],
                               "harness_test": rel(dest.with_suffix(".py"))})
        print(f"     harness test: {rel(dest.with_suffix('.py'))}")
    shutil.rmtree(staging, ignore_errors=True)  # the duplicates: pytest would collect them; none if no test
    print()
    if chosen:
        subprocess.run(["uv", "run", "--quiet", "Tasks/LoyaltyPoints/conventional_test.py", *chosen,
                        "--base", args.base, "--model", args.model], cwd=ROOT, text=True, env={**os.environ, "VIRTUAL_ENV": ""})
    for s in T["scenarios"]:  # what conventional_test.py logged for each
        log_file = HERE / "python" / "generated" / "conventional" / (Path(s["harness_test"]).stem + ".json")
        log = json.loads(log_file.read_text()) if log_file.exists() else {}
        agent = log.get("agent") or {}
        REPORT["cost_usd"] += agent.get("cost_usd") or 0
        s["unit_test"] = {"decision": (agent.get("answer") or {}).get("decision"), "accepted": log.get("accepted", False),
                          "failed_gates": [g for g, r in (log.get("gates") or {}).items() if not r["ok"]],
                          "cost_usd": agent.get("cost_usd")}
    T["harness_tests"] = len(T["scenarios"])
    T["accepted"] = sum(s["unit_test"]["accepted"] for s in T["scenarios"])
    T["rejected"] = T["harness_tests"] - T["accepted"]
    return stop("tests: written", 1)


def changed_lines(diff: str) -> list[str]:
    """The added lines of a diff, without the +, for a short summary of the model change."""
    return [l[1:].strip() for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]


if __name__ == "__main__":
    raise SystemExit(main())
