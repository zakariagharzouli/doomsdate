"""Moves the system clock for a child process (and everything it starts)."""

from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import subprocess
import sys
import time

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shim.c")


class ShimError(RuntimeError):
    pass


def home() -> str:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "ephemerides")


def build() -> str:
    """Path of the compiled shim; compiled once, with the system C compiler."""
    if not sys.platform.startswith("linux"):
        raise ShimError("shifting the clock of a whole process is only implemented for Linux")
    with open(SOURCE, "rb") as f:
        source = f.read()
    tag = hashlib.sha256(source + os.uname().machine.encode()).hexdigest()[:16]
    path = os.path.join(home(), f"shim-{tag}.so")
    if os.path.exists(path):
        return path
    names = [os.environ["CC"]] if os.environ.get("CC") else ["cc", "gcc", "clang"]
    cc = next((c for c in names if shutil.which(c)), None)
    if cc is None:
        raise ShimError("no C compiler found (tried: %s); install gcc or set CC" % ", ".join(names))
    os.makedirs(home(), exist_ok=True)
    tmp = f"{path}.{os.getpid()}"
    done = subprocess.run([cc, "-shared", "-fPIC", "-O2", "-w", "-o", tmp, SOURCE, "-ldl", "-lpthread"],
                          capture_output=True, text=True)
    if done.returncode:
        raise ShimError(f"{cc} could not compile the clock shim:\n{done.stderr}")
    os.replace(tmp, path)
    return path


def environment(env: dict[str, str], shift_us: int, start_ns: int, path: str) -> dict[str, str]:
    """``env`` for a process whose clock is ``shift_us`` ahead."""
    others = [p for p in env.get("LD_PRELOAD", "").split(":") if p and not p.endswith(os.path.basename(path))]
    return {**env, "LD_PRELOAD": ":".join([path, *others]),
            "EPHEMERIDES_SHIFT_US": str(shift_us), "EPHEMERIDES_START_NS": str(start_ns)}


class Turn:
    """Makes the clock of this process pass an instant at a chosen reading, and no sooner.

    Right after the start the clock reads ``lead_us`` less than ``instant_us``.
    """

    def __init__(self, instant_us: int, reading: int, lead_us: int):
        lib = self.lib = ctypes.CDLL(None)
        lib.ephemerides_shift_us.restype, lib.ephemerides_shift_us.argtypes = ctypes.c_longlong, ()
        lib.ephemerides_set_shift_us.restype, lib.ephemerides_set_shift_us.argtypes = None, (ctypes.c_longlong,)
        lib.ephemerides_turn.restype, lib.ephemerides_turn.argtypes = None, (ctypes.c_longlong, ctypes.c_int)
        self.home, self.reading = lib.ephemerides_shift_us(), reading
        lib.ephemerides_set_shift_us(self.home + instant_us - lead_us - time.time_ns() // 1000)
        lib.ephemerides_turn(instant_us, reading)

    def over(self) -> int:
        """Back to the usual clock.  How many times it was read."""
        read = self.reading - self.lib.ephemerides_turn_left()
        self.lib.ephemerides_turn(0, 0)
        self.lib.ephemerides_set_shift_us(self.home)
        return read


def native_counter():
    """Function counting every wall-clock reading of this process, if preloaded."""
    try:
        lib = ctypes.CDLL(None)
        reads, apart = lib.ephemerides_reads, lib.ephemerides_reads_apart
    except (AttributeError, OSError):
        return None
    for f in (reads, apart):
        f.restype = ctypes.c_ulonglong
        f.argtypes = ()
    reads()  # from now on, readings are told apart
    try:
        import _ssl
    except ImportError:
        pass
    else:  # see for_random() in shim.c
        lib.ephemerides_learn(1)
        for _ in range(2):
            _ssl.RAND_bytes(1)
            _ssl.RAND_add(b"", 0.0)
        lib.ephemerides_learn(0)

    def count() -> int:
        # pyOpenSSL judges certificates with the OpenSSL of ``cryptography``.
        return reads() + apart() if "OpenSSL.crypto" in sys.modules else reads()
    return count
