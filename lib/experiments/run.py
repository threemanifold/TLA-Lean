"""Run a task's pipeline on recorded PRs, each in a fresh copy of the repo, and grade it.

    uv run lib/experiments/run.py TASK [PR ...] [--all] [--runs N] [--jobs N]
                                  [--base REF] [--dirty] [--keep] [-- PIPELINE ARGS]
    uv run lib/experiments/run.py TASK --list | --check

A task opts in with Tasks/<TASK>/experiments/:

  task.toml        command = [...]  how to run the task's pipeline, from the
                                    repo root. Placeholders: {base} (the
                                    commit before the PR), {report} (where
                                    the pipeline writes its JSON report).
                   collect = [...]  optional: globs of ignored files worth
                                    keeping (logs), relative to the repo root
                   keep = [...]     optional: tracked files whose final
                                    version is kept whole (the model), not
                                    only in changes.diff
  prs/<PR>/pr.patch     the change, as `git diff` prints it
  prs/<PR>/expect.toml  base = "<git ref>", description = "...", and
                        [expect] / [expect.<section>]: what a correct run
                        reports (see grade())

For each run: a git worktree at the PR's base in a temporary folder, the patch
applied and committed, the pipeline run there. Your working tree and branch
are never touched. Kept in Tasks/<TASK>/experiments/results/<PR>/<stamp>/:
  meta.json     base commit, patch hash, command, exit code, timing
  log.txt       the pipeline's output
  report.json   the pipeline's report
  grade.json    each expectation, met or not
  changes.diff  what the pipeline changed (the model update, ...)
  files/        the files it created, the `collect` globs, the `keep` files

--base REF   run every PR on REF instead of its own base (e.g. HEAD, to try a
             newer pipeline on the same PRs)
--dirty      add your uncommitted changes (and untracked files) to the base:
             try a pipeline change before committing it
--keep       leave the worktree (its path is printed)
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IDENTITY = ["-c", "user.name=experiment", "-c", "user.email=experiment@localhost", "-c", "commit.gpgsign=false"]


def git(*args: str, cwd: Path = ROOT, check: bool = True, input: str | None = None) -> str:
    r = subprocess.run(["git", *IDENTITY, *args], cwd=cwd, capture_output=True, text=True, input=input)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


# -- a task and its PRs ------------------------------------------------------------------


class Task:
    def __init__(self, name: str):
        self.name = name
        self.dir = ROOT / "Tasks" / name / "experiments"
        if not (self.dir / "task.toml").exists():
            sys.exit(f"no {self.dir.relative_to(ROOT)}/task.toml: {name} has no experiments")
        self.config = tomllib.loads((self.dir / "task.toml").read_text())
        self.results = self.dir / "results"

    def prs(self) -> list[str]:
        return sorted(p.name for p in (self.dir / "prs").iterdir() if (p / "pr.patch").exists())

    def pr(self, name: str) -> dict:
        d = self.dir / "prs" / name
        if not (d / "pr.patch").exists():
            sys.exit(f"no PR {name} in {self.dir.relative_to(ROOT)}/prs (have: {', '.join(self.prs())})")
        return {"name": name, "patch": d / "pr.patch", **tomllib.loads((d / "expect.toml").read_text())}


# -- one run ---------------------------------------------------------------------------


def run_one(task: Task, pr: dict, run: int, args: argparse.Namespace, stamp: str) -> dict:
    base = args.base or pr["base"]
    base_sha = git("rev-parse", f"{base}^{{commit}}").strip()
    out = task.results / pr["name"] / (stamp + (f"-r{run}" if args.runs > 1 else ""))
    out.mkdir(parents=True)
    tree = Path(tempfile.mkdtemp(prefix=f"exp-{pr['name']}-"))
    meta = {"task": task.name, "pr": pr["name"], "run": run, "base": base, "base_sha": base_sha,
            "dirty": args.dirty, "patch_sha1": hashlib.sha1(pr["patch"].read_bytes()).hexdigest()[:12]}
    try:
        git("worktree", "add", "--detach", "--quiet", str(tree), base_sha)
        if args.dirty:
            overlay_working_tree(tree)
        before_pr = git("rev-parse", "HEAD", cwd=tree).strip()
        git("apply", "--index", str(pr["patch"]), cwd=tree)
        git("commit", "--quiet", "--no-verify", "-m", f"PR: {pr['name']}", cwd=tree)
        report = out / "report.json"
        cmd = [c.format(base=before_pr, report=report) for c in task.config["command"]] + args.pipeline_args
        meta["command"] = cmd
        env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
        t0 = time.time()
        with open(out / "log.txt", "w") as log:
            proc = subprocess.run(cmd, cwd=tree, stdout=log, stderr=subprocess.STDOUT, text=True, env=env)
        meta |= {"exit": proc.returncode, "seconds": round(time.time() - t0)}
        collect(task, tree, out)
        rep = json.loads(report.read_text()) if report.exists() else {}
        grades = grade(pr.get("expect", {}), rep)
        (out / "grade.json").write_text(json.dumps(grades, indent=1) + "\n")
    except Exception as e:  # a broken run is a result too
        meta["error"] = str(e)
        rep, grades = {}, []
    finally:
        (out / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
        if args.keep:
            print(f"   kept: {tree}")
        else:
            git("worktree", "remove", "--force", str(tree), check=False)
            shutil.rmtree(tree, ignore_errors=True)
    return {"meta": meta, "report": rep, "grades": grades, "out": out}


def overlay_working_tree(tree: Path) -> None:
    """Your uncommitted changes and untracked files, committed on top of the base."""
    diff = git("diff", "HEAD", "--binary")
    if diff:
        git("apply", "--index", "-", cwd=tree, input=diff)
    for f in git("ls-files", "--others", "--exclude-standard").splitlines():
        (tree / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, tree / f)
        git("add", f, cwd=tree)
    git("commit", "--quiet", "--no-verify", "--allow-empty", "-m", "working tree", cwd=tree)


def collect(task: Task, tree: Path, out: Path) -> None:
    (out / "changes.diff").write_text(git("diff", "HEAD", cwd=tree))
    new = git("ls-files", "--others", "--exclude-standard", cwd=tree).splitlines()
    ignored = git("ls-files", "--others", "--ignored", "--exclude-standard", cwd=tree).splitlines()
    new += [f for f in ignored if any(fnmatch.fnmatch(f, g) for g in task.config.get("collect", []))]
    new += [f for f in task.config.get("keep", []) if (tree / f).exists()]
    for f in new:
        dest = out / "files" / f
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tree / f, dest)


# -- grading ---------------------------------------------------------------------------


def grade(expect: dict, report: dict, prefix: str = "") -> list[dict]:
    """Each expectation against the report. A key names a field of the report's section:

        key = value              equal
        min_key / max_key = n    at least / at most
        key_includes = [...]     the field (a list) contains each of these
        key_contains = "text"    the field (a string, or a list of strings) contains the text
    """
    grades = []
    section = report if isinstance(report, dict) else {}
    for key, want in expect.items():
        name = prefix + key
        if isinstance(want, dict):
            grades += grade(want, section.get(key, {}), name + ".")
            continue
        for op, field in (("min", key[4:] if key.startswith("min_") else None),
                          ("max", key[4:] if key.startswith("max_") else None),
                          ("includes", key[:-9] if key.endswith("_includes") else None),
                          ("contains", key[:-9] if key.endswith("_contains") else None),
                          ("equals", key)):
            if field:
                break
        got = section.get(field)
        if got is None:
            ok = False
        elif op == "min":
            ok = got >= want
        elif op == "max":
            ok = got <= want
        elif op == "includes":
            ok = all(w in got for w in want)
        elif op == "contains":
            ok = want in got if isinstance(got, str) else any(want in g for g in got)
        else:
            ok = got == want
        grades.append({"expect": name, "want": want, "got": got, "ok": ok})
    return grades


# -- the command -----------------------------------------------------------------------


def summarize(results: list[dict], path: Path) -> None:
    sections = sorted({g["expect"].split(".")[0] for r in results for g in r["grades"] if "." in g["expect"]})
    header = ["PR", "run", *sections, "other", "cost $", "time s"]
    rows = []
    for r in results:
        m, gs = r["meta"], r["grades"]
        def mark(ok: list[bool]) -> str:
            return "-" if not ok else ("ok" if all(ok) else f"FAIL {ok.count(False)}/{len(ok)}")
        cells = [mark([g["ok"] for g in gs if g["expect"].startswith(s + ".")]) for s in sections]
        other = mark([g["ok"] for g in gs if "." not in g["expect"]])
        if "error" in m:
            cells, other = ["-"] * len(sections), "ERROR"
        rows.append([m["pr"], str(m["run"]), *cells, other, f"{r['report'].get('cost_usd', 0):.2f}",
                     str(m.get("seconds", "-"))])
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    failed = [(r["meta"]["pr"], r["meta"]["run"], g) for r in results for g in r["grades"] if not g["ok"]]
    if failed:
        lines += ["", "Unmet:"] + [f"- {pr} r{run}: {g['expect']}: want {g['want']!r}, got {g['got']!r}"
                                    for pr, run, g in failed]
    lines += [f"- {r['meta']['pr']} r{r['meta']['run']}: ERROR {r['meta']['error']}" for r in results
              if "error" in r["meta"]]
    text = "\n".join(lines) + "\n"
    path.write_text(text)
    print("\n" + text + f"\n(results in {path.parent.relative_to(ROOT)})")


def check_patches(task: Task) -> int:
    bad = 0
    for name in task.prs():
        pr = task.pr(name)
        tree = Path(tempfile.mkdtemp(prefix="exp-check-"))
        try:
            git("worktree", "add", "--detach", "--quiet", str(tree), pr["base"])
            r = subprocess.run(["git", "apply", "--check", str(pr["patch"])], cwd=tree, capture_output=True, text=True)
            print(f"{'ok  ' if not r.returncode else 'FAIL'} {name} on {pr['base']} {r.stderr.strip()}")
            bad += bool(r.returncode)
        finally:
            git("worktree", "remove", "--force", str(tree), check=False)
    return 1 if bad else 0


def main() -> int:
    argv = sys.argv[1:]
    pipeline_args = argv[argv.index("--") + 1:] if "--" in argv else []
    argv = argv[:argv.index("--")] if "--" in argv else argv
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("task")
    p.add_argument("prs", nargs="*")
    p.add_argument("--all", action="store_true")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--jobs", type=int, default=1, help="runs in parallel")
    p.add_argument("--base", help="run on this ref instead of each PR's base")
    p.add_argument("--dirty", action="store_true", help="add your uncommitted changes to the base")
    p.add_argument("--keep", action="store_true", help="keep the worktrees")
    p.add_argument("--list", action="store_true")
    p.add_argument("--check", action="store_true", help="check that every patch applies to its base")
    args = p.parse_args(argv)
    args.pipeline_args = pipeline_args
    task = Task(args.task)

    if args.list:
        for name in task.prs():
            pr = task.pr(name)
            print(f"{name:<20} on {pr['base']}: {pr.get('description', '')}")
        return 0
    if args.check:
        return check_patches(task)
    names = task.prs() if args.all else args.prs
    if not names:
        p.error("name PRs, or --all")
    prs = [task.pr(n) for n in names]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    jobs = [(pr, run) for pr in prs for run in range(1, args.runs + 1)]
    print(f"{len(jobs)} run(s) of {task.name}: {', '.join(names)}" + (f" -- {' '.join(pipeline_args)}" if pipeline_args else ""))

    def go(job: tuple[dict, int]) -> dict:
        pr, run = job
        r = run_one(task, pr, run, args, stamp)
        gs = r["grades"]
        verdict = "ERROR" if "error" in r["meta"] else f"{sum(g['ok'] for g in gs)}/{len(gs)} expectations met"
        print(f"   {pr['name']} r{run}: {verdict} ({r['meta'].get('seconds', '-')}s) -> {r['out'].relative_to(ROOT)}")
        return r

    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(go, jobs))
    task.results.mkdir(parents=True, exist_ok=True)
    summarize(results, task.results / f"summary-{stamp}.md")
    return 0 if all(g["ok"] for r in results for g in r["grades"]) and all("error" not in r["meta"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
