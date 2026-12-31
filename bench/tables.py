"""Tables of ``docs/resultats.md`` from what ``retro.py`` and ``corpus.py`` recorded.

    python bench/tables.py retro | corpus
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


def retro() -> None:
    print("| Projet | Écrit par l'auteur de la réparation | Annoncé 180 jours plus tôt | Tests | Cause désignée "
          "| +16 ans | Dates régulières | Exécutions |")
    print("|---|---|---|---:|---|---:|---:|---:|")
    impossible = []
    for r in load("retro"):
        if "impossible" in r:
            impossible.append(r)
            continue
        s = r["scan"]
        bad = [c for c in s["changes"] if c["after"] not in ("passed", "skipped", "xfailed")]
        found = {c["test"] for c in bad}
        spaced = {t for tests in r["spaced"].values() for t in tests}
        first = min(bad, key=lambda c: c["from"], default=None)
        when = instant(first["from"]) if first else "rien"
        why = f"`{first['condition'][:70]}`" if first and first["condition"] else "trouvé par essais" if first else ""
        print(f"| {r['name']} | {r['said']} | {when} | {len(found)} | {why.replace('|', '¦')} | {len(r['plus16'])} "
              f"| {len(spaced)} | {s['runs']['observe']}+{s['runs']['plain'] - len(r['spaced']) - 1} |")
        for title, others in (("+16", set(r["plus16"])), ("dates régulières", spaced)):
            if others - found:
                print(f"  MISSED {r['name']}: {title} finds {sorted(others - found)[:5]}", file=sys.stderr)
        if bad and not all(c["confirmed"] for c in bad):
            print(f"  NOT CONFIRMED {r['name']}: {[c['test'] for c in bad if not c['confirmed']][:5]}", file=sys.stderr)
    print()
    for r in impossible:
        print(f"- {r['name']} : {r['impossible'].strip().splitlines()[-1][:200]}")


def corpus() -> None:
    rows, out = [r for r in load("corpus")], []
    good = [r for r in rows if "scan" in r]
    total = dict.fromkeys(("tests", "blind", "proved", "partial", "sampled", "unfollowed", "predicted", "wrong",
                           "opaque", "opaque_wrong", "observe", "plain"), 0)
    print("| Projet | Tests | Hors date | Calculés | En partie | Essayés | Changements | Prévisions vérifiées | Fausses "
          "| Suite (s) | Parcours (s) |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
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
        print(f"| {r['name']} | {n['tests']} | {n['blind']} | {n['proved']} | {n['partial']} "
              f"| {n['sampled'] + n['unfollowed']} | {len(s['changes'])} | {n['predicted']} | {n['wrong']} "
              f"| {s['suite_seconds']:.0f} | {s['wall']:.0f} |")
    print(f"\n{len(good)} projets, {total}")
    print("\nChangements annoncés :\n")
    for name, x in sorted(out, key=lambda p: p[1]["from"]):
        print(f"- {instant(x['from'])} — {name} `{x['test']}` : {x['before']} → {x['after']}, "
              f"`{(x['condition'] or 'trouvé par essais')[:90]}`, "
              f"{'confirmé' if x['confirmed'] else 'NON confirmé' if x['confirmed'] is False else 'non vérifié'}")
    for r in rows:
        if "scan" not in r:
            why = (r.get("crash") or r.get("skipped") or "").strip().splitlines()
            print(f"- écarté : {r['name']} ({'défaut de notre outil : ' if 'crash' in r else ''}"
                  f"{why[-1][:140] if why else '?'})")


if __name__ == "__main__":
    {"retro": retro, "corpus": corpus}[sys.argv[1]]()
