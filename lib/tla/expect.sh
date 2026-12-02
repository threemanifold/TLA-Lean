#!/bin/sh
# Check a spec against a file of expected results.
#   lib/tla/expect.sh <path/Spec.tla> <path/file.expect>
#
# File format, one entry per line, # starts a comment:
#   defaults Const=Value ...                      constants for the lines below
#   OK|VIOLATED INVARIANT|PROPERTY Name [Const=Value ...]   overrides follow defaults
#   bind Const path/file.py VAR      Const = the string VAR is set to in the
#                                    code (path relative to the .expect file),
#                                    so the model checks what the code runs
#
# A line whose result differs from its expectation fails the run. For an
# unexpected violation the counterexample is printed, one line per step.
# Exits 0 if every line matched, 1 otherwise.
# If $RESULTS names a file, a row per check is appended to it (see ci.sh).
lib=$(cd "$(dirname "$0")" && pwd)
spec=$1; file=$2
defaults=""; binds=""; fail=0
while read -r expect kind name rest; do
  case "$expect" in ''|\#*) continue ;; esac
  rest=${rest%%#*}
  if [ "$expect" = defaults ]; then defaults="$kind $name $rest"; continue; fi
  if [ "$expect" = bind ]; then
    src="$(dirname "$file")/$name"; var=$(echo $rest)
    val=$(sed -n "s/^$var *= *[\"']\([^\"']*\)[\"'].*/\1/p" "$src" | head -1)
    if [ -z "$val" ]; then echo "ERROR  bind $kind: no string $var = \"...\" in $src"; exit 1; fi
    echo "bind  $kind = \"$val\"  (from $var in $src)"
    binds="$binds $kind=\"$val\""; continue
  fi
  defaults_now="$defaults$binds"
  line=$("$lib/tlc.sh" "$spec" "$kind" "$name" $defaults_now $rest)
  if [ -n "$RESULTS" ]; then  # for report.py: one tab-separated row per check
    got=${line#*: }; got=${got%% *}
    case "$line" in *" -> "*) out=${line##*-> } ;; *) out="" ;; esac
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$spec" "$kind" "$name" \
      "$(echo $rest)" "$(echo $defaults_now)" "$expect" "$got" "$out" >> "$RESULTS"
  fi
  case "$line" in
    *": $expect "*) echo "pass  $expect  $name $rest" ;;
    *)
      echo "FAIL  expected $expect  $name $rest"
      echo "      got: ${line#*: }"
      out=${line##*-> }
      case "$line" in *": VIOLATED "*) python3 "$lib/trace.py" "$out" | sed 's/^/      /' ;; esac
      fail=1 ;;
  esac
done < "$file"
exit $fail
