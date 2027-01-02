# Temporal regression checks in 0.3.0

See [runner examples and limits](release-0.3.md) for all five adapters.

Use Linux with a C compiler and Python 3.11–3.13. Install with
`python -m pip install .`. Run only trusted source and test commands.
The scanner changes the clock in child processes. It does not sandbox tests,
reset a database, virtualize external services or prevent side effects.

## Pick the evidence you need

- `doomsdate scan -- python -m pytest` uses Python instrumentation to predict
  changes. It retains the solver, repeated confirmation and sampling fallback.
- `doomsdate check --adapter node -- node --test` uses the experimental Node
  adapter. It checks calendar samples twice, including the initial date.
  Node 20, 22 and 24 were tested with default process isolation. The runner must support file attributes in JUnit,
  a reporter destination and NODE_TEST_CONTEXT in child processes.
- `doomsdate check -- python -m pytest` uses the same sampling protocol
  with pytest. It does not invoke the Python solver.

```sh
TZ=UTC doomsdate check --adapter node --from 2027-01-01 --years 3 \
    --json candidate.json -- node --test
TZ=UTC doomsdate check --adapter node --from 2027-01-01 \
    --against main --max-launches 48 --budget-seconds 180
TZ=UTC doomsdate check --adapter node --baseline candidate.json --json later.json
doomsdate diff candidate.json later.json
```

With a saved baseline, omit --from and --at to reuse its exact dates. Supply
the same command, adapter and timezone. A new plan must be identical to the
reference. Saved reports are trusted artifacts. Use matching environments.
The runtime string comes from the executable's --version and does not
identify all installed packages. A standalone diff consumes two check
artifacts, in base then candidate order. Python scan reports use a different
schema and are rejected.

By default the plan uses up to 12 dates from the local calendar, including
the starting instant and a sample near the end of the horizon. Use --samples to change that count or repeat --at
to supply all future instants explicitly. Examples include leap days and
month changes. Sampling may miss failures between probes. A check finding
is a point observation and always carries exact=false. All failing points
are retained, including later failures in the same test. No interval of
continuous failure is inferred from separate samples.

```sh
TZ=UTC doomsdate check --adapter node --from 2028-02-28T12:00 \
  --at 2028-02-29T12:00 --at 2028-03-01T12:00 -- node --test
```

## Decision rules

A candidate must pass at the start and fail on both attempts at a future
instant. Without a reference that is confirmed. With a reference that also
passes at the start, a pass there at the future instant makes the failure
new. A failure there is known. Stable IDs use adapter, test identity and
instant. Relative file, suite, class and case names distinguish tests.
Renames require a new reference. Ambiguous identities, absent XML and
runner/exit discrepancies invalidate a run.

The preload hook checks Date.now and new Date at Node worker startup.
The pytest plugin checks time.time_ns at session start. Later test-local
fake timers, extra processes and external clocks are outside these probes.
Pytest reports test and collection events directly. Other adapters control their reporters. Avoid custom reporters,
parallel pytest workers and test wrappers. Use project-relative test paths.

- 0 means no confirmed regression in the checked scenarios.
- 1 means at least one confirmed regression, even if other scenarios are
  inconclusive. Inspect reasons for these gaps.
- 2 means invocation error, incompatible reports or a setup failure.
- 3 means inconclusive evidence, including missing tests, unstable results,
  changing skips or exhausted budgets without a confirmed regression.
  Tests skipped at all instants on both revisions appear in skipped and do not block the run.
  For scan, a budget interruption always returns 3 and preserves partial data.

--against creates a detached temporary Git worktree for a local commit,
runs the same command there first, then checks the current files, including
uncommitted edits. Dependencies must already be available to both trees.
For pytest, checkout paths take priority and imported project modules are checked.
No dependency installation or fetching occurs. The process budget counts
test runner invocations across both trees and retries. The wall deadline
is checked at launch and enforced while waiting for each test process.
Git operations, compilation, version queries, solver work and final
serialization can take additional time. The solver also checks monotonic
deadlines during interval calculations and retains only verified intervals. --max-runs remains the weighted
exploration target of the Python solver.

## Python report changes

The legacy exact flag describes the calculated change under the solver's
tolerance. Use boundary_proven for touching launch intervals and
resolution_us for their gap. A prediction can be confirmed on either side
without proving the exact launch time. Only confirmed passed-to-failed
transitions enter will_fail. An unverified prediction is listed separately.
The full-period count requires an empty complement. largest_gap_us includes
even subsecond gaps. windows lists disjoint half-open computed failing
test-start intervals in the requested horizon. These are model outputs,
not independent confirmations of each episode. sampled_failures lists
failed sweep probes. The change summary retains the first episode per test.

## GitHub Action

```yaml
- uses: actions/checkout@v4
  with:
    fetch-depth: 0
- uses: actions/setup-node@v4
  with:
    node-version: 24
- uses: ./  # From a checkout of this repository
  with:
    mode: check
    adapter: node
    command: node --test
    against: origin/main
    from: '2027-01-01'
    max-launches: '48'
    budget-seconds: '180'
```

Use a trusted, pinned action revision for production. The default action
mode remains scan. The command accepts shell-style quoting and is split
into arguments without shell expansion. The verdict output is clean,
regression, inconclusive or error. fail=false only suppresses exit 1.
The report path is local to the job. Upload it separately if needed.
