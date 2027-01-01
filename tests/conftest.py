from __future__ import annotations

import os
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
os.environ["EPHEMERIDES_STRICT"] = "1"


@pytest.fixture
def local_zone():
    """Change the local time of this process, and put it back."""
    before = os.environ.get("TZ")

    def use(zone: str | None) -> None:
        if zone is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = zone
        time.tzset()
    yield use
    use(before)
