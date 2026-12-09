#!/bin/sh
# Run one test file against a version of the code, from anywhere:
#   Tasks/LoyaltyPoints/run_test.sh <code> <test file> [pytest args]
# <code>: "code" for python/loyalty.py as it is, or a git ref (e.g. the base
# of a PR): its loyalty.py and store.py are put in a temporary folder and
# imported from there (LOYALTY_CODE, see python/regressions/conftest.py), so
# the working tree stays untouched. Used by conventional_test.py and its agent.
cd "$(dirname "$0")/../.." || exit 2
code=$1; file=$2; shift 2
if [ "$code" != code ]; then
  dir=$(mktemp -d) || exit 2
  trap 'rm -rf "$dir"' EXIT
  for f in loyalty.py store.py; do
    git show "$code:Tasks/LoyaltyPoints/python/$f" > "$dir/$f" || { echo "no $f at $code" >&2; exit 2; }
  done
  export LOYALTY_CODE="$dir"
fi
VIRTUAL_ENV= uv run --quiet python -m pytest -q -p no:cacheprovider "$file" "$@"
