"""Run TLC on every demo step and bake the real results into the app.

    python3 -I Tasks/Wire/demo/app/export.py

Reads ../stepN_*.tla, writes traces.json and break-the-bank.html (template.html
with the JSON inlined). Re-run after editing any step file.
"""

import importlib.util
import json
import re
import subprocess
import tempfile
from pathlib import Path

APP = Path(__file__).resolve().parent
DEMO = APP.parent
JAR = DEMO.parents[2] / "tla2tools.jar"

# ../trace.py, loaded by path: the name clashes with the stdlib `trace` module.
_spec = importlib.util.spec_from_file_location("demo_trace", DEMO / "trace.py")
_trace = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_trace)
parse = _trace.parse


def num(pattern: str, text: str) -> int | None:
    m = re.search(pattern, text)
    return int(m.group(1)) if m else None


def run_step(spec: Path, meta: Path) -> dict:
    name = spec.stem
    subprocess.run(["java", "-cp", str(JAR), "pcal.trans", spec.name], cwd=DEMO, check=True, capture_output=True)
    (DEMO / f"{name}.old").unlink(missing_ok=True)
    out = subprocess.run(
        ["java", "-XX:+UseParallelGC", "-jar", str(JAR), "-metadir", str(meta / name),
         "-config", f"{name}.cfg", spec.name],
        cwd=DEMO, capture_output=True, text=True,
    ).stdout
    verdict, states = parse(out)
    violated = re.search(r"Invariant (\w+) is violated", out)
    src = spec.read_text()
    return {
        "name": name,
        "invariants": re.findall(r"INVARIANT (\w+)", (DEMO / f"{name}.cfg").read_text()),
        "violated": violated.group(1) if violated else None,
        "generated": num(r"(\d+) states generated", out),
        "distinct": num(r"(\d+) distinct states found", out),
        "depth": num(r"depth of the complete state graph search is (\d+)", out),
        "trace": [{"action": a, **v} for a, v in states],
        "algorithm": re.search(r"\(\* --algorithm.*?end algorithm; \*\)", src, re.S).group(0),
    }


def main() -> None:
    with tempfile.TemporaryDirectory() as meta:
        steps = [run_step(s, Path(meta)) for s in sorted(DEMO.glob("step*_*.tla"))]
    for s in steps:
        print(f"{s['name']:<24} {s['violated'] or 'pass':<20} {s['distinct']:>9,} distinct states")
    data = json.dumps(steps, indent=1)
    (APP / "traces.json").write_text(data + "\n")
    html = (APP / "template.html").read_text().replace("/*__TLC_DATA__*/null", data)
    (APP / "break-the-bank.html").write_text(html)


if __name__ == "__main__":
    main()
