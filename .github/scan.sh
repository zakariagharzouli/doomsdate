#!/bin/bash
# What action.yml runs: a scan, its report in the summary of the job, and the outputs.
# Exit status: that of `doomsdate scan`, except that 1 (a test will fail) becomes 0 when `fail` is false.
set -u
folder=$(mktemp -d "${RUNNER_TEMP:-/tmp}/doomsdate.XXXXXX")
eval "command=($DOOMSDATE_ACTION_COMMAND)" || exit 2   # quotes work as in a shell
python -m doomsdate scan --years "$DOOMSDATE_ACTION_YEARS" --max-runs "$DOOMSDATE_ACTION_MAX_RUNS" \
    --json "$folder/report.json" -- "${command[@]}" > "$folder/report.txt"
status=$?
cat "$folder/report.txt"
if [ "$status" -le 1 ]; then
    { echo "### doomsdate"; echo; echo '````text'; head -c 900000 "$folder/report.txt"; echo; echo '````'; } >> "$GITHUB_STEP_SUMMARY"
    echo "report=$folder/report.json" >> "$GITHUB_OUTPUT"
    if [ "$status" -eq 1 ]; then
        echo "will-fail=true" >> "$GITHUB_OUTPUT"
        echo "::warning title=doomsdate::$(grep -m 1 . "$folder/report.txt")"
        [ "$DOOMSDATE_ACTION_FAIL" = false ] && status=0
    else
        echo "will-fail=false" >> "$GITHUB_OUTPUT"
    fi
fi
exit "$status"
