# How it works

*([en français](fr/mecanisme.md))*

## The idea

A program receives inputs: files, network, keyboard, chance. Their future cannot be known. The clock
is the exception: we know exactly what it will read tomorrow at 14:03. The future behaviour of a
program *with respect to the clock* can therefore be **computed**, whereas the custom is to guess it
(the lifetime of a cache) or to sample it (running the tests again at a few dates).

## One run speaks for many instants

Take:

```python
def state():
    n = datetime.now()
    return "open" if 9 <= n.hour < 19 else "closed"
```

Run at 10:12, it asked the clock two questions: `n.hour >= 9`? yes; `n.hour < 19`? yes. Any run
started at an instant where both answers are the same will follow **the same path** and give **the
same result**. So a single run informs us about the whole interval `[9:00, 19:00)` of every day. The
tool:

1. really runs the function, and has each value that comes from the clock carry the formula that ties
   it to the launch instant;
2. records each question on which the rest depends (a comparison, a key looked up in a dictionary, a
   text displayed…) with its answer;
3. computes, for each question, **the set of launch instants** that give the same answer, then the
   intersection of those sets;
4. runs the function again only in the time that is still unexplained.

The number of runs thus follows the number of *behaviours*, not the number of dates. Ten years of a
program with three behaviours take about three runs, and nothing slipped between two tries, since
there are no tries.

## The parts

| File | Role |
|---|---|
| `clock.py` | Answers in place of `time.time()`, `datetime.now()`, `date.today()`… with values that remember where they come from. Time zones and local time included. Also finds clocks kept in advance (`def f(now=time.time)`). |
| `values.py` | The followed values: numbers, texts, durations, dates. |
| `nodes.py` | The formula attached to a value: it replays the *real* Python operation for another instant; nothing is approximated nor rewritten into logic. |
| `trace.py` | An observed run, and its questions. |
| `solver.py` | Solves a question: which instants give the same answer? |
| `pace.py` | Says how fast an expression moves, to skip at once the years where nothing can happen. |
| `spans.py` | Unions of intervals, in whole microseconds. |
| `rewrite.py` | Rewrites the syntax tree of functions, to follow values where Python would hand them to C code (`f"{x}"`, `x in d`, `return`…). |
| `watch.py` | The guard: notices any function that runs without having been rewritten, and then forbids any promise. |
| `api.py` | `until`, `timeline`, `cached`, `changes`. |
| `scan.py`, `plugin.py`, `record.py`, `shim.c` | The scan of a pytest suite. |

### Solving a question

Seconds are not tested one by one. Between two "resets" (midnight for `n.hour`, 1 January for
`n.month`, a clock change for local time), many expressions only move one way. A comparison then
flips at most once, and a bisection finds the instant to the microsecond. What repeats identically
(every day, every week) is solved once, then copied between two clock changes. That is also the case
of the gap between two dates that move together: "how long ago was midnight?" repeats every day,
whatever the year.

Some questions bear on a sum of resets (`days * 86400 + seconds > 1e9`) and would have to be examined
day by day. The expression is then framed between two lines of a same slope, and the search jumps
directly to the instant where the frame touches the threshold. The same frame settles a question that
programs keep asking, "is it recent?" (`int(time.time()) - start < 5`, where `start` is another
reading rounded to the second). Each number jumps every second, but their difference stays between two
known bounds, and the answer holds for ever.

When the number of pieces exceeds a ceiling, the computation stops and says so: `exact=False` (the
value holds **at least** until then) or `complete=False` (there are gaps).

### What it cannot follow

The rule is to **promise less rather than promise wrong**. A value given to code that is not followed
(C extension, `sqlite3`, subprocess) is *pinned*: the result is only guaranteed as long as that value
stays the same. If it is the time to the microsecond, there is no guarantee, and the tool says so
instead of keeping quiet.

### Rewriting the right function

Rewriting replaces the bytecode of each function with a version that follows values. Each one must
get *its own*: two lambdas on a same line have the same name and the same line number. So they are
recognised by a fingerprint of their content. If the fingerprint matches nothing (source changed since
it was loaded, code made in memory), or if two different functions share it, the tool gives up and
says so.

Python also starts functions by itself: properties, operators, `__enter__`. The guard (`watch.py`) is
told by the interpreter about each function that starts during a followed call. If it sees one that is
not rewritten, the call promises nothing.

## Scanning a test suite

`doomsdate scan -- pytest`:

1. runs the suite as it is: tests that already fail are set aside;
2. runs it again under observation, and solves the questions of each test;
3. runs it again under observation **only in the unexplained time**, with a shifted clock;
4. tries **without instrumentation**, at other dates, the tests that the computation did not cover
   entirely (see below);
5. refines the date of each change to the exact instant, and names the condition and the line;
6. **confirms with runs without any instrumentation**, just before and just after. The system clock is
   shifted there by a small preloaded library (`LD_PRELOAD`), so this holds for C code and
   subprocesses too;
7. makes midnight, or another sensitive instant, fall **in the middle** of the tests that look at the
   time twice (see below).

**Which dates to try.** A test that reads seconds cannot be covered entirely: too many behaviours. But
a failure can only begin at an instant where one of its conditions flips, and those instants are
computed. They are sorted by how rare the circumstances are: 30 June after noon goes before an ordinary
Tuesday, and a same combination of answers is never tried twice. Then come the dates that often trap
programs (ends of months, 29 February and the day before, clock changes), then each day of a year at
various hours. This sweep lasts at most as long as the rest.

**Circumstances that have to meet.** "A Friday", then "a 13th", then "in June": the second question is
only asked on Fridays, the third only on a Friday 13th. To see the other answer to a question, the tool
therefore computes the instants where the **previous** questions keep their answer and this one
changes. Three well-placed runs lead to Friday 13 June 2031, which a random try has one chance in
eighteen hundred of hitting.

Tests whose time goes to code that is not followed at all only get those tries. When one fails, its
beginning is bracketed by trying the most likely instants first (start of a year, a month, a day, an
hour), then by bisection. **A failure that begins and ends between two tries is not seen.** The report
counts separately what is *computed* and what is only *tried*.

**Tests that fail by chance.** A failure is only believed if it repeats every time at a same date. A
test that passes or fails from one run to the next is set aside, then tried all the same: from some day
on, it may *always* fail (an expired certificate, for instance). The report then says so in those terms.

**Tests that draw random values** (`hypothesis`, `random`, `faker`, `numpy`). An observed run only
speaks for the values drawn that day. The tool recognises them by comparing the state of the generators
after two runs: it stays the same if the test sets its seed. Otherwise the test is never counted as
computed, and the tool looks for the date from which it fails ten times out of ten.

**Tests that rely on others.** Running a few tests again instead of all of them saves a lot of time, but
some only pass after another one whose work they use. Alone, they fail at every date. Before blaming the
calendar, the tool therefore checks that the same selection, or a smaller one, passes **today**.
Otherwise the test is always run with those of its file, or with the whole suite, and counted as only
*tried*. The opposite exists too: a test that fails at a date when all run together, and passes alone.
Before concluding that it is chance, the tool alternates the two situations three times, and announces
the failure if it follows the presence of the others.

**Midnight in the middle of a test.** `assert date_of_file() == date.today()` passes every day, unless
midnight falls between the two clock readings. Trying dates never shows this failure: one would have to
hit the right millisecond. Here, the tool knows all the readings and the condition they form. So it
computes the instants which, slipped between two readings, would change the answer. Then it runs the test
again **without instrumentation**, with a system clock that crosses one of those instants exactly at the
wanted reading (the sixth, say), as if the program had been suspended for just long enough. Two readings
a millionth of a second apart are therefore reached at the first try.

Only a failure that was really obtained, twice, and that disappears when the same pause falls at an
ordinary instant, ten minutes earlier or later, is announced. The report lists these tests apart, since
they depend on bad luck rather than on a date. It gives the gap between the two readings and how often
such instants come, to judge whether a repair is worth it.

**The first time.** Finding a failure does not say that it is the first. So the tool goes back to try the
moments still unknown before it, starting with the closest to today. Likewise, it announces an end
("until…") only if nothing remained unknown in between.

## The delicate part: the borders

The risk of such a method is not to get a computation wrong, but to **miss a value going by**. A first
version represented followed numbers with subclasses of `int` and `float`. That was convenient, and
wrong: Python's C code reads the integer inside a subclass directly, without notice. So `[0] * days`,
`sum([0.5, days])` or the value returned by a function given to `re.sub` escaped, and `until` could
promise too much. The `arrow` function that spells out a time was announced constant for two years.

The flaw was found by confronting the tool with real libraries. The random tests of the time did not see
it, because they did not produce that kind of code. It then took:

- writing one small function per known way into or out of C code: **68 of the first 227 leaked**;
- rebuilding the representation of numbers. They are no longer subclasses of `int`/`float`: C code has to
  call `__index__` or `__float__`, where the reading is recorded;
- recording also what Python code returns to C code;
- keeping that battery in the permanent tests (`tests/doors.py`), and teaching those constructions to the
  random generator. Out of 60 random programs, it now finds 9 wrong with the old version, 0 with the new.

A second campaign, on libraries never used during development (Django, `pendulum`, `astral`,
`workalendar`, `whenever`…), revealed another hole: an extension written in Rust that asks for the time
by itself. Looking for similar cases, I found four more (iterating over a `sqlite3` cursor or a
`csv.reader`, threads, thread pools).

A hostile review, at the end, found three other families of false promises:

- the clock **kept in advance** (`def f(now=time.time)`, a table of functions), or asked for **in words**
  (`select date('now')`, `datetime64("now")`);
- functions that the tool **had not rewritten** without noticing: properties, inherited constructors, two
  lambdas on a same line;
- dates **created before the first call**. `EPOCH + (now - EPOCH)`, with `EPOCH` defined at the top of a
  module, was promised "for ever". That was the worst one, since this way of writing is very common.

The last one was found by a third campaign: 31 functions on 27 libraries, most of them never tried
before. It also showed that the tool disturbed the rest of the program: it replaced the `datetime` class
with its own, and `orjson` or `sqlite3` then refused all dates. Both defects had the same cause. Followed
dates were therefore rebuilt like the numbers: C code cannot read them unnoticed, and Python's `datetime`
class stays in place. The battery now has 351 functions.

Scanning suites had blind spots of its own. A file that **no longer loads at all** from some date on runs
no test: the tool learnt nothing and started again. A time read by another program **during loading** was
not counted. Both were found by replaying real failures, and fixed. A third one, midnight between two
readings, was found while reading the repair of a project that I had not replayed yet. The report claimed
then that "every instant is accounted for", which was wrong in that precise case.

**Nothing proves that the list is complete.** Each campaign on new libraries found something; the next
one might again. That is the main reservation to keep in mind; see [the limits](limits.md).
