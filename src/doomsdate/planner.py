"""Finite calendar probes, with optional native JavaScript date calculations."""

from __future__ import annotations

import calendar
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

from .runner import DAY, HOUR, SECOND, calendar_points, when

JS = {"node", "jest", "vitest"}
IGNORE = {"node_modules", "dist", "build", "coverage", "vendor", "target", "venv", "__pycache__"}
EXTENSIONS = {".js", ".cjs", ".mjs", ".jsx", ".ts", ".cts", ".mts", ".tsx"}


def source_dates(cwd, command, adapter, lo, hi):
    """Bound planner input, preferring explicit files and test suites."""
    sources = {}
    files = set()
    truncated = False
    for root, dirs, names in os.walk(cwd):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in IGNORE)
        for name in sorted(names):
            p = Path(root) / name
            if p.suffix in EXTENSIONS and not name.endswith(".min.js") and not p.is_symlink() and p.is_file():
                files.add(p.relative_to(cwd).as_posix())
        if len(files) > 5000:
            truncated = True
            break
    explicit = {Path(arg).as_posix() for arg in command[1:]}

    def rank(name):
        return (name not in explicit, not any(k in name.lower() for k in ("test", "spec")), name)

    remaining = 4_000_000
    for name in sorted(files, key=rank):
        path = cwd / name
        size = path.stat().st_size
        if size > min(remaining, 512_000):
            truncated = True
            continue
        remaining -= size
        sources[name] = path.read_text(encoding="utf-8", errors="replace")
    if not sources:
        return [], truncated
    node = command[0] if adapter == "node" else "node"
    data = json.dumps({"lo": lo // 1000, "hi": hi // 1000, "sources": list(sources.items())})
    result = subprocess.run(
        [node, str(Path(__file__).with_name("calendar.cjs"))],
        input=data,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
        cwd=cwd,
    )
    hints = json.loads(result.stdout)
    return hints, truncated or len(hints) >= 4096


def make_plan(start, years, count, dates, *, cwd=None, command=(), adapter=None):
    lo = int(start.timestamp() * SECOND)
    hi = lo + int(years * 365.2425 * DAY)
    if dates:
        points = [int(x.timestamp() * SECOND) for x in dates]
        if any(not lo < x < hi for x in points):
            raise ValueError("each --at must be inside the horizon and after --from")
        return sorted({lo, *points}), {"method": "explicit", "hints": []}

    first, last = when(lo).year, when(hi).year
    leaps = []
    for year in range(first, last + 1):
        if calendar.isleap(year):
            point = int(datetime(year, 2, 29, 0, 30).timestamp()) * SECOND
            if lo < point < hi:
                leaps.append(point)
    new_year = int(datetime(first + 1, 1, 1, 0, 30).timestamp()) * SECOND
    hints, truncated = [], False
    if adapter in JS:
        hints, truncated = source_dates(cwd, command, adapter, lo, hi)
    direct = [h["ms"] * 1000 for h in hints if h["kind"] != "adjacent"]
    adjacent = [h["ms"] * 1000 for h in hints if h["kind"] == "adjacent"]
    # Reserve the far end of the horizon even on a tiny sample budget.
    # Leave room for process startup. Fill uncovered years before using
    # several nearby month boundaries from the same year.
    end = hi - min(HOUR, (hi - lo) // 2)
    priority = [end] + direct + leaps[:1] + [new_year] + leaps[1:]
    covered = {when(t).year for t in priority if lo < t < hi}
    years_left = set(range(first + 1, last + 1)) - covered
    covered.add(first)
    while years_left:
        year = max(years_left, key=lambda y: (min(abs(y - x) for x in covered), -y))
        priority.append(int(datetime(year, 1, 1, 0, 30).timestamp()) * SECOND)
        covered.add(year)
        years_left.remove(year)
    # The transition out of a 28-day February is a separate boundary.
    # Preserve it before spending spare samples on January 29, 30 and 31.
    for year in range(first, last + 1):
        march = int(datetime(year, 3, 1, 0, 30).timestamp()) * SECOND
        if not calendar.isleap(year) and lo < march < hi:
            priority.extend([march, int(datetime(year, 2, 28, 12).timestamp()) * SECOND])
            break
    priority.extend(adjacent)
    choices = dict.fromkeys(x for x in priority + calendar_points(lo, hi) if lo < x < hi)
    if not choices:
        raise ValueError("no future samples in this horizon")
    plan = sorted([lo, *list(choices)[: count - 1]])
    selected = set(plan)
    for hint in hints:
        hint["selected"] = hint["ms"] * 1000 in selected
    return plan, {
        "method": "adaptive",
        "horizon_end": when(hi).isoformat(),
        "hints": hints,
        "source_truncated": truncated,
        "omitted_hints": len(set(direct) - selected),
        "calendar_candidates": len(choices),
    }
