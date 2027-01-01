# ephemerides

**Computes the future instants at which a Python program will change behaviour,
or break, because of the date.**

*([Version française](README.md), with the full documentation)*

A program cannot know the future of its inputs, except for one: the clock. We
already know what it will read in three years. `ephemerides` follows the time
through ordinary Python code and derives, by computation rather than by trying
dates, when that code will behave differently. Two tools come out of it.

## 1. Know when your tests will break

A test that passes today may fail in eight months: an expired certificate, a
hard-coded year, 29 February. It is usually discovered on the day everything is
blocked.

```console
$ ephemerides scan -- pytest
```

Real output for [`examples/test_bombes.py`](examples/test_bombes.py), with
`--from 2026-07-01`:

```text
3 of 6 tests will change outcome before 2036-06-30:

examples/test_bombes.py::test_abonnement
    passed now, FAILS from 2028-02-29 00:00:00 UTC until 2028-03-01 00:00:00 UTC, 3 such stretches
    because now.date().replace((now.date().year + 1))  (examples/test_bombes.py:14)
    error   examples/test_bombes.py:14: ValueError: day is out of range for month
    confirmed by untouched runs before and after
    …

1 test fails if the clock turns at the wrong moment, which trying dates would not show:

examples/test_bombes.py::test_recu
    seen to fail, untouched, when 2026-07-02 00:00:00 UTC falls between two clock readings of the test
    because now.date() == now.date()  (examples/test_bombes.py:52)
    …
    the two readings were 0.0102 s apart; such instants come every day on average: about one run in 8,500,000
```

You get the instant, the condition and the line. Every announcement is
**confirmed by runs without any instrumentation**, just before and just after,
under a shifted system clock. The report also says what it rests on: which tests
were accounted for over the whole period, and which were only sampled.

It also finds the tests that fail only if **midnight falls while they run**, between
two readings of the clock. Trying dates does not show those failures; the tool
computes the instant, then makes it happen.

## 2. Keep a result exactly as long as it is true

```python
from ephemerides import cached, until, timeline

@cached
def shop_state():               # opening hours, holidays, time zone: no lifetime to choose
    ...

r = until(shop_state)
r.value          # "open until 19:00"
r.valid_until    # 2026-12-31 19:00 in Paris
r.cause          # now.hour < 19  (shop.py:32, in shop_state)

t = timeline(shop_state, start, end)   # every future result, without gaps
```

Caches usually have a guessed lifetime: too long and they serve wrong answers,
too short and they recompute for nothing. Here it is **derived from the code**,
unmodified third-party libraries included. `changes(f)` sleeps until the next
change instead of polling.

## Installation

Python 3.11 to 3.13, no dependency. Not on PyPI.

```console
$ git clone <this repository> && cd ephemerides
$ pip install .
$ ephemerides scan --from 2026-07-01 -- python -m pytest -q examples/test_bombes.py
```

`scan` needs Linux and a C compiler: it builds, on first use, the small library
that shifts the system clock.

## Does it work?

- **23 real failures of open-source projects**, replayed as if 180 days earlier: in 22 cases the
  tool announces the failure that the author later repaired. These cases were used to develop it;
  they do not tell how it would do on a project it has never seen.
- **18 healthy projects, 29,200 tests**: 108,121 predictions checked without the tool, none wrong.
  Three quarters are easy ones: tests that never look at the clock.
- **819 random date bombs**: all found, at the right hour. One run sixteen years later finds 84, a
  hundred evenly spaced dates 453. I wrote the generator, and it only makes code the tool can follow.
- **Keep in mind**: one run sixteen years later already finds failing tests in most real projects,
  for much less. `scan` adds the instant, the cause, and the cases it misses. Nobody but its author
  has used it yet.

Details, method and failures: [docs/resultats.md](docs/resultats.md) (in French).

## When not to use it

- The result also depends on something other than the time (database, network):
  `valid_until` knows nothing about it.
- The result shows the time to the second or finer: there is nothing to keep.
- "Everything expires at midnight" is enough for you: it is simpler, and just as
  right for a function that only changes at midnight, server time.
- You use `pendulum` or `whenever`: right answers, but no guaranteed lifetime.
- A mistake would be costly and nothing else would catch it. The tool is young;
  several serious flaws were found and fixed while it was being finished.

All limits: [docs/limites.md](docs/limites.md). How it works:
[docs/mecanisme.md](docs/mecanisme.md). Prior art:
[docs/art-anterieur.md](docs/art-anterieur.md). MIT licence.
