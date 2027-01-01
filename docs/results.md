# Measured results

Everything below was run. The measuring programs are in [`bench/`](../bench), their raw output in
[`bench/results/`](../bench/results). *([en français](fr/resultats.md))*

One rule throughout: **the truth comes from runs without the tool**. Either a process that never loads
`doomsdate` and whose clock is set by `time-machine`, or the original test suite with the system clock
shifted.

## 1. Would it have foreseen failures that really happened?

I searched the history of open-source projects for repairs whose author says that they fix tests broken by the
date. For each one, take the project **just before the repair**, pretend to be **180 days earlier**, run
`doomsdate scan`, and compare with what the author wrote.

Two other methods go over the same projects:

- **+16 years**: one run sixteen years later, as openSUSE's reproducible builds do;
- **Evenly spaced**: as many runs as the tool used (100 at most), at evenly spaced dates over ten years. These
  are runs of the whole suite, whereas most of the tool's only concern a few tests. They say that a test will
  fail, not when.

Both columns count the failing tests found. Runs are given as "observed + without instrumentation".

@@RETRO@@

**What it says.** 23 cases could be replayed.

- In 22 cases, the failure announced is the one the author repaired: same files, or tests that read those files.
- In the 23rd, `pysaml2-2024`, two tests are rightly announced, but **for another reason** (a file that expired
  on 10 February 2020). The 2024 failure described by the author does not occur on my machine: the "+16 years"
  run does not show it either.
- The "+16 years" run sees nothing in 5 cases (`aiohttp-2023`, `arrow`, `faker`, `parsedatetime`, `tempora`), and
  a single test out of 243 and out of 451 in the two `dateparser` cases.
- For evenly spaced dates, it is 4 cases with nothing, and a single test out of 451 in `dateparser-november`.

**Check.** Each announcement was compared with the evenly spaced runs, made without the tool: 32,813
comparisons, 5 contradicted. All five come from three tests of `pysaml2-2020` that fail now and then by chance,
whatever the date. Run 40 times without the tool at a same date, they fail 1 to 3 times
([`by_chance.txt`](../bench/results/by_chance.txt)). Conversely, four tests of `pysaml2-2024`, of the same family,
failed at some of those dates without having been announced. The tool had reported one of them as failing by
chance and another one as doubtful.

**Three chosen cases could not be replayed.** `aiosmtplib` needs Python 3.9, `holidays-2019` Python 2, and the
repair of `celery` turned out not to concern any test.

**What this table does not prove.**

- **These cases were used to develop the tool.** The table shows the final version. On their first run,
  `parsedatetime`, `pysaml2` and `arrow` were missed, wrongly dated or came with false alarms, and each of them led
  to a fix (part 7). So it does not tell what would happen on a project never seen.
- A single run "sixteen years later" already finds failing tests in most of these projects, for much less. What
  the computation adds: the instant, the condition, the line, and the cases that this run does not see.
- The cases come from repairs whose author **mentions the date**. Those are the failures that are easiest to
  recognise afterwards.

**Two exceptions to the 180 days.** `khal` starts 104 days before the repair: 180 days before, daylight saving
time applies and its two tests already fail. `dulwich` starts 30 days before, because the key in question was
created in between.

### A failure found in a current project

Repository of `dateparser` as of 28 December 2026 (commit `cd349a2`), scanned as if on 17 December:

@@DATEPARSER@@

## 2. Is it wrong on healthy projects?

The test suites of open-source projects, taken as they are, are scanned over ten years. The original suite is then
run **without the tool** at instants drawn at random. For each test, was the announced outcome right?

@@CORPUS@@

**18 projects, 29,200 tests, 108,121 predictions checked, none wrong.** No change is announced, and none was seen at
the dates tried.

Read this with care. Three quarters of these predictions are about tests that never look at the clock, for which
saying "nothing will change" is easy. About 30,000 remain on tests that really look at the time. And the check is
made at four dates per project, the same ones for all its tests.

"Already failing": the test fails today on my machine, with or without the tool (missing data or service); it is
left aside. "Computed": covered by the computation over the ten years. "Tried": the time goes to code that is not
followed, and the test is only tried at some dates.

### Tests exposed to an unlucky instant

Over the 41 scans of parts 1 and 2, the tool found, in 6 projects, 28 tests that fail if midnight, or another
instant, falls between two of their clock readings. Each failure was provoked twice without instrumentation, and
disappears when the same pause falls ten minutes earlier or later.

| Project | Tests | Instant | Gap between the two readings |
|---|---:|---|---|
| `dateparser` | 18 | midnight | about 1 ms |
| `khal` | 1 | midnight, since the loading of the file | 0.16 s |
| `khal` | 3 | New Year | 0.05 ms |
| `arrow` | 3 | clock change in the United States | 0.2 ms |
| `babel` | 1 | New Year | 0.2 ms |
| `schedule` | 1 | return to winter time | 0.05 ms |
| `tempora` | 1 | noon, among others | 0.4 ms |

**None is urgent.** The most exposed one, in `khal`, would fail about once in 530,000 runs. It explains a rare and
puzzling failure; it is not something to repair at once.

These projects were chosen because they handle dates; they do not represent all Python projects.

## 3. Functions that use real libraries

Each function is tabulated over two years, then really run at the beginning, the end and the middle of the periods
announced. Three campaigns (`python bench/libraries.py`, then `--unseen`, then `--third`), the last two with libraries
almost all new to the tool.

@@LIBRARIES@@

"Table finished" means that the two years are covered in less than 10 seconds (60 for the first campaign). Otherwise
the tool returns the beginning of the table and says that it is incomplete.

**These zeros are those of the final version.** On their first run, campaigns 2 and 3 each found real errors, told in
[how it works](how-it-works.md#the-delicate-part-the-borders). That is what they were for, and why a fourth one might
find more.

## 4. As a cache: against a lifetime chosen by hand

One request per second for 30 days, from 20 December 2026: 2,592,000 requests per function. For each way of keeping the
result: the number of **wrong answers** served, and the number of computations.

@@TTL@@

The table also shows where the tool brings nothing: when the answer only changes at midnight, server time, "everything
expires at midnight" is as right and simpler. It is wrong, however, as soon as a time zone or an hour of the day is
involved (`croniter`, `arrow_in_paris`).

### What it costs

@@COSTS@@

On a tight computing loop, an observed function runs about 7 times as slowly, and 2.2 times as slowly when called
directly afterwards.

A cache that answers in 1 µs is only of interest for functions slower than that, and whose answer lasts longer than the
interval between two requests.

## 5. Random programs

`bench/fuzz.py` makes programs that combine dates, time zones, strings, containers, loops, exceptions, classes. Each table
announced is compared with the truth, in particular on both sides of each change.

@@FUZZ@@

## 6. Random date bombs

The projects of part 1 were used to develop the tool. So `bench/bombs.py` makes new tests, by the hundred. Each one fails
when one, two or three circumstances drawn at random meet: a day of the week, a day of the month, an hour, a deadline, a
week 53, a list of holidays… The truth does not come from the tool: the same circumstances are evaluated hour by hour
over ten years, on ordinary dates.

@@BOMBS@@

**What this measure does not say.** I wrote the generator, and its circumstances are all Python that the tool can follow.
It measures the search for dates, not the encounter with unknown code. The generator was also used for development: an
earlier version found 141 failures out of 145 on the first draw, and the following draws showed five missed out of 756. The
report had flagged all of them as possible. @@FRESH@@

## 7. What went wrong

The tool was wrong several times while it was being developed. Here is what was found, and above all **by what**, because
that tells how much to trust the figures above.

| Defect | Severity | Found by |
|---|---|---|
| Followed numbers silently read by C code: 68 functions out of 227 leaked | false promises | the 1st campaign on libraries |
| Extensions that ask for the time themselves, `sqlite3` cursors, threads | false promises | the 2nd campaign |
| Clock kept in advance (`now=time.time`), properties and lambdas not rewritten | false promises | hostile review |
| Dates created before the first call (`EPOCH + (now - EPOCH)`): "for ever" | false promises | the 3rd campaign |
| `orjson` and `sqlite3` refused dates after the first call | disturbed the program | the 3rd campaign |
| Reading files in an `asyncio` loop (twice); `__del__` failing at exit; SWIG extensions failing | disturbed the program | the suites of `aiohttp` and `dulwich` |
| Computation interrupted by a date that does not exist every month | crash | the suite of `dateparser` |
| A test file that no longer loads at all was tried over and over, then declared without change | missed failure | the suite of `pysaml2` |
| `exec` called under another name (`six.raise_from`): not found during observation | disturbed tests | the suite of `pysaml2` |
| Time read by another program while tests were loading: ignored | false assurance | looking for cases close to the previous one |
| Failure that needs two circumstances at once (30 June **and** after noon): each had been seen separately, and the tool stopped there | missed failure | the suite of `parsedatetime` |
| `isinstance` wakes lazy objects up; C function whose `__module__` is not a text | crash | the suite of `celery`, which uses `psutil` |
| In a loop, the condition quoted was the first one instead of the one that flips | wrong explanation, right date | the suite of `khal` |
| Test failing every night from 0:00 to 1:00: announced, but with a first date too late and a wrong end | wrong date | the suite of `arrow` |
| Test that sometimes fails by chance **and** always from some date: set aside as doubtful | missed failure | the suite of `pysaml2` |
| Test that needs what another one left behind: run without it, it failed at every date, and the tool blamed the calendar | false alarm, which could hide a real failure | reading the table of part 1 again: a same test "failed" in 2019 and passed in 2021 |
| Test that only breaks if midnight falls between two of its clock readings: the report said "every instant is accounted for" | false assurance of `scan` | reading the repair of `sqlglot` |
| First version of that midnight try: the instant was aimed at with a stopwatch and missed close readings. "0 tests found" in 23 projects meant nothing | missed failure | checking by hand a "0" that was too good on `schedule` |
| Test that fails at a date when all run together, and passes alone: declared "by chance" | missed failure | a small try written for something else |
| `pytest-timeout` and `pytest-cov` followed as if they were part of the tests; the `file` command taken for a reading of the time: whole suites went from "computed" to "tried" | promises lost, nothing wrong | the suites of `werkzeug`, `arrow` and `croniter` |
| A single test, very slow when followed, made the whole suite be given up | crash | the suite of `dateutil` |
| A test interrupted because following it took too long was counted as a failure. The report set it apart, since the runs without instrumentation contradicted it | false alarm, set apart | the suite of `dateparser` |
| The same interruption could stop `pytest` altogether, about once in twenty, under Python 3.11 only | crash | our own tests, on a loaded machine |
| "Is it recent, to within a few seconds?" (two readings rounded to the second) was only guaranteed for a few hours | promise too short, nothing wrong | the suite of `apscheduler`, of which no test was covered by the computation |
| Test that draws random values (`hypothesis`): "every instant is accounted for", although that only held for the values drawn. Its real failure was blamed on an "error of this tool" | false assurance of `scan`, missed failure | a try with the usual `pytest` plugins |
| Three circumstances on a same line (a Friday, a 13th, in June) taken for a single one: the failure of 13 June 2031 was not seen. The report said that the test was only covered at 99.56% | missed failure, flagged as possible | a small project written to surprise the tool |
| Tests that cannot be followed: sometimes, no try at all after the middle of the period | missed failure | the same try |
| `strftime('%-d')` taken for a text that changes every microsecond | promise too short, nothing wrong | the suite of `dateutil`, for the same reason |
| While fixing "is it recent": the hour that comes back twice in autumn, forgotten | false promise, never delivered | random conditions, once that test was strict enough to see errors slipped in on purpose |
| Country that no longer changes its clocks: a run made after the last change also spoke for the years before | false assurance of `scan` | the random programs, once they were made to check the computations of `scan` too |

Almost everything was found by confronting the tool with code it had never seen, and almost nothing by its own tests.
Each defect was given a permanent test and, when possible, the random generator learnt to produce it. But the rule holds for
what comes next: **new code may still reveal a defect.**

What remains out of reach is in [the limits](limits.md).
