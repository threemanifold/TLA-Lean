#!/bin/sh
# Check one property of one spec under one constant assignment.
#   lib/tla/tlc.sh <path/Spec.tla> <INVARIANT|PROPERTY> <Name> Const=Value ...
#
# Every CONSTANT of the spec must be given; callers keep their own defaults.
# INVARIANTs are checked against Spec, PROPERTYs against FairSpec, and
# TypeOK is always checked too. Modules in lib/tla (Eventarc, ...) resolve
# from any spec directory. TLC reports deadlock: specs add a terminating step.
#
# TLC_WORKERS=1 gives shortest counterexamples (several workers may not).
# Writes generated/<tag>.cfg and .out next to the spec.
# Prints one line, "<tag>: OK | VIOLATED | ERROR ...", and exits 0, 1 or 2.
set -e
lib=$(cd "$(dirname "$0")" && pwd)
jar=$lib/../../tla2tools.jar
spec_path=$1; kind=$2; name=$3; shift 3
cd "$(dirname "$spec_path")"
module=$(basename "$spec_path" .tla)
mkdir -p generated

# A constant given twice keeps its last value, so callers can pass
# "defaults overrides" in one list.
pairs=$(printf '%s\n' "$@" | awk '{
  i = index($0, "="); k = substr($0, 1, i - 1)
  if (!(k in v)) order[++n] = k
  v[k] = substr($0, i + 1)
} END { for (j = 1; j <= n; j++) print order[j] "=" v[order[j]] }')
tag=${module}_${name}_$(echo "$pairs" | tr -cd 'A-Za-z0-9')
consts=$(echo "$pairs" | sed 's/^\([^=]*\)=\(.*\)$/  \1 = \2/')
spec=Spec; [ "$kind" = PROPERTY ] && spec=FairSpec

cfg=generated/$tag.cfg
out=generated/$tag.out
cat > "$cfg" <<CFG
SPECIFICATION $spec
CONSTANTS
$consts
INVARIANT TypeOK
$kind $name
CFG

java -XX:+UseParallelGC -DTLA-Library="$lib" -cp "$jar" tlc2.TLC -workers "${TLC_WORKERS:-auto}" \
  -metadir "generated/states/$tag" -config "$cfg" "$module.tla" > "$out" 2>&1 || true

if grep -q "No error has been found" "$out"; then
  echo "$tag: OK  ($(grep -o '[0-9]* distinct states found' "$out"))"
elif grep -q "is violated\|Temporal properties were violated\|Deadlock reached" "$out"; then
  echo "$tag: VIOLATED  ($(grep -c '^State [0-9]*:' "$out") states in trace) -> $(dirname "$spec_path")/$out"
  exit 1
else
  echo "$tag: ERROR -> $(dirname "$spec_path")/$out"
  exit 2
fi
