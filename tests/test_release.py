"""Calendar coverage, timeout semantics and the four independent day failures."""

from __future__ import annotations

import json
import shutil
import signal
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from doomsdate.cli import main
from doomsdate.gate import evaluate, sample
from doomsdate.planner import make_plan, source_dates
from doomsdate.runner import SECOND, Budget, when
from doomsdate.solver import Memo
from doomsdate.spans import Spans

NODE = pytest.mark.skipif(not shutil.which("node"), reason="requires Node.js")
SUITE = """
const test = require('node:test');
const assert = require('node:assert/strict');
test('control',()=> assert.equal(Number.isFinite(Date.now()),true));
for(const [name,day] of [['firstLeap','2028-02-29'],['secondLeap','2032-02-29'],
                        ['ordinary','2027-07-14'],['newYear','2027-01-01']]){
 test(name,()=>{const d=new Date(); assert.notEqual([d.getFullYear(),
  String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-'),day)})
}
"""


@pytest.mark.parametrize(
    "zone", ["UTC", "Europe/Paris", "America/New_York", "Asia/Kolkata", "Pacific/Auckland"]
)
def test_day_before_leap(local_zone, zone):
    local_zone(zone)
    start = datetime(2028, 2, 28, 13)
    points, _ = make_plan(start, 10, 12, [])
    assert len(points) == 12
    assert {"2028-02-29", "2032-02-29", "2029-01-01"} <= {str(when(t).date()) for t in points}


@NODE
def test_four_failures_without_explicit_dates(tmp_path, monkeypatch, local_zone):
    local_zone("UTC")
    monkeypatch.chdir(tmp_path)
    Path("days.test.cjs").write_text(SUITE)
    assert main(["check", "--adapter", "node", "--from", "2026-07-01", "--json", "out.json"]) == 1
    data = json.loads(Path("out.json").read_text())
    observed = {(f["test"].split("::")[-1], f["date"][:10]) for f in data["findings"]}
    assert observed == {
        ("firstLeap", "2028-02-29"),
        ("secondLeap", "2032-02-29"),
        ("newYear", "2027-01-01"),
        ("ordinary", "2027-07-14"),
    }
    assert data["launches"] == 24
    assert data["coverage"] == {"kind": "sampled", "planned": 12, "verified": 12, "continuous": False}
    assert all(f["status"] == "confirmed" and not f["exact"] for f in data["findings"])


@NODE
def test_native_offsets_and_calendar_normalization(tmp_path):
    (tmp_path / "deferred.js").write_text("""
    throw Error("planning must never execute user source");
    if (Date.now() + 60 * 1000 >= Date.UTC(2031, 0, 1)) expire();
    if (Date.now() > Date.parse("2032-01-01T00:00:00Z")) expire();
    new Date(2033, 1, 29);
    """)
    hints, truncated = source_dates(tmp_path, ["node", "--test"], "node", 0, 2200000000 * SECOND)
    assert not truncated
    assert {h["ms"] for h in hints if h["kind"] == "comparison"} == {1924991940000, 1956528000001}
    assert any(when(h["ms"] * 1000).date().isoformat() == "2033-03-01" for h in hints)


@NODE
def test_insufficient_samples(tmp_path):
    (tmp_path / "days.test.cjs").write_text(SUITE)
    plan, info = make_plan(datetime(2026, 7, 1), 10, 2, [], cwd=tmp_path, command=["node"], adapter="node")
    assert info["omitted_hints"] > 0
    (tmp_path / "days.test.cjs").write_text("require('node:test')('control', () => {})")
    report = sample(["node", "--test"], "node", tmp_path, plan, Budget())
    assert evaluate(report)["verdict"] == "clean"
    assert evaluate(dict(report, planner=info))["verdict"] == "inconclusive"


def test_deadline_preserves_only_checked_intervals(monkeypatch):
    stamps = iter([1.0, 3.0])
    monkeypatch.setattr("doomsdate.solver.monotonic", lambda: next(stamps))
    guard = SimpleNamespace(truth=lambda a, b, **kw: (Spans([(a, b)]), True))
    spans, complete = Memo.inside(guard, 5, Spans([(1, 2), (4, 6), (7, 9)]), deadline=2)
    assert not complete and spans == Spans([(4, 6)])


@pytest.mark.skipif(sys.platform != "linux", reason="requires SIGALRM")
def test_observation_timer_is_armed_and_disarmed(monkeypatch):
    from doomsdate.plugin import Observer

    calls = []
    handlers = {}
    monkeypatch.setattr(signal, "getsignal", lambda sig: handlers.get(sig, signal.SIG_DFL))
    monkeypatch.setattr(signal, "signal", lambda sig, handler: handlers.update({sig: handler}))
    monkeypatch.setattr(signal, "getitimer", lambda which: (0, 0))
    monkeypatch.setattr(signal, "setitimer", lambda which, after: calls.append((which, after)))
    obj = SimpleNamespace(
        orders={"lengths": {"case": 500_000}},
        begun=time.monotonic(),
        _foreign=lambda: 0,
        fixtures={},
        shared={},
        trace=SimpleNamespace(),
        imports=None,
        spawned=0,
    )
    Observer._hurry(obj, "case")
    Observer.after(obj, SimpleNamespace(nodeid="case"), {"_n": 0, "_s": 0})
    assert calls == [(signal.ITIMER_REAL, 10), (signal.ITIMER_REAL, 0)]
    assert handlers[signal.SIGALRM] == signal.SIG_DFL


def test_short_plan_preserves_ordinary_february_transition(local_zone):
    """The two-year replay needs the short February as well as leap day."""
    local_zone("UTC")
    plan, _ = make_plan(datetime(2022, 9, 1), 2, 12, [])
    dates = {str(when(t).date()) for t in plan}
    assert {"2023-02-28", "2023-03-01", "2024-02-29"} <= dates
    assert len(plan) == 12
