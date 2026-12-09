#!/bin/sh
# Trace validation for LoyaltyPoints: does the model still follow the code?
# Samples runs of the real code (python/loyalty.py) with Hypothesis, then
# checks that LoyaltyPoints.tla can follow every one.
#   Tasks/LoyaltyPoints/check_traces.sh [-n N] [--seed S] [--set K=V]
# --set overrides a model constant. Exits 1 if the model rejects any run.
set -e
cd "$(dirname "$0")"
gen=""; check=""
while [ $# -gt 0 ]; do
  case "$1" in
    -n|--seed) gen="$gen $1 $2"; shift 2 ;;
    --set) check="$check --set $2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
VIRTUAL_ENV= uv run python/gen_traces.py --show 0 $gen
echo
python3 ../../lib/tla/check_traces.py tla/LoyaltyPointsTrace.tla python/generated/traces $check
