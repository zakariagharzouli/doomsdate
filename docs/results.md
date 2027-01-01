# Measured results

Everything below was run. The measuring programs are in [`bench/`](../bench), their raw output in
[`bench/results/`](../bench/results). *([en français](fr/resultats.md))*

One rule throughout: **the truth comes from runs without the tool**. Either a process that never loads
`doomsdate` and whose clock is set by `time-machine`, or the original test suite with the system clock
shifted.

Parts 1 and 2 were measured with commit `2712e2a`, the others with `b4ffe69` or later. What changed in between: the name,
the wording of the report, and the two defects found on GitHub's machines (part 7).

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

| Project | Written by the author of the repair | Announced 180 days earlier | Tests | Cause given | +16 years | Evenly spaced | Runs |
|---|---|---|---:|---|---:|---:|---:|
| aiohttp-2023 | Make tests pass after year 2039 | 2039-01-01 12:00:00 | 1 | `now >= 2039-01-01 12:00:00+00:00` | 0 | 0 | 3+22 |
| aiohttp-2026 | Make tests pass after year 2027 | 2027-05-31 10:00:06 | 2 | *found by trial: time read by C code* | 2 | 2 | 50+60 |
| arrow | Allow test failures on humanize month tests | 2020-07-07 00:00:00 | 2 | `abs(round((….replace(tzutc(), 0).replace(0) - combine(….date(), 00:00:` | 0 | 2 | 56+205 |
| botocore | Without this patch, at least 2 tests failed in 2020 | 2020-01-01 00:00:00 | 2 | `(now.replace(0, 0, 0, 0).replace(2020, 1, 1, 0, 0, 0, 0).replace(tzloc` | 2 | 2 | 13+383 |
| dateparser-january | use current year in test_search_dates_with_prepositions | 2026-01-01 00:00:00 | 243 | `now.replace(None).replace(1, 12, 0, 0, 0, 0, None, 0).replace(None).re` | 1 | 243 | 30+596 |
| dateparser-november | the test fails from 2027-01-01 | 2027-01-01 00:00:00 | 451 | `now.replace(9, 15, 0, 0, 0, 0, None, 0).replace(None).replace(zoneinfo` | 1 | 1 | 110+377 |
| dulwich | Make tests pass after 2023-03-30 | 2023-03-30 13:10:22 | 2 | *found by trial: time read by another program* | 2 | 2 | 42+58 |
| faker | ISSUE-1123 handle leap day year shifts | 2020-02-29 00:00:00 | 6 | `now.date().replace((now.date().year - 19))` | 0 | 0 | 19+221 |
| keystoneauth | Make tests pass in 2020 | 2019-12-31 23:58:10 | 2 | `now + 0:02:00 > 2020-01-01 00:00:10.000123` | 2 | 2 | 12+25 |
| keystonemiddleware | Make tests pass in 2022 | 2022-10-03 16:56:01 | 2 | `now + 0:02:00 > 2022-10-03 16:58:01` | 2 | 2 | 12+112 |
| khal | Make tests independent of current date | 2016-03-13 06:59:59 | 2 | `now < 2016-03-13 07:00:00` | 2 | 2 | 22+95 |
| mitmproxy | Fix tests after 2037 | 2037-07-15 00:00:00 | 1 | `now >= 2131228800` | 1 | 1 | 3+12 |
| parsedatetime | failed on June 30th after noon and […] on February 28th of a leap year | 2026-06-30 12:00:00 | 2 | `now < now.replace(6, 30, 12, 0, 0, 0, None, 0)` | 0 | 0 | 61+194 |
| PyGithub | Without this patch, tests fail after 2024-11-25 | 2024-11-25 00:59:42 | 1 | `now > 2024-11-25 00:59:42+00:00` | 1 | 1 | 12+40 |
| pysaml2-2020 | Allow tests to pass after 2020 | 2020-02-10 00:00:03 | 90 | `now.strftime('%Y-%m-%dT%H:%M:%SZ')` | 90 | 90 | 81+289 |
| pysaml2-2024 | Make tests pass after 2024 | 2020-02-10 09:59:30 | 2 | *found by trial* | 2 | 6 | 85+122 |
| python-keystoneclient | Without this patch, build failed after 2019-12-31 | 2019-12-31 23:58:10 | 19 | `now + 0:02:00 > 2020-01-01 00:00:10.000123` | 19 | 19 | 11+101 |
| python3-saml-august | tests: make tests pass in 2020 | 2020-06-17 14:59:14 | 14 | `(now - 1970-01-01 00:00:00) // 0:00:01 >= 1592405954` | 14 | 14 | 108+134 |
| python3-saml-may | Make tests pass in 2020 | 2020-03-05 18:19:42 | 15 | *found by trial* | 15 | 15 | 109+158 |
| tempora | Fix broken assumption for leap year | 2023-02-28 18:11:00 | 1 | `(now + 365 days, 5:49:00).replace(now.year)` | 0 | 0 | 14+77 |
| trustme | broke tests […] when running after 2038-01-01 | 2038-01-01 00:00:00 | 6 | `now <= 2038-01-01 00:00:00` | 6 | 6 | 16+17 |
| tuf-2026 | re-sign repository_data with an expiry in 2050 | 2030-01-01 00:00:00 | 28 | `now >= 2030-01-01 00:00:00+00:00` | 28 | 28 | 100+91 |
| urllib3 | expects the current date to be no more than two years in the future of RECENT_DATE | 2017-12-31 00:00:00 | 1 | `(now - 730 days, 0:00:00).date() < 2016-01-01` | 1 | 1 | 2+9 |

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

### Failures found in a current project

Repository of `dateparser` as of 28 December 2026 (commit `cd349a2`), scanned as if on 17 December:

`tests/test_search.py` builds a date with the current year, the month of April and **today's day** (line 3949). On a
31st, that makes a 31 April, which Python refuses: the whole file no longer loads, and its 733 tests are lost. The
tool announces 31 December 2026 as the first date, confirmed by runs without instrumentation. It then finds a second
defect of the same kind, line 678: on 29 February 2028, the file asks for a 29 February 2014.

Both defects are in that commit, and I have not reported them to the project. Three of the 733 tests, among those that
the computation does not cover, are only announced from the second date, which is too late. The scan took 46 minutes
([raw result](../bench/results/dateparser-cd349a2.json)).

## 2. Is it wrong on healthy projects?

The test suites of open-source projects, taken as they are, are scanned over ten years. The original suite is then
run **without the tool** at instants drawn at random. For each test, was the announced outcome right?

| Project | Tests | Already failing | No clock | Computed | In part | Tried | Changes | Predictions checked | Wrong | Suite (s) | Scan (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| apscheduler3 | 441 | 0 | 0 | 421 | 0 | 20 | 0 | 1684 | 0 | 1 | 22 |
| arrow | 1904 | 0 | 1845 | 24 | 27 | 8 | 0 | 7481 | 0 | 19 | 584 |
| babel | 8308 | 0 | 7001 | 24 | 1265 | 18 | 0 | 28101 | 0 | 17 | 3845 |
| cachetools | 500 | 0 | 490 | 0 | 0 | 10 | 0 | 1960 | 0 | 1 | 9 |
| croniter | 314 | 0 | 307 | 0 | 2 | 5 | 0 | 1228 | 0 | 3 | 106 |
| dateparser | 2920 | 0 | 2104 | 11 | 717 | 88 | 0 | 9714 | 0 | 21 | 1919 |
| dateutil | 5349 | 4 | 0 | 5314 | 5 | 26 | 0 | 21259 | 0 | 22 | 776 |
| flask | 494 | 0 | 459 | 0 | 34 | 1 | 0 | 1836 | 0 | 2 | 186 |
| holidays | 1512 | 0 | 1088 | 412 | 9 | 3 | 0 | 6018 | 0 | 9 | 299 |
| humanize | 911 | 0 | 0 | 910 | 0 | 1 | 0 | 3640 | 0 | 8 | 133 |
| itsdangerous | 297 | 0 | 297 | 0 | 0 | 0 | 0 | 1188 | 0 | 1 | 3 |
| jinja | 911 | 0 | 904 | 0 | 0 | 7 | 0 | 3616 | 0 | 3 | 49 |
| parsedatetime | 1744 | 0 | 1723 | 0 | 20 | 1 | 0 | 6892 | 0 | 9 | 180 |
| pyjwt | 500 | 0 | 470 | 2 | 25 | 3 | 0 | 1888 | 0 | 6 | 99 |
| python-jose | 470 | 1 | 457 | 0 | 11 | 1 | 0 | 1828 | 0 | 26 | 188 |
| schedule | 81 | 0 | 53 | 15 | 10 | 3 | 0 | 276 | 0 | 0 | 77 |
| vobject | 1513 | 3 | 1377 | 8 | 112 | 13 | 0 | 5540 | 0 | 32 | 2375 |
| werkzeug | 1031 | 0 | 993 | 0 | 6 | 32 | 0 | 3972 | 0 | 9 | 301 |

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

| Campaign | Functions tabulated | Table finished | Points checked | Wrong | Refused |
|---|---:|---:|---:|---:|---:|
| 1. Known | 14 | 14 | 1755 | 0 | 0 |
| 2. Unseen | 12 | 11 | 2601 | 0 | 4 |
| 3. Unseen | 31 | 22 | 8389 | 0 | 0 |

"Table finished" means that the two years are covered in less than 10 seconds (60 for the first campaign). Otherwise
the tool returns the beginning of the table and says that it is incomplete.

**These zeros are those of the final version.** On their first run, campaigns 2 and 3 each found real errors, told in
[how it works](how-it-works.md#the-delicate-part-the-borders). That is what they were for, and why a fourth one might
find more.

## 4. As a cache: against a lifetime chosen by hand

One request per second for 30 days, from 20 December 2026: 2,592,000 requests per function. For each way of keeping the
result: the number of **wrong answers** served, and the number of computations.

| Function | 1 minute | 1 hour | 1 day | Until midnight | `doomsdate` |
|---|---:|---:|---:|---:|---:|
| `holidays_working_day` | 266 / 43 200 | 16 196 / 720 | 388 796 / 30 | 0 / 31 | 0 / 12 |
| `croniter_next_run` | 59 / 43 200 | 3 599 / 720 | 86 399 / 30 | 126 000 / 31 | 0 / 13 |
| `dateutil_renewal` | 30 / 43 200 | 1 800 / 720 | 43 200 / 30 | 0 / 31 | 0 / 2 |
| `babel_date` | 885 / 43 200 | 53 985 / 720 | 1 295 985 / 30 | 0 / 31 | 0 / 31 |
| `arrow_in_paris` | 885 / 43 200 | 53 985 / 720 | 1 295 985 / 30 | 108 000 / 31 | 0 / 31 |
| `humanize_natural_day` | 0 / 43 200 | 0 / 720 | 0 / 30 | 0 / 31 | 0 / 1 |

The table also shows where the tool brings nothing: when the answer only changes at midnight, server time, "everything
expires at midnight" is as right and simpler. It is wrong, however, as soon as a time zone or an hour of the day is
involved (`croniter`, `arrow_in_paris`).

### What it costs

| Function | Normal call (µs) | First followed call (µs) | Answer from the cache (µs) |
|---|---:|---:|---:|
| `holidays_working_day` | 4.6 | 407.4 | 1.10 |
| `croniter_next_run` | 109.2 | 33516.0 | 1.07 |
| `dateutil_renewal` | 481.1 | 4376.4 | 1.12 |
| `babel_date` | 21.4 | 653.1 | 1.07 |
| `arrow_in_paris` | 19.1 | 836.2 | 1.07 |
| `humanize_natural_day` | 6.6 | 1101.4 | 1.09 |

For `croniter`, which looks for the next date day after day, the first call takes 5 to 60 ms depending on the day of the
request.

On a tight computing loop, an observed function runs about 7 times as slowly, and 2.2 times as slowly when called
directly afterwards.

A cache that answers in 1 µs is only of interest for functions slower than that, and whose answer lasts longer than the
interval between two requests.

## 5. Random programs

`bench/fuzz.py` makes programs that combine dates, time zones, strings, containers, loops, exceptions, classes. Each table
announced is compared with the truth, in particular on both sides of each change.

1,500 programs on the three versions of Python (seeds 800 to 802), 233,553 points compared: none wrong, no crash.

## 6. Random date bombs

The projects of part 1 were used to develop the tool. So `bench/bombs.py` makes new tests, by the hundred. Each one fails
when one, two or three circumstances drawn at random meet: a day of the week, a day of the month, an hour, a deadline, a
week 53, a list of holidays… The truth does not come from the tool: the same circumstances are evaluated hour by hour
over ten years, on ordinary dates.

Ten draws of 100 tests (seeds 100 to 109), of which 720 will fail one day and 280 never will:

| The test fails | Tests | `doomsdate` | One run 16 years later | Up to 100 evenly spaced dates |
|---|---:|---:|---:|---:|
| less than a day per year | 262 | 262 | 0 | 19 |
| up to a month per year | 305 | 305 | 10 | 213 |
| more often | 153 | 153 | 50 | 151 |
| **Total** | **720** | **720** | **60** | **383** |

All 720 are announced at the right hour, without false alarm.

**What this measure does not say.** I wrote the generator, and its circumstances are all Python that the tool can follow.
It measures the search for dates, not the encounter with unknown code. The generator was also used for development: an
earlier version found 141 failures out of 145 on the first draw, and the following draws showed five missed out of 756. The
report had flagged all of them as possible. The table comes from ten draws
made after those fixes, with seeds never used before.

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
| Test that sets its seed, yet reported as depending on chance: under some builds of Python 3.11, and everywhere with `numpy`, the state of the generators did not compare from one process to the next | promise lost, nothing wrong | the first run of our tests on GitHub's machines |
| Under Python 3.11, several threads entering the tool at once: Python itself could refuse, and the program got a `RuntimeError` | crash | the second run of our tests on GitHub's machines |
| Country that no longer changes its clocks: a run made after the last change also spoke for the years before | false assurance of `scan` | the random programs, once they were made to check the computations of `scan` too |

Almost everything was found by confronting the tool with code it had never seen, and almost nothing by its own tests.
Each defect was given a permanent test and, when possible, the random generator learnt to produce it. But the rule holds for
what comes next: **new code may still reveal a defect.**

What remains out of reach is in [the limits](limits.md).
