#!/usr/bin/env bash
# Step-by-step replay of the Wire experiments with TLC.
#
#   ./demo.sh          walk through steps 1..6, pausing between them
#   ./demo.sh 4        start at step 4
#   ./demo.sh 4 4      run only step 4
#
# Each step shows: the goal, the diff of the algorithm against the previous
# step, the TLC verdict with a condensed trace, and the lesson.

set -euo pipefail
cd "$(dirname "$0")"

JAR=../../../tla2tools.jar
STEPS=(step*_*.tla)
FROM=${1:-1}
TO=${2:-${#STEPS[@]}}
META=$(mktemp -d)
trap 'rm -rf "$META"' EXIT

B=$'\033[1m'; C=$'\033[36m'; Y=$'\033[33m'; D=$'\033[2m'; R=$'\033[0m'

# The PlusCal source only: from the algorithm header to its end.
algorithm() { sed -n '/--algorithm/,/end algorithm/p' "$1"; }

pause() { [[ -t 0 ]] && read -rp "${D}  [enter] $1${R}" _ || true; }

for ((i = FROM; i <= TO; i++)); do
  spec=${STEPS[i-1]}
  name=${spec%.tla}
  goal=$(sed -n 's/^\\\* GOAL: *//p' "$spec")
  lesson=$(sed -n 's/^\\\* LESSON: *//p' "$spec")

  clear 2>/dev/null || true
  echo "${B}${C}━━━ Step $i of ${#STEPS[@]}: ${name#step*_} ━━━${R}"
  echo
  echo "${B}$goal${R}"
  echo
  if ((i > 1)); then
    echo "${D}What changed since step $((i-1)):${R}"
    diff -u <(algorithm "${STEPS[i-2]}") <(algorithm "$spec") \
      | tail -n +3 | grep -v '^@@' \
      | awk '/^\+/ {print "\033[32m" $0 "\033[0m"; next} /^-/ {print "\033[31m" $0 "\033[0m"; next} {print}' || true
  else
    algorithm "$spec"
  fi
  echo
  echo "${D}Checking: $(grep INVARIANT "$name.cfg" | awk '{print $2}' | paste -sd, - | sed 's/,/, /g')${R}"
  pause "run TLC"

  java -cp "$JAR" pcal.trans "$spec" > /dev/null && rm -f "$name.old"
  java -XX:+UseParallelGC -jar "$JAR" -metadir "$META/$name" -config "$name.cfg" "$spec" 2>&1 \
    | python3 -I trace.py || true
  echo
  echo "${Y}${B}Lesson:${R}${Y} $lesson${R}"
  echo
  ((i < TO)) && pause "next step"
done
