"""Scan the test suites of real projects, and check every prediction.

For each project of ``corpus.json``: clone, install in its own environment, scan,
then run the *untouched* suite at random future dates and compare each outcome
with the one announced.  The same runs tell what sampling dates would have found.

    python bench/corpus.py --work DIR [--jobs 4] [--only name,name] [--dates 4]
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

from ephemerides.scan import GOOD, ScanError, Scanner, when  # noqa: E402

RESULTS = os.path.join(HERE, "results")
ENV = {**os.environ, "SETUPTOOLS_SCM_PRETEND_VERSION": "99.0", "UV_LINK_MODE": "hardlink",
       "GIT_TERMINAL_PROMPT": "0", "UV_NO_PROGRESS": "1"}
for _name in list(ENV):  # what installs and tests run here is not ours
    if re.search("TOKEN|SECRET|PASSWORD|CREDENTIAL|ACCESS_KEY|AWS_", _name, re.I):
        del ENV[_name]


def sh(cmd: list[str], cwd: str | None = None, timeout: float = 400, check: bool = True) -> str:
    p = subprocess.run(cmd, cwd=cwd, timeout=timeout, capture_output=True, text=True, env=ENV,
                       stdin=subprocess.DEVNULL)
    if check and p.returncode:
        raise RuntimeError(f"{' '.join(cmd)[:200]}\n{p.stderr[-1500:]}{p.stdout[-500:]}")
    return p.stdout


def prepare(p: dict, work: str) -> tuple[str, str]:
    src, env = os.path.join(work, p["name"]), os.path.join(work, p["name"] + ".venv")
    if not os.path.isdir(src):
        ref = ["--branch", p["ref"]] if p.get("ref") else []
        sh(["git", "clone", "-q", "--depth", "1", *ref, f"https://github.com/{p['repo']}", src])
    py = os.path.join(env, "bin", "python")
    if not os.path.exists(os.path.join(env, "ready")):
        sh(["uv", "venv", "-q", "--clear", "--python", p.get("python", "3.12"), env])
        pip = ["uv", "pip", "install", "-q", "--python", py]
        extras = "test,tests,testing,dev,develop"
        if p.get("extras"):
            extras += "," + p["extras"]
        if p.get("editable", True):
            try:
                sh([*pip, "-e", f".[{extras}]"], src)
            except RuntimeError:
                sh([*pip, "-e", "."], src)
        text = ""
        if os.path.exists(os.path.join(src, "pyproject.toml")):
            with open(os.path.join(src, "pyproject.toml"), encoding="utf-8") as f:
                text = f.read()
        if "[dependency-groups]" in text:
            for g in ("test", "tests", "testing", "dev"):
                if re.search(rf"^{g}\s*=", text.partition("[dependency-groups]")[2], re.M):
                    sh([*pip, "--group", g], src, check=False)
        files = [f for pat in ("*test*req*.txt", "*req*test*.txt", "*req*dev*.txt", "*dev*req*.txt",
                               "requirements/test*.txt", "requirements/dev*.txt", "tests/requirements*.txt",
                               "test/requirements*.txt")
                 for f in glob.glob(os.path.join(src, pat))]
        for f in sorted(set(files)):
            sh([*pip, "-r", f], os.path.dirname(f), check=False)
        sh([*pip, "pytest>=7", "setuptools<81", *p.get("extra", [])], src)
        open(os.path.join(env, "ready"), "w").close()
    if p.get("build") and not os.path.exists(os.path.join(env, "built")):  # data its releases contain, not its sources
        sh(["bash", "-ec", p["build"].replace("PYTHON", py)], src)
        open(os.path.join(env, "built"), "w").close()
    return src, py


def study(p: dict, work: str, dates: int, seed: int) -> dict:
    out: dict = {"name": p["name"], "repo": p["repo"]}
    src, py = prepare(p, work)
    out["commit"] = sh(["git", "rev-parse", "HEAD"], src).strip()
    keep = os.path.join(work, p["name"] + ".scan")
    shutil.rmtree(keep, ignore_errors=True)
    command = ["unshare", "-n", py, os.path.join(HERE, "isolated.py"), py, "-m", "pytest", "-q",
               "-p", "no:randomly", *p.get("args", [])]
    s = Scanner(command, cwd=src, years=10, max_runs=p.get("max_runs", 30), keep=keep,
                timeout=p.get("timeout", 300))
    begin = time.monotonic()
    report = s.scan()
    out["scan"] = report.as_json()
    out["scan"]["wall"] = round(time.monotonic() - begin, 1)
    out["text"] = str(report)

    # Predictions against reality, and sampling as a detection method.
    rng = random.Random(f"{seed}{p['name']}")
    span = s.hi - s.lo
    points = [s.lo + int((i + rng.random()) * span / dates) for i in range(dates)]
    out["checks"], sampled = [], {}
    for x in points:
        t0 = time.monotonic()
        real = s.run("plain", x)["tests"]
        row = {"date": when(x).isoformat(), "seconds": round(time.monotonic() - t0, 1), "tests": 0,
               "predicted": 0, "wrong": [], "opaque": 0, "opaque_wrong": [], "failing": []}
        for name, t in real.items():
            if s.today.get(name) not in GOOD:
                continue
            fine = t["outcome"] in GOOD
            row["tests"] += 1
            if not fine:
                row["failing"].append(name)
                sampled.setdefault(name, x)
            test = s.tests.get(name)
            if test is None or test.conflicts:
                continue
            hit = next((q for q in test.pieces() if q[0] <= t["start"] < q[1]), None)
            if hit is None:
                continue
            kind = "opaque" if test.opaque else "predicted"
            row[kind] += 1
            if (hit[2].outcome in GOOD) != fine:
                row["wrong" if kind == "predicted" else "opaque_wrong"].append([name, t["error"][:300]])
        out["checks"].append(row)
    out["found_by_sampling"] = {n: when(x).isoformat() for n, x in sampled.items()}
    return out


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--work", required=True)
    a.add_argument("--jobs", type=int, default=4)
    a.add_argument("--only")
    a.add_argument("--dates", type=int, default=4)
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--redo", action="store_true")
    a.add_argument("--results", default=RESULTS)
    a.add_argument("--corpus", default=os.path.join(HERE, "corpus.json"))
    args = a.parse_args()
    with open(args.corpus, encoding="utf-8") as f:
        projects = json.load(f)
    if args.only:
        names = args.only.split(",")
        projects = [p for p in projects if p["name"] in names]
    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.results, exist_ok=True)

    def one(p: dict) -> None:
        path = os.path.join(args.results, p["name"] + ".json")
        if os.path.exists(path) and not args.redo:
            return
        begin = time.monotonic()
        try:
            res = study(p, args.work, args.dates, args.seed)
        except (ScanError, RuntimeError, subprocess.TimeoutExpired) as e:
            res = {"name": p["name"], "repo": p["repo"], "skipped": str(e)[-1500:]}
        except Exception:  # noqa: BLE001 - a bug of ours: keep it visible
            res = {"name": p["name"], "repo": p["repo"], "crash": traceback.format_exc()[-3000:]}
        res["total_seconds"] = round(time.monotonic() - begin, 1)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, ensure_ascii=False)
        print(summary(res), flush=True)

    with ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(one, projects))


def summary(r: dict) -> str:
    if "skipped" in r or "crash" in r:
        why = (r.get("crash") or r.get("skipped") or "").strip().splitlines()
        return f"{r['name']:22} {'CRASH' if 'crash' in r else 'skipped'}: {why[-1][:150] if why else ''}"
    s = r["scan"]
    checks = r["checks"]
    return (f"{r['name']:22} {s['tests']:5} tests  today✗{s['failing_today']:4}  change {len(s['changes']):3} "
            f"(conf {sum(c['confirmed'] is True for c in s['changes'])}, not {sum(c['confirmed'] is False for c in s['changes'])})  "
            f"blind {s['never_look_at_the_clock']} proved {s['proved_over_whole_period']} partial {len(s['partially_proved'])} "
            f"sampled {len(s['sampled_only'])} unfollowed {len(s['not_followable'])}  runs {s['runs']['observe']}+{s['runs']['plain']} "
            f"{s['wall']:.0f}s (suite {s['suite_seconds']:.0f}s)  predictions {sum(c['predicted'] for c in checks)} "
            f"wrong {sum(len(c['wrong']) for c in checks)} opaque {sum(c['opaque'] for c in checks)}/{sum(len(c['opaque_wrong']) for c in checks)}  "
            f"sampling finds {len(r['found_by_sampling'])}")


if __name__ == "__main__":
    main()
