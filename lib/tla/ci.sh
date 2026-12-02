#!/bin/sh
# Run every TLA+ check in the repo against its expectations, then report.
#   lib/tla/ci.sh            from anywhere; used by .github/workflows/tla.yml
#
# Checks: the Eventarc library's own tests, then every Tasks/*/tla/<Spec>.expect
# against the <Spec>.tla next to it. Exits 1 if any result differs from its
# expectation; known violations (expected VIOLATED) do not fail the run.
cd "$(dirname "$0")/../.."
RESULTS=$(mktemp); export RESULTS
lib/tla/expect.sh lib/tla/EventarcTest.tla lib/tla/EventarcTest.expect
for expect in Tasks/*/tla/*.expect; do
  [ -e "$expect" ] || continue
  echo "== ${expect%.expect}.tla"
  lib/tla/expect.sh "${expect%.expect}.tla" "$expect"
done
python3 lib/tla/report.py "$RESULTS"
