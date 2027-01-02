<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/zakariagharzouli/doomsdate/main/docs/images/banner-dark.png">
    <img src="https://raw.githubusercontent.com/zakariagharzouli/doomsdate/main/docs/images/banner-light.png" width="860" alt="doomsdate. Computes the exact moment your Python tests will start to fail. Example: 6 tests pass on 1 July 2026, one will fail on 2028-02-29 at 00:00:00 UTC.">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/zakariagharzouli/doomsdate/actions/workflows/tests.yml"><img src="https://github.com/zakariagharzouli/doomsdate/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <img src="https://img.shields.io/badge/python-3.11%20%E2%80%93%203.13-14171c" alt="Python 3.11 to 3.13">
  <img src="https://img.shields.io/badge/dependencies-none-14171c" alt="no dependency">
  <a href="https://github.com/zakariagharzouli/doomsdate/blob/main/LICENSE"><img src="https://img.shields.io/badge/licence-MIT-14171c" alt="MIT licence"></a>
</p>

<p align="center">A free tool by <b><a href="https://residual-labs.fr/en/doomsdate">Residual Labs</a></b> · <a href="https://github.com/zakariagharzouli/doomsdate/blob/main/README.fr.md">Version française</a></p>

A test that passes today may fail in eight months: an expired certificate, a hard-coded year, 29 February.
You usually find out on the day everything is blocked.

Doomsdate computes when Python tests may break and checks Python or Node.js suites at future dates.

## What's new in 0.3.0

- `check --against main` verifies pytest imports in the detached checkout, including editable installs with and without `src/`. A comparison with uncertain imports returns `inconclusive`.
- Tests skipped or marked as expected failures at every sample appear in `skipped`. A changing result still needs investigation. Pytest collection, fixture setup and teardown failures now include the sample date and phase.
- The default plan reaches the far end of the ten-year horizon. Reports show the last verified sample and any gaps in the run. The Python solver checks its time budget inside expensive loops.
- Experimental adapters for Jest, Vitest and JUnit Platform join pytest and Node’s built-in test runner. See the [runner examples and limits](https://github.com/zakariagharzouli/doomsdate/blob/main/docs/release-0.3.md).

| Question | Command | Evidence |
| --- | --- | --- |
| When could a Python test start failing? | `doomsdate scan -- pytest` | Computed intervals and confirmation runs |
| Can I reproduce a failure on specific dates? | `doomsdate check` | Two runs per date with the selected runner |
| Did this change introduce a failure? | `doomsdate check --against main` | The same calendar on both revisions |
| What changed between two saved checks? | `doomsdate diff base.json candidate.json` | Offline comparison of matching observations |

Install this checkout with `python -m pip install .`.
Both `scan` and `check` require Linux, a C compiler and Python 3.11–3.13. Install your project's test dependencies too.

### Try a leap day with Node.js or pytest

```sh
TZ=UTC doomsdate check --adapter node --from 2028-02-28T12:00 \
  --at 2028-02-29T12:00 --at 2028-03-01T12:00 -- node --test
TZ=UTC doomsdate check --from 2027-01-01 --samples 12 -- python -m pytest
```

The Node adapter uses `node:test` and was exercised with Node 20, 22 and 24. A clock probe runs in the test
process. Tests that install their own fake timers later can override the shift.

By default, `check` selects up to 12 dates, including the starting instant, across ten years. It prioritizes
leap days and year changes. For JavaScript it also looks for date literals and simple comparisons with
`Date.now()`. Specify important dates with repeated `--at` flags to replace the automatic plan.
A failure observed on February 29 may have started earlier. A clean check can miss failures between samples.

### Compare revisions or saved reports

```sh
TZ=UTC doomsdate check --adapter node --against main --max-launches 48 --budget-seconds 180
```

Run this on your feature branch. Doomsdate creates a temporary worktree for the trusted local reference,
then tests your current files, including uncommitted changes. Make dependencies available to both trees.
Tests can have side effects. Run only trusted code.

```sh
TZ=UTC doomsdate check --adapter node --json base.json
# Edit your code here.
TZ=UTC doomsdate check --adapter node --baseline base.json --json candidate.json
doomsdate diff base.json candidate.json
```

`--baseline` reuses the saved dates. Keep the command, runtime, adapter and timezone identical.
`diff` accepts `check` reports only. Each failing sample has a stable ID based on adapter, test and instant.
A reproducible failure after an initial pass is `confirmed`. With a reference, `new` means the reference
passed at that instant and `known` means it also failed. Missing tests, changing skips or unstable outcomes
can make the comparison `inconclusive`. Inspect `reasons` even when a regression takes priority.
Recreate old pytest baselines after upgrading. Version 0.3.0 identifies cases by pytest node ID.

### Read the evidence and control CI costs

- `scan --json report.json` records separate failing intervals in `windows`, sampled failures and stable
  test IDs. Predictions are marked `confirmed`, `contradicted` or `unverified`. Only confirmed transitions
  from passed to failed trigger exit 1.
- `largest_gap_us` exposes even subsecond holes in coverage. `resolution_us` measures uncertainty between
  test starts. Use `boundary_proven` to check whether the intervals meet. The legacy `exact` flag uses a tolerance.
- `--max-launches` counts test runner starts across retries and both revisions. `--budget-seconds` limits
  the time available for test launches. `--max-runs` remains a weighted exploration target for `scan`.
- Exit codes are `0` for no confirmed regression in the checked scenarios, `1` for a regression, `2` for an
  error and `3` for an inconclusive check or interrupted scan. Partial JSON survives budget exhaustion.

See the [technical guide](https://github.com/zakariagharzouli/doomsdate/blob/main/docs/vnext.md) for the report format and comparison rules.

## See it

```console
$ git clone https://github.com/zakariagharzouli/doomsdate && cd doomsdate
$ pip install . pytest
$ doomsdate scan --from 2026-07-01 -- python -m pytest -q examples/test_bombs.py
```

<img src="https://raw.githubusercontent.com/zakariagharzouli/doomsdate/main/docs/images/report.png" width="860" alt="Report of doomsdate on the example suite: three tests will fail, with the exact instant, the condition, the line and the error of each; a fourth one fails if midnight falls while it runs.">

When the solver can explain a change, it reports the instant, condition and source line.
It tries to confirm the prediction on either side of the boundary with tracing off and the clock shifted.
The report distinguishes computed coverage from sampled dates.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/zakariagharzouli/doomsdate/main/docs/images/chart-dark.png">
  <img src="https://raw.githubusercontent.com/zakariagharzouli/doomsdate/main/docs/images/chart-light.png" width="860" alt="Ten years of the example suite. test_subscription fails on 29 February 2028, 2032 and 2036; test_youth_discount from 2028-11-03; test_token from 2030-03-17 17:46:40 UTC. None of 100 evenly spaced runs lands on a 29 February.">
</picture>

## Use it on your project

`pip install git+https://github.com/zakariagharzouli/doomsdate`, then put `doomsdate scan --` in front of the command
that runs your tests:

```console
$ doomsdate scan -- pytest
$ doomsdate scan --years 5 --json report.json -- python -m pytest tests/unit
```

A full scan can cost dozens of suite runs. Consider scheduling it overnight.

### As a GitHub Action

The remote example below pins 0.2.0. To test 0.3.0 from a checkout of this repository, replace the
Doomsdate step’s `uses` value with `./`. Install project dependencies before running the check.

```yaml
- uses: actions/checkout@v4
  with:
    fetch-depth: 0
- uses: actions/setup-python@v5
  with:
    python-version: '3.12'
- uses: actions/setup-node@v4
  with:
    node-version: 24
- uses: zakariagharzouli/doomsdate@f07040f033c765c77a1a07ce72698d9a093f925b # 0.2.0
  with:
    mode: check
    adapter: node
    against: origin/main
    from: '2027-01-01'
    max-launches: '48'
    budget-seconds: '180'
```

The default mode remains `scan` with pytest. The job summary shows results. Outputs include `verdict`,
`report` (the JSON path) and `will-fail` for conclusive decisions. `fail: "false"` turns only exit 1
into a warning. The `years`, `max-runs` and `working-directory` inputs remain available.
`credit: "false"` (or `--no-credit` on the command line) leaves out the line that names the tool.

## The same idea, for caches

```python
from doomsdate import cached, until, timeline

@cached
def shop_state():               # opening hours, holidays, time zone: no lifetime to choose
    ...

r = until(shop_state)
r.value          # "open until 19:00"
r.valid_until    # 2026-12-31 19:00 in Paris
r.cause          # now.hour < 19  (shop.py:32, in state)

t = timeline(shop_state, start, end)   # every future result, without gaps
```

The lifetime of a cache is usually guessed: too long, it serves wrong answers; too short, it recomputes for
nothing. Here it is **derived from the code**, unmodified third-party libraries included. `changes(f)` sleeps until
the next change instead of polling. Try `python examples/shop.py`.

## Does it work?

In a separate trial on ten projects using **0.1.0**, four scans finished without findings, two were
stopped after 15 minutes, three suites already failed at the start and one installation failed.
The [Sentry example](https://github.com/getsentry/symx/issues/146) came from a later targeted investigation.
These results do not estimate how often a new project will have a date bug. The historical benchmarks below
use different datasets.

- **23 real failures of open-source projects**, replayed as if 180 days earlier: in 22 cases, the tool announces the
  failure that the author later repaired. These cases were used to develop it; they do not tell how it would do on a
  project it has never seen.
- **18 healthy projects, 29,200 tests**: 108,121 predictions checked without the tool, none wrong. Three quarters are
  easy ones, about tests that never look at the clock.
- **720 random date bombs**: all found, at the right hour, without false alarm. One run sixteen years later finds 60, a
  hundred evenly spaced dates 383. I wrote the generator, and it only makes code that the tool can follow.
- **Keep in mind**: one run sixteen years later already finds failing tests in most real projects, for much less. `scan`
  adds the instant, the cause, and the cases that such a run misses. Nobody but its author has used it yet.

Details, method and failures: [docs/results.md](https://github.com/zakariagharzouli/doomsdate/blob/main/docs/results.md).

## When not to use it

- The result also depends on something other than the time (database, network): `valid_until` knows nothing about it.
- The result shows the time to the second or finer: there is nothing to keep.
- "Everything expires at midnight" is enough for you: it is simpler, and just as right for a function that only
  changes at midnight, server time.
- You use `pendulum` or `whenever`: right answers, but no guaranteed lifetime.
- A mistake would be costly and nothing else would catch it. The tool is young; several serious flaws were found
  and fixed while it was being finished.

Python 3.11 to 3.13. `scan` needs Linux and a C compiler: it builds, on first use, the small library that shifts the
system clock. The rest was only tried on Linux. Not on PyPI yet.

## Learn more

- [How it works](https://github.com/zakariagharzouli/doomsdate/blob/main/docs/how-it-works.md)
- [Measured results](https://github.com/zakariagharzouli/doomsdate/blob/main/docs/results.md), including what went wrong
- [Limits](https://github.com/zakariagharzouli/doomsdate/blob/main/docs/limits.md)
- [Prior art, and what is new](https://github.com/zakariagharzouli/doomsdate/blob/main/docs/prior-art.md): the principle dates from 2006, the capability seems new

```console
$ pip install -e '.[test]' && pytest        # about ten minutes
$ python bench/fuzz.py --programs 200       # random programs against the truth
```

Found a wrong prediction? That is the most useful thing you can report: open an issue with the code, even a
few lines of it.

MIT licence. This project was written with an AI assistant, Claude.
