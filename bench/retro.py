"""Would the scanner have announced date failures that really had to be repaired?

``retro.json`` lists commits, found by searching the history of open-source
projects, whose authors say that they repair tests that pass today and fail at
another date.  For each: take the project just *before* the repair, pretend to
be 180 days before it, scan, and compare with what the author wrote.

The other methods get the same project: one run 16 years ahead (the practice of
openSUSE's reproducible-builds work, which found many of these), and as many
untouched runs at evenly spaced dates as the scan used in all.

    python bench/retro.py --work DIR [--jobs 3] [--only name,name] [--prepare]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from corpus import RESULTS, sh  # noqa: E402

from ephemerides.scan import DAY, GOOD, Scanner, when  # noqa: E402


def prepare(p: dict, work: str) -> tuple[str, str]:
    src, env = os.path.join(work, p["name"]), os.path.join(work, p["name"] + ".venv")
    if not os.path.isdir(src):
        tmp = src + ".tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        sh(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", f"https://github.com/{p['repo']}", tmp])
        sh(["git", "checkout", "-q", p["fix"] + "^"], tmp)
        if os.path.exists(os.path.join(tmp, ".gitmodules")):
            sh(["git", "submodule", "update", "-q", "--init", "--depth", "1"], tmp, check=False)
        os.rename(tmp, src)
    py = os.path.join(env, "bin", "python")
    if not os.path.exists(os.path.join(env, "ready")):
        sh(["uv", "venv", "-q", "--clear", "--python", p.get("python", "3.12"), env])
        pip = ["env", *(f"{k}={v}" for k, v in p.get("env", {}).items()),
               "uv", "pip", "install", "-q", "--python", py]
        if p.get("newer"):
            pip += ["--exclude-newer", p["newer"]]
        extra = [x for e in p.get("extra", []) for x in (e.split() if e.startswith("-r") else [e])]
        sh([*pip, "pytest>=7", *([] if any(e.startswith("setuptools") for e in extra) else ["setuptools<81"]),
            "wheel"], src)
        if p.get("editable", True):
            try:
                sh([*pip, "-e", "."], src)
            except RuntimeError:
                sh([*pip, "--no-build-isolation", "-e", "."], src)
        for e in ([extra] if any(x == "-r" for x in extra) else [[x] for x in extra]):
            sh([*pip, *e], src, check=False)
        if p.get("compat") or p.get("path"):
            site = sh([py, "-c", "import site; print(site.getsitepackages()[0])"]).strip()
            shutil.copy(os.path.join(HERE, "compat_names.py"), site)
            with open(os.path.join(site, "retro.pth"), "w", encoding="utf-8") as f:
                f.write("import compat_names\n" if p.get("compat") else os.path.join(src, p["path"]) + "\n")
        open(os.path.join(env, "ready"), "w").close()
    return src, py


def study(p: dict, work: str, before: dict | None = None) -> dict:
    out: dict = {"name": p["name"], "repo": p["repo"], "fix": p["fix"], "said": p["said"]}
    src, py = prepare(p, work)
    fixed = datetime.fromisoformat(sh(["git", "log", "-1", "--format=%cI", p["fix"]], src).strip())
    start = (fixed - timedelta(days=p.get("before", 180))).replace(hour=12, minute=0, second=0)
    out["repaired"], out["from"] = fixed.isoformat(), start.isoformat()
    out["touched"] = [f for f in sh(["git", "show", "--name-only", "--format=", p["fix"]], src).split("\n") if f]
    keep = os.path.join(work, p["name"] + ".scan")
    shutil.rmtree(keep, ignore_errors=True)
    command = ["unshare", "-n", py, os.path.join(HERE, "isolated.py"), py, "-m", "pytest", "-q",
               "-p", "no:randomly", *p.get("args", [])]
    s = Scanner(command, cwd=src, years=p.get("years", 10), max_runs=30, keep=keep, timeout=300, start=start)
    begin = time.monotonic()
    report = s.scan()
    out["scan"], out["text"] = report.as_json(), str(report)
    out["scan"].update(wall=round(time.monotonic() - begin, 1), runs=dict(s.runs), log=list(s.log))

    def failing(at: int) -> list[str]:
        tests = s.run("plain", at)["tests"]
        return sorted(n for n, t in tests.items() if s.today.get(n) in GOOD and t["outcome"] not in GOOD)

    used = min(100, sum(s.runs.values()))  # whole suites, when most of ours ran a few tests: generous
    before = before or {}  # the tool has no part in these runs: those already made at the same dates still stand
    same = before.get("from") == out["from"] and before.get("scan", {}).get("failing_today") == report.failing
    known = before["spaced"] if same else {}
    out["plus16"] = before["plus16"] if known else failing(s.lo + int(16 * 365.2425 * DAY))
    span = s.hi - s.lo
    dates = [s.lo + int((i + 1) * span / (used + 1)) for i in range(used)]
    out["spaced"] = {d: known[d] if d in known else failing(x) for x in dates for d in [when(x).isoformat()]}
    return out


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--work", required=True)
    a.add_argument("--jobs", type=int, default=3)
    a.add_argument("--cases", default=os.path.join(HERE, "retro.json"))
    a.add_argument("--only")
    a.add_argument("--prepare", action="store_true", help="only clone and install")
    a.add_argument("--redo", action="store_true")
    a.add_argument("--results", default=os.path.join(RESULTS, "retro"))
    o = a.parse_args()
    os.makedirs(o.work, exist_ok=True)
    os.makedirs(o.results, exist_ok=True)
    with open(o.cases, encoding="utf-8") as f:
        cases = json.load(f)
    if o.only:
        cases = [c for c in cases if c["name"] in o.only.split(",")]

    def one(p: dict) -> None:
        path = os.path.join(o.results, p["name"] + ".json")
        if os.path.exists(path) and not o.redo and not o.prepare:
            return
        t0 = time.monotonic()
        try:
            if p.get("impossible"):
                raise RuntimeError(p["impossible"])
            if o.prepare:
                src, py = prepare(p, o.work)
                text = sh([py, "-m", "pytest", "-q", "-p", "no:randomly", *p.get("args", [])], src, check=False,
                          timeout=300)
                print(f"{p['name']:24} {time.monotonic() - t0:4.0f}s  {(text.strip().splitlines() or ['?'])[-1][:150]}",
                      flush=True)
                return
            before = None
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    before = json.load(f)
            r = study(p, o.work, before)
        except Exception as e:  # noqa: BLE001
            print(f"{p['name']:24} IMPOSSIBLE {type(e).__name__}: {str(e).strip().splitlines()[-1][:300]}", flush=True)
            if not o.prepare:
                r = {"name": p["name"], "repo": p["repo"], "fix": p["fix"], "said": p["said"],
                     "impossible": "".join(traceback.format_exception_only(e))[-1500:]}
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(r, f, indent=1)
            return
        with open(path, "w", encoding="utf-8") as f:
            json.dump(r, f, indent=1, ensure_ascii=False)
        first = [f"{c['from'][:16]} {c['test'][-50:]}" for c in r["scan"]["changes"][:3]]
        print(f"{p['name']:24} {r['scan']['wall']:5.0f}s said: {p['said'][:50]!r}  announced {len(r['scan']['changes'])}: "
              f"{'; '.join(first)}", flush=True)

    with ThreadPoolExecutor(o.jobs) as ex:
        list(ex.map(one, cases))


if __name__ == "__main__":
    main()
