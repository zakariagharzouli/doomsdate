# Limits

Read this before trusting a decision to the tool. *([en français](fr/limites.md))*

## What is assumed

- **The clock is the only input that changes** (with the arguments). If the function also reads a
  database or draws random values, `valid_until` says nothing about those. Every in-memory cache
  makes the same assumption.
- **Time flows normally during the call.** The clock is modelled to the microsecond, and durations
  measured *during* the run are assumed not to depend on the launch date.
- **Time zone rules are the ones installed today.** A country that changes its rules tomorrow makes
  the predictions wrong, as for any computation on future dates.

## What `valid_until` means

It is a **guarantee**, not the announcement of a change. From that instant on, the function would
take another path, which may well give the same value. Out of 60 successive ends given for
`arrow.humanize`, 39 really changed the text.

A function that reads the clock twice may see the limit pass between the two readings; the
guarantee then stops a few milliseconds earlier.

## What is not followed

| Situation | Consequence |
|---|---|
| The time to the microsecond, handed to opaque code or shown in full (`json.dumps(time.time())`, `str(datetime.now())`) | No guarantee: `valid_until` is the instant of the call, and `cached` recomputes each time. That is the right answer: this result changes at every instant. |
| C code that asks the system for the time by itself | `until` knows the common cases and then promises nothing: `SELECT date('now')` in `sqlite3`, `numpy.datetime64("now")`, `pandas.Timestamp.now()`, any launch of another program. **An unknown C extension that silently read the time would not be seen**, and the promise would be wrong. `scan` does count those readings and falls back to sampling. It ignores six of them that have no effect on a result: OpenSSL's random generator, the one `libxml2` seeds when loaded, the search for the local zone when Python creates its `time` module, and the internal timeouts of `regex`, `readline` and `ncurses`. |
| Answer of a server (database, API) that depends on that server's time | Out of scope: it is another input than the clock. |
| `async` function | Refused with a clear message, because calling it runs nothing. Follow `lambda: asyncio.run(f())` instead. |
| Function whose source cannot be found, or changed since it was loaded | No guarantee. Jupyter cells are followed, code given to `python -c` is not. |
| Function met for the first time outside an explicit call (a property, an operator of a distant module) | Noticed by a guard: that first call promises nothing, the next one is followed. |
| Followed value stored in a Python object that is then given to C code | Looked for three objects deep. Beyond that, a text would be read without being noticed. The same goes for an attribute of a C object filled by a loop or a `with` (`for node.text in …`). |
| Logging | The time in messages is ignored, since they go to a file or a screen. It is followed if the log is kept in memory (`StringIO`, `MemoryHandler`), not if it goes through a `Handler` class written by the program. |
| **`pendulum`** and any subclass of `datetime` | The time is read there in full: no guarantee, hence no point in using `cached`. `scan` works, by sampling. `arrow`, which wraps a `datetime` instead of deriving from it, is followed. |
| `whenever`, `pydantic` (`default_factory=datetime.now`) and other libraries written in Rust or C | Same: right result, no guaranteed lifetime. |
| Modification dates of files | Not shifted. |
| Local time zone changed during the call | Detected: the result is not guaranteed. |
| Threads | Followed if the function starts them or if they go through `concurrent.futures`. Not if created with the low-level `_thread` module. |
| `TypeError` silently caught by the program | A followed number may be refused by C code that wants a real `int`. If the error leaves the function, the call is made again without following; if the program swallows it, another branch may be taken. |

The list of borders with C code was made by hand, then checked with 351 small functions. **Nothing
guarantees that it is complete**; see its history in
[how it works](how-it-works.md#the-delicate-part-the-borders).

## What `scan` can miss

A test reported as "every instant of the period is accounted for" is covered by the computation.
The others are **only tried**, at dates chosen with care but in finite number. A failure that lasts
a few hours, for a combination of circumstances that was not tried, will slip through. No
announcement is therefore a proof only for the first category, and the report always says how many
tests are in each.

The computation handles each test on its own. If a test passes only because another one, before it,
took some path because of the date, that choice is not counted among its conditions. The tool
notices when the outcome of the test differs between running alone and with the others at one of the
dates tried; not otherwise.

Failures that need midnight (or another instant) to fall during a test are computed, then tried: at
most three conditions per test, and at most twelve different instants for the whole suite, each in
at most twelve runs. The report says how many tests were not tried that way. They are looked for
between two clock readings of a same test, or between the loading of the file and the test. An
instant that would pass between two different tests is not examined.

A test that draws random values by other means than `hypothesis`, `random`, `faker` or
`numpy.random` is not recognised as such. It may then be counted as computed, although that only
holds for the values drawn.

A test that is far too slow when followed (more than twenty times its normal duration, and at least
five seconds) is only tried. The report says so.

## Cost

- The first call costs 9 to 550 normal calls, 0.4 to 60 ms on the examples measured; each call
  served from the cache then takes less than 2 µs. A function whose answer changes faster than it is
  asked for has nothing to gain.
- Once it has gone through `until`, a function stays instrumented: called directly, it runs about
  twice as slowly on tight loops (7 to 8 times during the observation itself).
- `scan` is long. On the 18 healthy projects it takes 2 to 150 times the duration of a normal run of
  the suite (about thirty times for an ordinary project): from 3 seconds for `itsdangerous` to 64
  minutes for `babel`, with four scans at a time on four cores. Run it at night or once a week, not
  on every change.
- `timeline` is slow for a function that reasons by the minute or the second over years: as many
  behaviours, as many runs. `max_runs` and `max_seconds` bound the work, and `complete=False` tells
  that there are gaps.

## Scope

- Python 3.11 to 3.13 (CPython). Scanning tests needs Linux and a C compiler; `until`, `timeline`,
  `cached` and `changes` do not, but they have **only been tried on Linux**.
- Python only: a web page or a service in Go is out of reach.
- `scan` only handles pytest.
- The project is young and has never been used in production.
