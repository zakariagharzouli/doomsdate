#!/bin/bash
set -eu
folder=$(mktemp -d "${RUNNER_TEMP:-/tmp}/doomsdate.XXXXXX")
args=("$DD_MODE" --no-credit --years "$DOOMSDATE_ACTION_YEARS" --json "$folder/report.json")
case "$DD_MODE" in
    scan) args+=(--max-runs "$DOOMSDATE_ACTION_MAX_RUNS") ;;
    check) args+=(--adapter "$DD_ADAPTER") ;;
    *) exit 2 ;;
esac
[ -z "$DD_FROM" ] || args+=(--from "$DD_FROM")
[ -z "$DD_AGAINST" ] || args+=(--against "$DD_AGAINST")
[ -z "$DD_MAX_LAUNCHES" ] || args+=(--max-launches "$DD_MAX_LAUNCHES")
[ -z "$DD_BUDGET_SECONDS" ] || args+=(--budget-seconds "$DD_BUDGET_SECONDS")
python -c 'import os, shlex, sys
for arg in shlex.split(os.environ["DOOMSDATE_ACTION_COMMAND"]):
    sys.stdout.buffer.write(os.fsencode(arg) + bytes(1))' > "$folder/argv"
mapfile -d '' -t command < "$folder/argv"
if [ "${#command[@]}" = 0 ] && [ "$DD_MODE" = scan ]; then command=(python -m pytest); fi
status=0
python -m doomsdate "${args[@]}" -- "${command[@]}" > "$folder/report.txt" || status=$?
cat "$folder/report.txt"
case "$status" in
    0) verdict=clean ;;
    1) verdict=regression ;;
    3) verdict=inconclusive ;;
    *) verdict=error ;;
esac
echo "verdict=$verdict" >> "$GITHUB_OUTPUT"
if [ -f "$folder/report.json" ]; then
    echo "report=$folder/report.json" >> "$GITHUB_OUTPUT"
    { echo "### doomsdate"; echo; echo '~~~~text'; head -c 900000 "$folder/report.txt"; echo; echo '~~~~'
      if [ "${DOOMSDATE_ACTION_CREDIT:-true}" != false ]; then
          echo; echo "Scanned with [doomsdate](https://residual-labs.fr/en/doomsdate), a free tool by [Residual Labs](https://residual-labs.fr)."
      fi; } >> "$GITHUB_STEP_SUMMARY"
    if [ "$status" -eq 1 ]; then
        echo "will-fail=true" >> "$GITHUB_OUTPUT"
        echo "::warning title=doomsdate::Confirmed temporal regression"
        [ "$DOOMSDATE_ACTION_FAIL" != false ] || status=0
    elif [ "$status" -eq 0 ]; then
        echo "will-fail=false" >> "$GITHUB_OUTPUT"
    fi
fi
exit "$status"
