"""Ground truth from a process that never loads ephemerides.

The function's module is imported untouched, its clock is moved by time-machine
(which edits CPython's C functions), and the results are sent back.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys


def replay(path: str, name: str, instants: list[int], args: tuple = (), tz: str = "UTC") -> list[str]:
    """``repr`` of the result (or of the exception's type) at each instant, in µs."""
    order = json.dumps({"path": path, "name": name, "at": instants, "args": args})
    p = subprocess.run([sys.executable, os.path.abspath(__file__)], input=order, capture_output=True,
                       text=True, env={**os.environ, "TZ": tz}, timeout=120)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def _main() -> None:
    import time

    import time_machine
    order = json.load(sys.stdin)
    folder = os.path.dirname(order["path"])
    sys.path.insert(0, folder)
    spec = importlib.util.spec_from_file_location("subject", order["path"])
    mod = importlib.util.module_from_spec(spec)
    sys.modules["subject"] = mod
    spec.loader.exec_module(mod)
    f, out = getattr(mod, order["name"]), []
    for us in order["at"]:
        # +0.3 µs keeps the float inside the intended microsecond; an aware
        # datetime would move the local time zone as well.
        at = us // 1_000_000 if us % 1_000_000 == 0 else (us + 0.3) / 1e6
        with time_machine.travel(at, tick=False):
            try:
                out.append(repr(f(*order["args"])))
            except Exception as e:  # noqa: BLE001
                out.append("raises " + type(e).__name__)
    assert "ephemerides" not in sys.modules
    assert time.time() > 1e9
    json.dump(out, sys.stdout)


if __name__ == "__main__":
    _main()
