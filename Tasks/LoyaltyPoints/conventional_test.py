"""Ask an LLM agent for a conventional test of a TLC counterexample, then check it.

    uv run Tasks/LoyaltyPoints/conventional_test.py [counterexamples/X.json ...] [--base REF] [--model M] [--dry-run]

Input: counterexamples written by python/counterexample_to_test.py (the .json
next to each generated test; all of them by default). For each one:

  1. facts, computed mechanically from the schedule: the attempts, the
     faults and where they strike, whether attempts interleave, and the
     shortest sub-schedule that still breaks the property;
  2. the agent (headless Claude Code, `claude -p`) gets the prompt
     lib/llm/conventional_test.md filled in with the counterexample test, the
     facts, the property, the code and environment.md. It decides unit /
     integration / none and, unless none, writes
     python/regressions/<counterexample test>_conventional.py. It may only
     read, write that one file, and run tests through run_test.sh;
  3. gates, in plain Python; the agent's own report is not trusted:
       scope        nothing changed in the repo but the agent's own file
       imports      no harness (replay, sim, eventarc, properties)
       reproduces   on the code as it is, it fails with an AssertionError
       agrees       on the code before the change (REF, default HEAD): it
                    passes, if TLC finds no violation of the property with
                    the same constants in the model as it was at REF; and on
                    both versions it fails wherever the harness-driven test
                    fails
       stable       the same verdicts over 5 more runs
     A test that fails a gate is moved to python/generated/conventional/rejected/.

Every decision, with its facts and gate results, is logged in
python/generated/conventional/<name>.json, so the agent's "none" answers can
be compared with the facts later.
"""

from __future__ import annotations

import argparse
import ast
import inspect
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PY = HERE / "python"
sys.path.insert(0, str(ROOT / "lib" / "python"))
sys.path.insert(0, str(PY))

from properties import PROPERTIES  # noqa: E402
from replay import Config, ScheduleDoesNotApply, Scheduled, run_schedule  # noqa: E402

PROMPT = ROOT / "lib" / "llm" / "conventional_test.md"
LOGS = PY / "generated" / "conventional"
FORBIDDEN = {"replay", "sim", "eventarc", "properties", "counterexample_to_test", "gen_traces"}
ALLOWED = {"loyalty", "store", "pytest"} | set(sys.stdlib_module_names)
SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["unit", "integration", "none"]},
        "technique": {"type": "string"},
        "reason": {"type": "string"},
    },
    "required": ["decision", "technique", "reason"],
}


def rel(p: Path) -> str:
    return str(p.resolve().relative_to(ROOT))


# -- 1. facts ------------------------------------------------------------------------


def load(cx: dict[str, Any]) -> tuple[Config, list[Scheduled]]:
    c = cx["constants"]
    config = Config(events=tuple(c["Events"]), max_deliveries=c["MaxDeliveries"], max_crashes=c["MaxCrashes"],
                    duplicates=c["Duplicates"], zombies=c["Zombies"], retry_forever=c.get("RetryForever", False))
    return config, [Scheduled(tuple(s["move"]), s["label"]) for s in cx["schedule"]]


def breaks(cx: dict[str, Any], config: Config, schedule: list[Scheduled]) -> bool:
    try:
        trace = run_schedule(config, schedule)
    except ScheduleDoesNotApply:
        return False
    return bool(PROPERTIES[cx["property"]](trace))


def without_attempt(schedule: list[Scheduled], k: int) -> list[Scheduled]:
    """The schedule with attempt k never delivered; later attempts renumbered."""
    out, n = [], 0
    for s in schedule:
        kind, arg = s.move
        if kind == "deliver":
            n += 1
            if n == k:
                continue
            out.append(s)
        elif arg != k:
            out.append(Scheduled((kind, arg - 1 if arg > k else arg), s.label))
    return out


def tightened(config: Config, schedule: list[Scheduled], duplicates: bool) -> Config:
    """The smallest config the schedule fits: only the events it delivers, no
    more deliveries, crashes or timeouts than it uses. "At rest" (the Settled
    properties) means every allowed delivery happened, so a shorter schedule
    usually needs a tighter config to still end at rest."""
    delivered = [s.move[1] for s in schedule if s.move[0] == "deliver"]
    return Config(
        events=tuple(e for e in config.events if e in delivered) or config.events,
        max_deliveries=max([delivered.count(e) for e in set(delivered)] or [1]),
        max_crashes=sum(s.move[0] == "crash" for s in schedule),
        duplicates=duplicates,
        zombies=config.zombies and any(s.move[0] == "timeout" for s in schedule),
        retry_forever=config.retry_forever,
    )


def size(config: Config, schedule: list[Scheduled]) -> tuple:
    """What shrinking lowers; each accepted step lowers it, so shrinking ends."""
    return (len(schedule), len(config.events), config.max_deliveries, config.max_crashes,
            config.duplicates, config.zombies)


def shrink(cx: dict[str, Any], config: Config, schedule: list[Scheduled]) -> tuple[Config, list[Scheduled]]:
    """Drop whole attempts (one, or all of an event's), single faults and
    trailing moves, and tighten the config, while the property stays broken.
    A loop is kept whole: cutting moves out of it leaves no loop."""
    if cx.get("loop"):
        return config, schedule
    changed = True
    while changed:
        changed = False
        delivered = [s.move[1] for s in schedule if s.move[0] == "deliver"]
        cuts = [without_attempt(schedule, k) for k in range(len(delivered), 0, -1)]
        for e in dict.fromkeys(delivered):
            cut = schedule
            for k in range(len(delivered), 0, -1):
                if delivered[k - 1] == e:
                    cut = without_attempt(cut, k)
            cuts.append(cut)
        cuts += [schedule[:i] + schedule[i + 1:] for i in range(len(schedule) - 1, -1, -1)
                 if schedule[i].move[0] in ("crash", "timeout") or i == len(schedule) - 1]
        cuts.append(schedule)
        for cut in cuts:
            # tighten only: a fault the counterexample did not allow stays off
            for cfg in (config, tightened(config, cut, False), tightened(config, cut, config.duplicates)):
                if size(cfg, cut) < size(config, schedule) and breaks(cx, cfg, cut):
                    config, schedule, changed = cfg, cut, True
                    break
            if changed:
                break
    return config, schedule


def facts(cx: dict[str, Any]) -> str:
    config, schedule = load(cx)
    trace = cx["trace"]
    events, steps = {}, {}
    for i, (s, t) in enumerate(zip(schedule, trace["steps"]), 1):
        kind, arg = s.move
        if kind == "deliver":
            events[t["attempt"]] = arg
        elif kind in ("step", "crash"):
            steps.setdefault(arg, []).append(i)
    lines = [f"- attempts: {len(events)} ("
             + "; ".join(f"attempt {a}: {e}" for a, e in events.items()) + ")"]
    idle = [a for a in events if a not in steps]
    if idle:
        lines.append(f"- attempts delivered but never running a step (irrelevant to the bug): {idle}")
    for s, t in zip(schedule, trace["steps"]):
        if s.move[0] == "crash":
            lines.append(f"- crash: attempt {s.move[1]}, right before its {t['at']}")
        if s.move[0] == "timeout":
            lines.append(f"- timeout: attempt {s.move[1]}, right before its {t['at']} (it keeps running)")
    spans = {a: (min(ix), max(ix)) for a, ix in steps.items()}
    pairs = [(a, b) for a in spans for b in spans if a < b
             and spans[a][0] < spans[b][1] and spans[b][0] < spans[a][1]]
    if pairs:
        lines.append("- interleaving: " + "; ".join(
            f"attempts {a} and {b} take steps in between each other's (moves {spans[a][0]}-{spans[a][1]} "
            f"and {spans[b][0]}-{spans[b][1]})" for a, b in pairs))
    else:
        lines.append("- interleaving: none; each attempt runs its steps without another attempt "
                     "stepping in between")
    if cx.get("loop"):
        i, n = cx["loop"]
        stuck = [o for o, v in trace["steps"][n - 1]["state"]["status"].items() if v != "REWARDED"]
        lines.append(f"- loop: moves {i + 1}-{n} bring the run back to exactly the state after move {i} "
                     f"(the store and every attempt), with {', '.join(stuck)} not rewarded. "
                     + ("Eventarc retries without limit (RetryForever), so " if config.retry_forever else "So ")
                     + "this repeats forever: the property is broken by the loop, not by any one state.")
    else:
        small_config, small = shrink(cx, config, schedule)
        lines.append(f"- a smaller schedule that still breaks {cx['property']} ({len(small)} of "
                     f"{len(schedule)} moves), with {small_config}: " + ", ".join(map(str, small)))
    return "\n".join(lines)


# -- 2. the agent --------------------------------------------------------------------


def tla_definition(name: str) -> str:
    text = (HERE / "tla" / "LoyaltyPoints.tla").read_text()
    m = re.search(rf"((?:\\\*[^\n]*\n)*){name} ==.*?(?=\n\n|\n\\\*|\Z)", text, re.S)
    return m.group(0).strip() if m else name


def prompt(cx: dict[str, Any], cx_test: Path, target: Path, base: str, fact_text: str) -> str:
    run = HERE / "run_test.sh"
    return PROMPT.read_text().format(
        target=rel(target),
        allowed_modules="loyalty, store",
        max_runs=6,
        run_buggy=f"{rel(run)} code {rel(target)}    # the code now: must fail",
        run_correct=f"{rel(run)} {base} {rel(target)}    # the code before the change: must pass",
        prop_name=cx["property"],
        prop_tla=tla_definition(cx["property"]),
        prop_python=inspect.getsource(PROPERTIES[cx["property"]]),
        cx_test=cx_test.read_text(),
        facts=fact_text,
        loyalty_py=(PY / "loyalty.py").read_text(),
        store_py=(PY / "store.py").read_text(),
        environment=(HERE / "environment.md").read_text(),
    )


def ask(text: str, target: Path, model: str) -> dict[str, Any]:
    t = rel(target)
    proc = subprocess.run(
        ["claude", "-p", text, "--model", model, "--output-format", "json", "--no-session-persistence",
         "--json-schema", json.dumps(SCHEMA),
         "--allowedTools", "Read", "Glob", "Grep", f"Write({t})", f"Edit({t})",
         f"Bash({rel(HERE / 'run_test.sh')}:*)",
         "--disallowedTools", "WebFetch", "WebSearch", "Agent", "Task"],
        cwd=ROOT, capture_output=True, text=True,
    )
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"error": f"no JSON from claude (exit {proc.returncode}): {proc.stderr[-500:]}"}
    return {
        "answer": out.get("structured_output"),
        "is_error": out.get("is_error"),
        "turns": out.get("num_turns"),
        "cost_usd": out.get("total_cost_usd"),
        "denied": out.get("permission_denials"),
    }


# -- 3. gates ------------------------------------------------------------------------


def changed_files() -> set[str]:
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                         cwd=ROOT, capture_output=True, text=True).stdout
    return {line[3:] for line in out.splitlines()}


def verdict(code: str, test: Path) -> str:
    """The test on a version of the code ("code": as it is; or a git ref):
    fail (an AssertionError), error (anything else going wrong), pass, or skip."""
    xml = LOGS / "junit.xml"
    subprocess.run([str(HERE / "run_test.sh"), code, str(test), f"--junitxml={xml}"],
                   capture_output=True, text=True)
    if not xml.exists():
        return "error"
    cases = list(ET.parse(xml).getroot().iter("testcase"))
    xml.unlink()
    found = set()
    for c in cases:
        failure, error, skipped = c.find("failure"), c.find("error"), c.find("skipped")
        if error is not None:
            found.add("error")
        elif failure is not None:
            msg = failure.get("message", "")
            found.add("fail" if msg.startswith(("AssertionError", "assert")) else "error")
        elif skipped is not None:
            found.add("skip")
        else:
            found.add("pass")
    if not cases or "error" in found:
        return "error"
    return "fail" if "fail" in found else "pass" if "pass" in found else "skip"


def base_spec(base: str) -> Path:
    """The model as it was at the base, in a folder of its own (Eventarc
    resolves from lib/tla)."""
    d = HERE / "tla" / "generated" / "base"
    d.mkdir(parents=True, exist_ok=True)
    spec = d / "LoyaltyPoints.tla"
    spec.write_text(subprocess.run(["git", "show", f"{base}:Tasks/LoyaltyPoints/tla/LoyaltyPoints.tla"],
                                   cwd=ROOT, capture_output=True, text=True, check=True).stdout)
    return spec


def tlc_verdict(cx: dict[str, Any], spec: Path) -> str:
    """holds, violated or error: the property, with the counterexample's
    constants, in this version of the model. An invariant is checked as one
    (against Spec), a liveness property as a PROPERTY (against FairSpec).
    Constants this version does not mention are left out."""
    text = spec.read_text() + (ROOT / "lib" / "tla" / "Eventarc.tla").read_text()
    args = [f"{k}={tla_value(v)}" for k, v in cx["constants"].items() if re.search(rf"\b{k}\b", text)]
    out = subprocess.run([str(ROOT / "lib" / "tla" / "tlc.sh"), str(spec), cx.get("kind", "INVARIANT"),
                          cx["property"], *args], capture_output=True, text=True).stdout
    return "holds" if ": OK" in out else "violated" if ": VIOLATED" in out else "error"


def tla_value(v: Any) -> str:
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, str):
        return f'"{v}"'
    if isinstance(v, list):
        return "{" + ",".join(v) + "}"
    return str(v)


def gates(cx: dict[str, Any], cx_test: Path, target: Path, base: str) -> dict[str, Any]:
    g: dict[str, Any] = {}
    tree = ast.parse(target.read_text())
    mods = {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    mods |= {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    bad = sorted(m for m in mods if m in FORBIDDEN or m not in ALLOWED)
    g["imports"] = {"ok": not bad, "detail": f"not allowed: {bad}" if bad else sorted(mods)}

    now = verdict("code", target)
    g["reproduces"] = {"ok": now == "fail", "detail": f"on the code: {now}"}

    before = f"base {base[:12]}"
    table = {
        "code": {"harness test": verdict("code", cx_test), "this test": now, "TLC": "violated"},
        before: {"harness test": verdict(base, cx_test), "this test": verdict(base, target),
                 "TLC": tlc_verdict(cx, base_spec(base))},
    }
    problems = []
    for name, row in table.items():
        if row["this test"] == "error":
            problems.append(f"{name}: errors")
        if row["harness test"] == "fail" and row["this test"] != "fail":
            problems.append(f"{name}: the harness test fails, this one {row['this test']}s")
    tlc, mine = table[before]["TLC"], table[before]["this test"]
    if tlc == "holds" and mine != "pass":
        problems.append(f"{before}: TLC finds no violation, but this test {mine}s")
    if tlc != "holds":
        problems.append(f"{before}: TLC {'finds the violation there too' if tlc == 'violated' else 'cannot check it'}"
                        ", so nothing shows the test passes on correct code")
    g["agrees"] = {"ok": not problems, "detail": problems or "fails on the code, passes on the base", "table": table}

    runs = {"code": "code", before: base}
    unstable = [f"{name}: {got}" for name, ref in runs.items() for got in [verdict(ref, target) for _ in range(5)]
                if got != table[name]["this test"]]
    g["stable"] = {"ok": not unstable, "detail": unstable or "same verdicts over 5 more runs"}
    return g


# -- main ----------------------------------------------------------------------------


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("counterexamples", type=Path, nargs="*")
    p.add_argument("--base", default="HEAD", help="the code before the change: the test must pass there")
    p.add_argument("--model", default="sonnet")
    p.add_argument("--dry-run", action="store_true", help="print facts and the first prompt; no agent")
    args = p.parse_args()
    files = args.counterexamples or sorted((PY / "counterexamples").glob("test_*.json"))
    args.base = subprocess.run(["git", "rev-parse", args.base], cwd=ROOT, capture_output=True, text=True,
                               check=True).stdout.strip()  # a commit, not a name that moves
    LOGS.mkdir(parents=True, exist_ok=True)

    jobs = []
    for f in files:
        cx = json.loads(f.read_text())
        cx_test = f.with_suffix(".py")
        target = PY / "regressions" / f"{cx_test.stem}_conventional.py"
        target.unlink(missing_ok=True)
        fact_text = facts(cx)
        jobs.append((f, cx, cx_test, target, prompt(cx, cx_test, target, args.base, fact_text), fact_text))
        print(f"{cx_test.stem}: facts\n{fact_text}\n")

    if args.dry_run:
        print(jobs[0][4])
        return 0
    before = changed_files()
    with ThreadPoolExecutor(len(jobs) or 1) as pool:  # agents in parallel; gates one by one below
        answers = list(pool.map(lambda j: ask(j[4], j[3], args.model), jobs))
    stray = changed_files() - before - {rel(j[3]) for j in jobs}

    ok_all = True
    for (f, cx, cx_test, target, text, fact_text), ans in zip(jobs, answers):
        a = ans.get("answer") or {}
        log = {"counterexample": rel(f), "facts": fact_text, "agent": ans, "prompt": text}
        print(f"=== {cx_test.stem}: {a.get('decision', 'NO ANSWER')} "
              f"(${ans.get('cost_usd') or 0:.2f}, {ans.get('turns')} turns)")
        print(f"    technique: {a.get('technique')}\n    reason: {a.get('reason')}")
        if stray:
            print(f"    SCOPE: files changed outside the agents' targets: {sorted(stray)}")
            ok_all = False
        if a.get("decision") in ("unit", "integration"):
            if not target.exists():
                result = {"scope": {"ok": False, "detail": "decided to write a test but wrote none"}}
            else:
                result = {"scope": {"ok": not stray, "detail": "only its own file" if not stray else sorted(stray)}}
                result |= gates(cx, cx_test, target, args.base)
            accepted = all(r["ok"] for r in result.values())
            log["gates"], log["accepted"] = result, accepted
            for name, r in result.items():
                print(f"    {'ok  ' if r['ok'] else 'FAIL'} {name}: {r['detail']}")
            if "agrees" in result:
                for v, row in result["agrees"]["table"].items():
                    print(f"         {v:<20} harness test {row['harness test']:<5} this test "
                          f"{row['this test']:<5} TLC {row['TLC']}")
            if accepted:
                print(f"    ACCEPTED: {rel(target)}")
            else:
                ok_all = False
                if target.exists():
                    (LOGS / "rejected").mkdir(exist_ok=True)
                    shutil.move(target, LOGS / "rejected" / target.name)
                print("    REJECTED (moved to generated/conventional/rejected/)")
        elif target.exists():
            print("    FAIL scope: decided none but wrote a file")
            ok_all = False
        (LOGS / f"{cx_test.stem}.json").write_text(json.dumps(log, indent=1) + "\n")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
