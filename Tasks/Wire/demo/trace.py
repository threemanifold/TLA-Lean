"""Condense TLC output for wire specs into a one-line-per-state table.

Usage: python3 trace.py < tlc_output.txt
"""

import re
import sys

BOLD, RED, GREEN, DIM, RESET = (
    ("\033[1m", "\033[31m", "\033[32m", "\033[2m", "\033[0m") if sys.stdout.isatty() else ("",) * 5
)


def parse_value(s: str):
    s = s.strip()
    if s.startswith("["):  # record: [alice |-> 1, bob |-> 1]
        return {k: int(v) for k, v in re.findall(r"(\w+) \|-> (-?\d+)", s)}
    if s.startswith("<<"):  # tuple: <<"Check", "Check">> or <<1, 2>>
        return [x.strip().strip('"') for x in s[2:-2].split(",")]
    return s


def parse(text: str):
    """Return (verdict line, list of (action, vars)) from TLC output."""
    verdict = next((l for l in text.splitlines() if "violated" in l or "No error" in l), "no verdict")
    states = []
    for block in re.split(r"\n(?=State \d+: )", text):
        m = re.match(r"State \d+: <(\w+)", block)
        if not m:
            continue
        action = m.group(1)
        vars_ = dict(re.findall(r"/\\ (\w+) = (.+)", block))
        states.append((action, {k: parse_value(v) for k, v in vars_.items()}))
    return verdict, states


def fmt_acct(acct: dict) -> str:
    parts = []
    for p, v in acct.items():
        txt = f"{p}={v}"
        parts.append(f"{RED}{BOLD}{txt}{RESET}" if v < 0 else txt)
    return "  ".join(parts)


def main() -> None:
    verdict, states = parse(sys.stdin.read())
    if "No error" in verdict:
        print(f"{GREEN}{BOLD}✔ {verdict}{RESET}")
        return
    print(f"{RED}{BOLD}✘ {verdict}{RESET}\n")
    if not states:
        return

    first = states[0][1]
    for i, (src, dst, amt) in enumerate(zip(first["from"], first["to"], first["amnt"]), 1):
        print(f"  transfer {i}: {src} → {dst}, amount {amt}")
    print()

    has_total = "total_0" in first
    head = f"  {'#':<3}{'who ran':<12}{'action':<28}{'acct':<22}"
    head += f"{'total':<8}" if has_total else ""
    print(f"{DIM}{head}{'pc (next label per transfer)'}{RESET}")

    prev_pc = None
    for n, (action, v) in enumerate(states, 1):
        pc = v["pc"]
        who = "" if prev_pc is None else ", ".join(
            f"transfer {i + 1}" for i, (a, b) in enumerate(zip(prev_pc, pc)) if a != b
        )
        label = "(start)" if n == 1 else action
        total = sum(v["acct"].values())
        acct = fmt_acct(v["acct"])
        pad = 22 + (len(acct) - len(re.sub(r"\033\[\d+m", "", acct)))
        line = f"  {n:<3}{who:<12}{label:<28}{acct:<{pad}}"
        if has_total:
            t = f"{total}" if total == int(v["total_0"]) else f"{RED}{BOLD}{total}{RESET}"
            line += f"{t:<{8 + len(t) - len(str(total))}}"
        print(line + ", ".join(pc))
        prev_pc = pc
    if has_total:
        print(f"\n  {DIM}total at start: {first['total_0']}{RESET}")


if __name__ == "__main__":
    main()
