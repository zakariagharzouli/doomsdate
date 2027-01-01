# Prior art, and what is new here

The search was made with the intention of **refuting** the novelty: papers, repositories, products,
patents, and neighbouring vocabularies (time bomb, temporal validity, symbolic execution, abstract
interpretation, kinetic structures, incremental computation). For each source, the last column says
whether it was read or only glimpsed in search results. *([en français](fr/art-anterieur.md))*

## What already existed, with a close general idea

| Work | What it does | What separates it from `doomsdate` | Consulted |
|---|---|---|---|
| **Temporal Search**, Crandall, Wassermann, de Oliveira, Su, Wu, Chong, ASPLOS 2006 | Establishes the "timetable" of a computer worm. Finds the time counters in a virtual machine, then **formalises the very principle used here**: compute by precondition the range of instants where a same path is followed (20 to 28 February 2006 for Code Red, for instance), start again right after, and repeat. **The direct ancestor.** | The paper says these steps were done "by hand", on six worms, at machine level, without being able yet to follow a condition on the month or the year. It dates *paths*, not *returned values*; no cache, no tests, no ordinary libraries. | Introduction and formal part read |
| **Query results valid as time passes**, Mülle and Böhlen, ICDE 2020, arXiv 2001.05722 | SQL queries containing `now` return results that remain true as time goes by. | Same principle, for a relational algebra: each operator is redefined by hand. No arbitrary program. | Read |
| **Temporal filters** of Materialize and RisingWave (`mz_now()`); Jane Street's `Incremental.Clock` | Update a result at the exact moment when the clock changes it. | The computation has to be written in their language, in imposed forms. | Documentation read |
| **Kinetic data structures**, Basch, Guibas, Hershberger, 1997; **parametric search**, Megiddo, 1983 | A "certificate" stays true until a computed date; run an algorithm on an unknown input by solving its comparisons. **The theoretical roots of the method.** | Geometry and optimisation algorithms, designed one by one. | From memory |
| **Concolic execution** (DART, SAGE, KLEE, CrossHair for Python) | Follows a path, records its conditions, looks for others with a solver. | Looks for *one* input that reaches each path, not for **all** the dates that give a same result. CrossHair handles dates, but simulates `datetime` instead of following the real clock through unmodified libraries. **Direct borrowing**: to choose the dates to try, `scan` keeps the answers already obtained and changes the next one, as DART and SAGE do. | CrossHair's `timelib.py` read |
| **Path profiling for the year 2000**, Reps et al., 1997 | Compares the paths followed before and after a date. | Compares two chosen dates. | Abstract |
| **MineSweeper**, Brumley et al., 2008 | Finds the hidden conditions (time, network, keyboard) that trigger hostile software, by mixed execution, and an input that satisfies them. | Looks for *one* trigger, not for how long a result holds. | Abstract |
| Patent **US 9 536 091** (detection of time bombs) | Runs a suspicious program with accelerated or modified time. | Samples. | Title only |

## What people use today

| Tool | Limit |
|---|---|
| `freezegun`, `time-machine`, `libfaketime` | Put the program at **one** date that you choose. |
| openSUSE's builds "16 years later" (reproducible-builds) | Very effective, a single date: a test that fails on 29 February, or only in December, slips through, and you do not learn *when* it will break. |
| Scripts that try a few dates, such as the "date bombs" tool described on dev.to (read): 1, 2, 3, 4, 5, 9, 30 and 100 days later | Same remark, with more dates. You know *that* a test will break, not when nor because of which condition. |
| **ChaosAPI**, Yuan, Lin, Shi, OOPSLA 2026 (abstract and passages on time read) | Perturbs the clock and other Java functions to reveal flaky tests. Tries values chosen in advance, the year 3000 for example. Same remark. |
| Fake clocks that are advanced between two readings: Coder's [Quartz](https://coder.com/blog/introducing-quartz) for Go, `AutoAdvanceAmount` of `FakeTimeProvider` for .NET (glimpsed in search results) | Let you **write** a test where midnight falls between two readings, provided that you thought of it and designed the program to accept that clock. They do not tell which existing tests are exposed, nor at which instant. |
| Flaky test finders: [FlakeRake](https://people.cs.gmu.edu/~winglam/publications/2024/RahmanETAL24FlakeRake.pdf) (2024) inserts pauses, [Shaker](https://cin.ufpe.br/~damorim/publications/Silva_ETAL_ICSME20.pdf) (2020) loads the machine (glimpsed in search results) | Change the **duration** between two readings, not what time it is: one more pause shows the effect of midnight only if midnight is near. |
| [thoughtbot's script](https://thoughtbot.com/blog/your-flaky-tests-might-be-time-dependent) that runs the suite at each hour of the day (glimpsed) | Twenty-four tries, to find tests that depend on the hour. Same remark as for dates. |
| Deterministic simulation (FoundationDB, Antithesis; from memory) | Can make the clock jump at random during a run. It has to hit the right instant between the right two readings. |
| `cachetools.TLRUCache`, [`temporal-cache`](https://temporal-cache.readthedocs.io/), `expcache`, HTTP `max-age` headers | The lifetime is **declared** by the programmer; the aim here is to derive it. |

## What seems new

The **principle** is not: computing until when a path remains followed, then jumping to the next one,
is written in so many words in *Temporal Search*, in 2006. I found it again by another reasoning
before I could read the whole paper, which gives me no right over it.

None of the sources consulted, however, brings these three points together. They are the
contribution claimed here:

1. **for an ordinary Python function, unmodified third-party libraries included, return with the
   value the interval of call instants where it stays the same**, automatically, without annotation
   or special language;
2. derive from it **a table of future results with as many runs as behaviours**, and be able to say
   when the table is incomplete;
3. apply it to **an existing test suite**: the list of failures to come with the instant, the
   condition and the line, confirmed by runs without instrumentation, and the count of what is
   computed or only tried. To which are added the tests that fail only if a computed instant
   (midnight, most often) falls between two of their clock readings. I found no tool that looks for
   those by itself, but only five searches were made on this point; papers on flaky tests do list
   time among the causes.

Two technical choices make this possible, and I did not find them elsewhere for the clock:

- **solving a condition by running Python's real operations again** at other instants, instead of
  translating them into logic. The calendar, the time zones and their exceptions do not have to be
  modelled, which was the main obstacle named by the 2006 paper;
- **values made so that C code cannot read them silently**: as soon as the time leaves what is
  followed, the promise is reduced instead of becoming wrong.

So this is a new **capability** built on a known idea, not a new idea. Looking for time bombs is
twenty years old; execution guided by constraints is older still.

## What is not proved

A search does not prove an absence. An in-house tool, an unindexed thesis or a paper with another
vocabulary may exist. *MineSweeper* was only seen as an abstract and patent US 9 536 091 by its title;
Crandall's thesis (2007), which extends the paper, is no longer at its known address and could not be
read.
