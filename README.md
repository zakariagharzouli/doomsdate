<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/banner-dark.png">
    <img src="docs/images/banner-light.png" width="860" alt="doomsdate. Computes the exact moment your Python tests will start to fail. Example: 6 tests pass on 1 July 2026, one will fail on 2028-02-29 at 00:00:00 UTC.">
  </picture>
</p>

<p align="center">
  <a href="../../actions/workflows/tests.yml"><img src="../../actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <img src="https://img.shields.io/badge/python-3.11%20%E2%80%93%203.13-14171c" alt="Python 3.11 to 3.13">
  <img src="https://img.shields.io/badge/dependencies-none-14171c" alt="no dependency">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-14171c" alt="MIT licence"></a>
</p>

<p align="center"><b><a href="README.fr.md">Version française</a></b></p>

A test that passes today may fail in eight months: an expired certificate, a hard-coded year, 29 February.
You usually find out on the day everything is blocked.

`doomsdate` tells you now. The clock is the only input of a program whose future is known, so the tool follows
the time through your ordinary Python code and **computes** when that code will behave differently, instead of
trying dates.

**0.2.0** · [Check Node.js and pytest at future dates, compare Git revisions and set execution budgets](docs/vnext.md).

## See it

```console
$ git clone https://github.com/zakariagharzouli/doomsdate && cd doomsdate
$ pip install . pytest
$ doomsdate scan --from 2026-07-01 -- python -m pytest -q examples/test_bombs.py
```

<img src="docs/images/report.png" width="860" alt="Report of doomsdate on the example suite: three tests will fail, with the exact instant, the condition, the line and the error of each; a fourth one fails if midnight falls while it runs.">

Every announcement gives the **instant**, the **condition** and the **line**. It is then confirmed by runs
*without any instrumentation*, just before and just after, under a shifted system clock. The end of the report
says what it rests on: which tests were computed over the whole period, and which were only tried at some dates.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/chart-dark.png">
  <img src="docs/images/chart-light.png" width="860" alt="Ten years of the example suite. test_subscription fails on 29 February 2028, 2032 and 2036; test_youth_discount from 2028-11-03; test_token from 2030-03-17 17:46:40 UTC. None of 100 evenly spaced runs lands on a 29 February.">
</picture>

## Use it on your project

`pip install git+https://github.com/zakariagharzouli/doomsdate`, then put `doomsdate scan --` in front of the command
that runs your tests:

```console
$ doomsdate scan -- pytest
$ doomsdate scan --years 5 --json report.json -- python -m pytest tests/unit
```

It exits with 1 if a test is going to fail. A scan takes about thirty times as long as your suite, sometimes much
more: run it at night or once a week rather than on every change.

### As a GitHub Action

```yaml
name: doomsdate
on:
  schedule: [{cron: "17 3 * * 1"}]   # every Monday night
  workflow_dispatch:
jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with: {python-version: "3.13"}
      - run: pip install -e . pytest      # whatever your tests need
      - uses: zakariagharzouli/doomsdate@v0.1.0
        with:
          command: python -m pytest
```

The report appears in the summary of the job. Options: `years`, `max-runs`, `working-directory`, and `fail: "false"`
to be warned without breaking the build.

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

- **23 real failures of open-source projects**, replayed as if 180 days earlier: in 22 cases, the tool announces the
  failure that the author later repaired. These cases were used to develop it; they do not tell how it would do on a
  project it has never seen.
- **18 healthy projects, 29,200 tests**: 108,121 predictions checked without the tool, none wrong. Three quarters are
  easy ones, about tests that never look at the clock.
- **720 random date bombs**: all found, at the right hour, without false alarm. One run sixteen years later finds 60, a
  hundred evenly spaced dates 383. I wrote the generator, and it only makes code that the tool can follow.
- **Keep in mind**: one run sixteen years later already finds failing tests in most real projects, for much less. `scan`
  adds the instant, the cause, and the cases that such a run misses. Nobody but its author has used it yet.

Details, method and failures: [docs/results.md](docs/results.md).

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

- [How it works](docs/how-it-works.md)
- [Measured results](docs/results.md), including what went wrong
- [Limits](docs/limits.md)
- [Prior art, and what is new](docs/prior-art.md): the principle dates from 2006, the capability seems new

```console
$ pip install -e '.[test]' && pytest        # about ten minutes
$ python bench/fuzz.py --programs 200       # random programs against the truth
```

Found a wrong prediction? That is the most useful thing you can report: open an issue with the code, even a
few lines of it. MIT licence. This project was written with an AI assistant, Claude.
