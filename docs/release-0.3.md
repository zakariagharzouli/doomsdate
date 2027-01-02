# Doomsdate 0.3.0

## What a check establishes

A check runs each sample twice per revision. A first pass followed by a reproducible failure at a later
sample establishes a regression at that sample. The test might also fail elsewhere. The exact start and
duration of failure remain unknown. Use `scan` for Python interval analysis.

The default is 12 instants over ten years. Automatic plans include the start and a point near the
end of the requested horizon, then prioritize date hints, leap days, New Year and uncovered years.
If the budget allows, they also include nearby dates and month boundaries. The same plan runs on both
revisions. `range` records the start, last planned and last verified candidate samples and the automatic
horizon. Use `--at` for business deadlines, especially if a failure lasts only hours.

For JS and TS files, a small parser recognizes ISO dates, numeric Date constructors, Date.UTC and
simple comparisons of Date.now() with a timestamp, including fixed offsets. It uses Node’s date
semantics. The planner reads source as text and never evaluates project expressions. Comments,
examples and unrelated literals can produce extra candidates. Generated files and ignored directories
may hide dates. A file larger than 512 kB, more than 4 MB of source, a walk past 5,000 files, or
an untested direct hint prevents a clean automatic conclusion. Inspect `planner.hints`,
`source_truncated`, `omitted_hints` and `reasons`. A skipped adjacent probe alone does not block the run.

## Runners

Install this checkout with `python -m pip install .` on Linux with a C compiler and Python 3.11–3.13.
Install the project’s own dependencies separately. Only run trusted tests and Git references.

```sh
doomsdate check --against main -- python -m pytest -q
doomsdate check --adapter node -- node --test
doomsdate check --adapter jest -- node_modules/.bin/jest calendar.test.js
doomsdate check --adapter vitest -- node_modules/.bin/vitest calendar.test.mjs
doomsdate check --adapter junit -- java -jar junit.jar execute -cp . -c ClockTest
```

| Adapter | Evidence | Tested setup and limits |
| --- | --- | --- |
| pytest | Session clock, collection reports and test phases | Single process, project-relative paths. Rebuild saved 0.2.0 pytest baselines after upgrading. |
| node | Child-process clock and JUnit output | Built-in runner on Node 20, 22 and 24. Keep default child isolation. |
| jest | Setup hook in the test environment and JSON output | Jest 30 in band. The adapter supplies the reporter and setup hook. |
| vitest | Worker preload and JUnit output | Vitest 4 in forked workers. The adapter supplies worker options. |
| junit | JVM clock and XML per engine | JDK 21, JUnit Platform Console Standalone 1.11.4. Use compiled tests, the console JAR and `execute`. |

Custom reporters, wrappers, extra processes and test-specific fake clocks can interfere with the probes.
The hooks verify startup time. Network services and databases retain their own clocks. The adapters
do not establish that every later clock read was shifted. Non-Python runners require independent
dependencies and build outputs in each worktree. Only pytest checks Python import origins.

## Comparing Python revisions

`--against` runs the trusted reference first in a detached worktree. For pytest, Doomsdate places
that checkout's `src/` and root before installed code, checks collected file paths, and inspects
loaded project modules at session startup, after collection and at session end. A shared virtual
environment may supply pytest and dependencies. Imports from the wrong checkout or unverifiable
project imports lead to an inconclusive comparison. The check covers ordinary flat and `src/` Python
layouts. Dynamic unloading, custom loaders and application code run in a separate process can escape
module inspection. Run those configurations in isolated environments and compare saved reports.

Pytest events use their node IDs. A module that loads successfully at the start and fails to load at
a later sample is reported once with phase `collection`. Fixture errors have phase `setup` or
`teardown`. `--continue-on-collection-errors` lets other modules run. An already failing start,
unstable result, missing test or changing skip still prevents a clean verdict. Stable skips and
expected failures on every date and revision are listed separately in `skipped`. They supply no
passing evidence. A genuine budget or evidence failure still exits 3 even with Action input
`fail: "false"`, which only turns confirmed regressions into warnings.

## Reproducing the runner checks

Run `python -m pytest -q tests/test_check_regressions.py tests/test_release.py tests/test_vnext.py`
after installing `.[test]`. The four calendar failures in the Node fixture are synthetic. They cover
1 January and 14 July 2027, plus 29 February 2028 and 2032. The control must stay green.

For the additional runner checks, prepare a directory containing `junit.jar` (JUnit Platform
Console Standalone 1.11.4) and `node_modules` with Jest 30, Vitest 4, date-fns 4, dayjs 1 and Luxon 3.
Use Node 24 and JDK 21. Run `python bench/runtimes.py /path/to/that/directory`. This compiles a
temporary test class and exercises the three date libraries across leap and daylight-saving
transitions. The tests use deliberately constructed failures and controls. They do not measure
the frequency of date bugs in other projects.
