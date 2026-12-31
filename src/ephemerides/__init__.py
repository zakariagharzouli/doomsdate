"""Ephemerides: compute the future of a program with respect to the clock.

The clock is the only input of a program whose whole future is known.  This
package follows it through ordinary Python code and derives, instead of
sampling, the exact instants at which the program will behave differently.
"""

from __future__ import annotations

from typing import Any

__version__ = "0.1.0"
__all__ = ["until", "timeline", "cached", "changes", "install", "install_import_hook", "Forecast",
           "Timeline", "Period", "Cause", "FrozenClockError"]

_HOME = {"install": "clock", "FrozenClockError": "clock", "install_import_hook": "rewrite"}


def __getattr__(name: str) -> Any:  # nothing is loaded in a process that is only being timed
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module
    value = getattr(import_module("." + _HOME.get(name, "api"), __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *__all__])
