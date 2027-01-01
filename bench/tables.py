"""Tables of ``docs/results.md`` from what the other programs recorded.

    python bench/tables.py retro | corpus | libraries | ttl | costs
"""

from __future__ import annotations

import glob
import json
import os
import sys
from datetime import datetime

RESULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")


def load(folder: str) -> list[dict]:
    out = []
    for path in sorted(glob.glob(os.path.join(RESULTS, folder, "*.json")), key=str.lower):
        with open(path, encoding="utf-8") as f:
            out.append(json.load(f))
    return out


def instant(text: str) -> str:
    return datetime.fromisoformat(text).strftime("%Y-%m-%d %H:%M:%S")


def contradictions(r: dict, bad: list[dict]) -> tuple[int, list[str]]:
    """Announcements against the runs of the whole suite, without the tool, at evenly spaced dates."""
    n, wrong = 0, []
    runs = {datetime.fromisoformat(k): set(v) for k, v in r["spaced"].items()}
    for c in bad:
        last, start = map(datetime.fromisoformat, c["between"])
        end = c["until"] or c["over_by"]
        for at, failed in runs.items():
            if at < last and not c["by_chance_before"]:
                expected = False
            elif at > start and (end is None or c["until"] and at < datetime.fromisoformat(end)):
                expected = True
            else:
                continue  # nothing was said about that date
            n += 1
            if (c["test"] in failed) != expected:
                wrong.append(f"{r['name']} `{c['test']}` {at:%Y-%m-%d} : {'fails' if c['test'] in failed else 'passes'}")
    return n, wrong


def crossings(rows: list[dict]) -> None:
    """Tests that fail when midnight, or another instant, falls between two of their clock readings."""
    found = [(r["name"], t) for r in rows if "scan" in r
             for t in r["scan"]["fail_when_an_instant_passes_during_the_test"]]
    print(f"\n{len(found)} tests fail if an instant passes while they run:")
    for name, t in found:
        print(f"- {name} `{t['test']}` : {instant(t['seen_at'])}, `{t['condition'][:80]}`, "
              f"{'since the loading of the file' if t['since_loading'] else 'between two readings'}, "
              f"gap {t['width_seconds']} s, such an instant every {t['mean_period_seconds'] / 3600:.0f} h")


def retro(folder: str = "retro") -> None:
    print("| Project | Written by the author of the repair | Announced 180 days earlier | Tests | Cause given "
          "| +16 years | Evenly spaced | Runs |")
    print("|---|---|---|---:|---|---:|---:|---:|")
    impossible: list[dict] = []
    doubt: list[tuple[str, str]] = []
    compared, against, silent, chance = 0, [], [], []
    for r in load(folder):
        if "impossible" in r:
            impossible.append(r)
            continue
        s = r["scan"]
        bad = [c for c in s["changes"] if c["after"] not in ("passed", "skipped", "xfailed")]
        doubt += [(r["name"], c["test"]) for c in bad if c["confirmed"] is False]  # the report sets them apart
        bad = [c for c in bad if c["confirmed"] is not False]
        found = {c["test"] for c in bad}
        spaced = {t for tests in r["spaced"].values() for t in tests}
        first = min(bad, key=lambda c: c["from"], default=None)
        when = instant(first["from"]) if first else "nothing"
        why = f"`{first['condition'][:70]}`" if first and first["condition"] else "*found by trial*" if first else ""
        print(f"| {r['name']} | {r['said']} | {when} | {len(found)} | {why.replace('|', '¦')} | {len(r['plus16'])} "
              f"| {len(spaced)} | {s['runs']['observe']}+{s['runs']['plain']} |")
        n, wrong = contradictions(r, bad)
        compared, against = compared + n, against + wrong
        for t in sorted((set(r["plus16"]) | spaced) - found):
            (chance if t in s["unstable"] else silent).append(f"{r['name']} `{t}`")
    print(f"\n{compared} predictions on these tests compared with the evenly spaced runs, {len(against)} contradicted:")
    print("\n".join(f"- {x}" for x in against))
    print(f"\n{len(silent)} tests failed at those dates unannounced; {len(chance)} reported as failing by chance:")
    print("\n".join(f"- {x}" for x in silent + chance) + "\n")
    for name, test in doubt:
        print(f"- set apart, because contradicted by the runs without the tool: {name}, `{test}`")
    crossings(load(folder))
    for r in impossible:
        print(f"- {r['name']} : {r['impossible'].strip().splitlines()[-1][:200]}")


def corpus() -> None:
    rows, out = [r for r in load("corpus")], []
    good = [r for r in rows if "scan" in r]
    total = dict.fromkeys(("tests", "blind", "proved", "partial", "sampled", "unfollowed", "predicted", "wrong",
                           "opaque", "opaque_wrong", "observe", "plain"), 0)
    print("| Project | Tests | Already failing | No clock | Computed | In part | Tried | Changes | Predictions checked | Wrong "
          "| Suite (s) | Scan (s) |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in good:
        s, c = r["scan"], r["checks"]
        n = {"tests": s["tests"], "blind": s["never_look_at_the_clock"], "proved": s["proved_over_whole_period"],
             "partial": len(s["partially_proved"]), "sampled": len(s["sampled_only"]),
             "unfollowed": len(s["not_followable"]), "predicted": sum(x["predicted"] for x in c),
             "wrong": sum(len(x["wrong"]) for x in c), "opaque": sum(x["opaque"] for x in c),
             "opaque_wrong": sum(len(x["opaque_wrong"]) for x in c), "observe": s["runs"]["observe"],
             "plain": s["runs"]["plain"]}
        for k, v in n.items():
            total[k] += v
        out += [(r["name"], x) for x in s["changes"]]
        print(f"| {r['name']} | {n['tests']} | {s['failing_today']} | {n['blind']} | {n['proved']} | {n['partial']} "
              f"| {n['sampled'] + n['unfollowed']} | {len(s['changes'])} | {n['predicted']} | {n['wrong']} "
              f"| {s['suite_seconds']:.0f} | {s['wall']:.0f} |")
    print(f"\n{len(good)} projects, {total}")
    print("\nChanges announced:\n")
    for name, x in sorted(out, key=lambda p: p[1]["from"]):
        print(f"- {instant(x['from'])} — {name} `{x['test']}` : {x['before']} → {x['after']}, "
              f"`{(x['condition'] or 'found by trial')[:90]}`, "
              f"{'confirmed' if x['confirmed'] else 'NOT confirmed' if x['confirmed'] is False else 'not checked'}")
    crossings(good)
    for r in rows:
        if "scan" not in r:
            why = (r.get("crash") or r.get("skipped") or "").strip().splitlines()
            print(f"- left out: {r['name']} ({'defect of our tool: ' if 'crash' in r else ''}"
                  f"{why[-1][:140] if why else '?'})")


def lines(name: str) -> list[list[str]]:
    with open(os.path.join(RESULTS, name), encoding="utf-8") as f:
        return [line.split() for line in f]


def libraries() -> None:
    print("| Campaign | Functions tabulated | Table finished | Points checked | Wrong | Refused |")
    print("|---|---:|---:|---:|---:|---:|")
    for title, name in (("1. Known", "libraries.txt"), ("2. Unseen", "unseen.txt"), ("3. Unseen", "third.txt")):
        rows = [w for w in lines(name) if len(w) == 7 and w[-1] in ("True", "False")]
        refused = sum("refused:" in w for w in lines(name))
        print(f"| {title} | {len(rows)} | {sum(w[-1] == 'True' for w in rows)} | {sum(int(w[4]) for w in rows)} "
              f"| {sum(int(w[5]) for w in rows)} | {refused} |")


CACHES = ["1 minute", "1 hour", "1 day", "midnight", "doomsdate"]


def ttl() -> None:
    table: dict[str, dict[str, str]] = {}
    for w in lines("ttl.txt"):
        cache = " ".join(w[1:-2])
        if cache in CACHES:
            table.setdefault(w[0], {})[cache] = f"{int(w[-2]):_} / {int(w[-1]):_}".replace("_", " ")
    print("| Function | 1 minute | 1 hour | 1 day | Until midnight | `doomsdate` |")
    print("|---|---:|---:|---:|---:|---:|")
    for name, row in table.items():
        print(f"| `{name}` | " + " | ".join(row[c] for c in CACHES) + " |")


def costs() -> None:
    rows = lines("ttl.txt")
    start = next(i for i, w in enumerate(rows) if w[-1:] == ["(µs)"])
    print("| Function | Normal call (µs) | First followed call (µs) | Answer from the cache (µs) |")
    print("|---|---:|---:|---:|")
    for w in rows[start + 1:]:
        if len(w) == 4:
            print(f"| `{w[0]}` | {w[1]} | {w[2]} | {w[3]} |")


if __name__ == "__main__":
    {f.__name__: f for f in (retro, corpus, libraries, ttl, costs)}[sys.argv[1]](*sys.argv[2:])
