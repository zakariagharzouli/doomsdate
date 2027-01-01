"""pytest plugin loaded in the scanned process by ``doomsdate scan``.

It never talks to the user: it reads its orders from the file named by
``DOOMSDATE_SCAN`` and writes what it saw for the scanner.  In ``plain`` mode
it only records outcomes, and nothing of the program is instrumented.
"""

from __future__ import annotations

import contextlib
import json
import os
import pickle
import random
import re
import signal
import sys
import threading
import time
from binascii import crc32
from typing import Any

import pytest

_time_ns, _monotonic = time.time_ns, time.monotonic  # before anything is patched
_getstate = random.getstate


def __dir__() -> list[str]:  # freezegun replaces what it finds in this way
    return [n for n in globals() if n not in ("_time_ns", "_monotonic")]


def _now_us() -> int:
    return _time_ns() // 1000


def _orders() -> dict | None:
    """Read once, then hidden from the processes started by the tests."""
    path = os.environ.pop("DOOMSDATE_SCAN", None)
    if path is None:
        return None
    original = os.environ.pop("DOOMSDATE_PYTEST_ADDOPTS", None)
    if original is None:
        os.environ.pop("PYTEST_ADDOPTS", None)
    else:
        os.environ["PYTEST_ADDOPTS"] = original
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Outcomes:
    """Outcome, start and duration of each test (both modes)."""

    def __init__(self, orders: dict):
        self.orders = orders
        self.launch = _now_us()
        self.native: Any = None
        self.tests: dict[str, dict] = {}
        self.errors: list[tuple[str, str]] = []  # what could not be loaded
        only = orders.get("only")
        self.only = None if only is None else set(only)
        self.files = None if only is None else {n.partition("::")[0] for n in only}
        self.known_files = set(orders.get("files") or ())

    # -- which tests -------------------------------------------------------

    def pytest_ignore_collect(self, collection_path: Any, config: Any) -> bool | None:
        if self.files is None or not collection_path.is_file():
            return None
        try:
            name = collection_path.relative_to(config.rootpath).as_posix()
        except ValueError:
            return None
        return True if name in self.known_files and name not in self.files else None

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config: Any, items: list) -> None:
        if self.only is not None:
            gone = [i for i in items if i.nodeid not in self.only]
            if gone:
                config.hook.pytest_deselected(items=gone)
                items[:] = [i for i in items if i.nodeid in self.only]

    # -- outcomes ------------------------------------------------------------

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item: Any, nextitem: Any) -> Any:
        turn = (self.orders.get("aim") or {}).get(item.nodeid)
        if turn is not None:  # midnight, or some other instant, will pass during this test
            from .shim import Turn
            turn = Turn(*turn)
        begin, count = _monotonic(), self.native() if self.native else 0
        self.tests[item.nodeid] = t = {"start": _now_us(), "outcome": "passed", "error": "", "count": count}
        self.before(item, t)
        result = yield
        if result.excinfo:  # pytest.exit(), Ctrl-C
            t.update(outcome="failed", stopped=True, error=f"stopped the run: {result.excinfo[1]!r}"[:600])
        self.after(item, t)
        t["duration"] = int((_monotonic() - begin) * 1e6)
        if turn is not None:
            t["read"] = turn.over()
        if nextitem is None:
            self.over()

    def pytest_runtest_logreport(self, report: Any) -> None:
        t = self.tests.get(report.nodeid)
        if t is None or report.outcome == "rerun":
            return
        if hasattr(report, "wasxfail"):
            outcome = "xfailed" if report.skipped else "xpassed"
        else:
            outcome = report.outcome
        rank = {"passed": 0, "xpassed": 1, "xfailed": 1, "skipped": 1, "failed": 2}
        if rank.get(outcome, 0) > rank.get(t["outcome"], 0):
            t["outcome"] = outcome
            if outcome == "failed":
                crash = getattr(report.longrepr, "reprcrash", None)
                t["error"] = (f"{crash.path}:{crash.lineno}: {crash.message}" if crash
                              else str(report.longrepr))[:600]
                t["phase"] = report.when

    def pytest_collectreport(self, report: Any) -> None:
        if report.failed:
            self.errors.append((report.nodeid, str(report.longrepr)[-3000:]))

    def before(self, item: Any, t: dict) -> None: ...

    def after(self, item: Any, t: dict) -> None: ...

    def over(self) -> None: ...

    def payload(self) -> dict:
        return {}

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session: Any, exitstatus: Any) -> None:
        data = {"launch": self.launch, "tests": self.tests, "errors": self.errors,
                "exit": int(exitstatus), "python": sys.version.split()[0], **self.payload()}
        tmp = self.orders["out"] + ".part"
        with open(tmp, "wb") as f:
            pickle.dump(data, f, protocol=4)
        os.replace(tmp, self.orders["out"])


def _mark(*state: Any) -> int:
    """A number that stands for a state, and is the same in every process: ``hash`` is not."""
    return crc32(repr(state).encode())


def _dice() -> tuple:
    """What the usual generators of random numbers have come to."""
    states = [_mark(_getstate())]
    with contextlib.suppress(Exception):
        states.append(_mark(sys.modules["faker.generator"].random.getstate()))
    with contextlib.suppress(Exception):
        kind, keys, *rest = sys.modules["numpy.random"].get_state()
        states.append(_mark(kind, keys.tobytes(), *rest))
    return tuple(states)


def _draws(item: Any) -> bool:
    """Whether ``hypothesis`` chooses the values of this test, and not always the same."""
    f = getattr(item, "obj", None)
    if not getattr(f, "is_hypothesis_test", False):
        return False
    settings = getattr(f, "_hypothesis_internal_use_settings", None)
    return not getattr(settings or sys.modules["hypothesis"].settings.default, "derandomize", False)


class TooSlow(pytest.fail.Exception):
    """Raised inside a test that would hold up all the others."""


class Observer(Outcomes):
    """Follows the clock through the tests and what they call."""

    def __init__(self, orders: dict):
        super().__init__(orders)
        from . import clock, rewrite, solver
        from .shim import native_counter
        from .trace import Bucket, Trace, rt
        self.Bucket, self.rt, self.clock = Bucket, rt, clock
        solver.LOCAL_BUDGET = 100  # to know a few more seconds or minutes would teach nothing here
        clock.install()
        rewrite.install_import_hook()
        self.trace = Trace(orders["lo"] - self.launch, orders["hi"] - self.launch)
        _follow_test_modules(self.trace)
        self.imports = self.trace.bucket  # collection and imports: every test depends on it
        self.buckets: dict[str, Any] = {}
        self.fixtures: dict[Any, Any] = {}
        self.shared: dict[str, list] = {}
        self.native = native_counter()
        if self.native:
            clock.native_reads = self.trace.count = self.native
        self.spawned = 0
        self.begun = _monotonic()
        self.within = False  # a test, its setup or its teardown
        # What native code and other programs may have read while files were loaded:
        # by one test file, or under "" by a module that several may share.
        self.loading: dict[str, list[int]] = {}
        self.inner: list[list[int]] = []
        self.modules: dict[str, Any] = {}
        self.root = ""
        sys.addaudithook(self._audit)
        self._isolate_imports()
        rt.scan = self.trace
        rt.live += 1

    def _audit(self, event: str, args: tuple) -> None:
        if event in ("subprocess.Popen", "os.posix_spawn", "os.fork", "os.forkpty", "os.system", "os.exec"):
            if event == "subprocess.Popen" and _timeless(args[1]):
                return
            self.spawned += 1

    def _isolate_imports(self) -> None:
        """A module imported by a test may serve the following ones as well."""
        import importlib.machinery as machinery

        from _pytest.assertion.rewrite import AssertionRewritingHook
        observer = self

        def isolated(original: Any) -> Any:
            def exec_module(loader: Any, module: Any) -> None:
                trace, previous = observer.trace, observer.trace.bucket
                trace.bucket = observer.imports
                file = ""
                if len(observer.inner) == 1 and original is by_pytest:  # collected, not imported by another file
                    file = os.path.relpath(module.__spec__.origin, observer.root).replace(os.sep, "/")
                    observer.modules[file] = module
                try:
                    with observer.at_loading(file):
                        original(loader, module)
                finally:
                    trace.bucket = previous
            return exec_module

        by_pytest = AssertionRewritingHook.exec_module
        for loader in (machinery.SourceFileLoader, AssertionRewritingHook):
            loader.exec_module = isolated(loader.exec_module)  # type: ignore[method-assign]

    @contextlib.contextmanager
    def at_loading(self, file: str) -> Any:
        native, spawned = self._foreign(), self.spawned
        self.inner.append([0, 0])
        try:
            yield
        finally:
            both = [self._foreign() - native, self.spawned - spawned]
            within = self.inner.pop()
            own = self.loading.setdefault(file, [0, 0])
            for i in (0, 1):
                own[i] += both[i] - within[i]
                if self.inner:
                    self.inner[-1][i] += both[i]

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_collection(self, session: Any) -> Any:
        self.root = str(session.config.rootpath)
        with self.at_loading(""):
            yield

    def _loaded(self) -> dict[str, str]:
        """Why nothing can be proved about the tests of a file, or of all files (``""``)."""
        out: dict[str, str] = {}

        def note(file: str, why: str) -> None:
            module = self.modules.get(file)
            if file and (module is None or file.endswith("conftest.py") or self._lent(module)):
                file = ""
            out.setdefault(file, why + " while files were loaded")

        for file, (native, spawned) in self.loading.items():
            if native > 0:
                note(file, f"{native} clock readings by native code")
            if spawned:
                note(file, f"{spawned} processes started")
        paths = {getattr(m, "__file__", None): f for f, m in self.modules.items()}
        for site, what, _ in self.imports.volatile.values():
            module = next((f[0] for f in site.frames if f[2] == "<module>"), None)
            note(paths.get(module, ""), f"{what[:200]} at {os.path.basename(site.frames[0][0])}:{site.frames[0][1]}")
        return out

    def _lent(self, module: Any) -> bool:
        """Whether another file of the project names this one: it may use what was read there."""
        name = re.compile(r"\b" + re.escape(module.__name__.rpartition(".")[2]) + r"\b")
        for other in list(sys.modules.values()):
            file = getattr(other, "__file__", None) or ""
            if other is not module and file.startswith(self.root + os.sep) and file.endswith(".py"):
                with contextlib.suppress(OSError), open(file, encoding="utf-8", errors="replace") as f:
                    if name.search(f.read()):
                        return True
        return False

    def _foreign(self) -> int:
        """Readings of the wall clock that did not come through Python."""
        return self.native() - self.clock.own_reads[0] if self.native else 0

    def before(self, item: Any, t: dict) -> None:
        self.trace.bucket = self.buckets[item.nodeid] = self.Bucket()
        t["_n"], t["_s"] = self._foreign(), self.spawned
        self._hurry(item.nodeid)

    def _hurry(self, name: str) -> None:
        """Following the clock slows tests down: those that take far too long are given up, not the others."""
        if threading.current_thread() is not threading.main_thread():
            return  # only the main thread may set signals
        if signal.getsignal(signal.SIGALRM) is not signal.SIG_DFL or any(signal.getitimer(signal.ITIMER_REAL)):
            return  # the project has its own use for it
        usual = self.orders.get("lengths", {}).get(name, 0) / 1e6
        late = _monotonic() - self.begun > self.orders.get("patience", 1e9)
        self.slow = max(1.0, 5 * usual) if late else max(5.0, 20 * usual)

        def stop(*_: Any) -> None:
            if self.within:  # the code of the project, not pytest writing its report
                signal.setitimer(signal.ITIMER_REAL, max(self.slow, 5.0))  # should the test go on, or its teardown last
                why = f"not observed: it takes more than {self.slow:.0f} s when the clock is followed"
                self.tests[name]["slow"] = why  # whatever becomes of the exception
                raise TooSlow(why, pytrace=False)  # it may have struck where there is no line to show
            signal.setitimer(signal.ITIMER_REAL, 0.5)
        signal.signal(signal.SIGALRM, stop)
        signal.setitimer(signal.ITIMER_REAL, self.slow)

    @pytest.hookimpl(hookwrapper=True, trylast=True)
    def pytest_runtest_setup(self, item: Any) -> Any:
        self.within = True
        yield
        self.within = False

    pytest_runtest_call = pytest_runtest_teardown = pytest_runtest_setup

    def after(self, item: Any, t: dict) -> None:
        if getattr(signal.getsignal(signal.SIGALRM), "__qualname__", "").startswith("Observer._hurry"):
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, signal.SIG_DFL)
        t["native"] = self._foreign() - t.pop("_n")
        t["spawned"] = self.spawned - t.pop("_s")
        defs = getattr(getattr(item, "_fixtureinfo", None), "name2fixturedefs", None) or {}
        self.shared[item.nodeid] = [d for ds in defs.values() for d in ds if d in self.fixtures]
        self.trace.bucket = self.imports

    def over(self) -> None:
        """What plugins do after the last test (a coverage report…) concerns none of them."""
        self.trace.bucket = self.Bucket()

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_makereport(self, item: Any, call: Any) -> Any:
        self.trace.muted += 1
        yield
        self.trace.muted -= 1

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_logstart(self, nodeid: str) -> Any:
        """What plugins and ``conftest.py`` decide between tests may matter to all the following ones."""
        previous, self.trace.bucket = self.trace.bucket, self.imports
        yield
        self.trace.bucket = previous

    pytest_runtest_logfinish = pytest_runtest_logstart

    @pytest.hookimpl(hookwrapper=True)
    def pytest_fixture_setup(self, fixturedef: Any, request: Any) -> Any:
        """What a shared fixture observes concerns every test that uses it."""
        previous = self.trace.bucket
        if fixturedef.scope != "function":
            self.trace.bucket = self.fixtures.setdefault(fixturedef, self.Bucket())
        yield
        self.trace.bucket = previous

    def payload(self) -> dict:
        from .record import Recorder, leaks, torn
        self.rt.live -= 1
        self.rt.scan = None
        rec = Recorder(self.orders["lo"], self.orders["hi"], self.launch)
        base, seen = rec.solve(self.imports)
        common = {d: rec.solve(b) + (leaks(b),) for d, b in self.fixtures.items()}
        budget = [30.0 if self.only is None else 0.0]  # once is enough
        for name, bucket in self.buckets.items():
            t = self.tests[name]
            t["torn"] = torn(rec, bucket, t["start"], budget)
            for tear in t["torn"]:  # which reading is the first one after that instant
                tear["reading"] = self.trace.marks.get(t["start"] + tear["after"], 0) - t["count"]
            region, guards = rec.solve(bucket)
            leaked = leaks(bucket)
            for d in self.shared.get(name, ()):
                r, g, k = common[d]
                region, guards, leaked = region & r, guards + g, leaked + k
            region = (region & base).shift(t["start"])
            stopped = [b.incomplete for b in (bucket, self.imports, *map(self.fixtures.get, self.shared.get(name, ())))
                       if b.incomplete]
            t["incomplete"] = stopped[0] if stopped else ""
            t.update(region=region.pack(), guards=guards, leaks=leaked)
        return {"sets": rec.sets, "imports": seen, "loaded": self._loaded(),
                "import_region": base.shift(self.launch).pack(), "import_incomplete": self.imports.incomplete}


def _timeless(command: Any) -> bool:
    """The programs that ``ctypes`` and ``platform`` start to find a library or name the system."""
    words = [command] if isinstance(command, (str, bytes)) else list(command or ())
    return bool(words) and (os.path.basename(os.fsdecode(words[0])) in ("ldconfig", "uname", "ld", "objdump", "file")
                            or "-Wl,-t" in words)


def _follow_test_modules(trace: Any) -> None:
    """Test files get pytest's assertion rewriting first, then ours."""
    from _pytest.assertion import rewrite as asserts

    from .rewrite import NEVER, transform
    original, execute = asserts.rewrite_asserts, asserts.AssertionRewritingHook.exec_module
    names = [""]

    def exec_module(loader: Any, module: Any) -> None:
        names.append(module.__name__)
        try:
            execute(loader, module)
        finally:
            names.pop()

    def rewrite_asserts(mod: Any, *args: Any, **kw: Any) -> None:
        original(mod, *args, **kw)
        if names[-1].partition(".")[0] not in NEVER:  # pytest handles its plugins like test files
            transform(mod)

    asserts.AssertionRewritingHook.exec_module = exec_module
    asserts.rewrite_asserts = rewrite_asserts
    asserts._read_pyc = lambda *a, **k: None  # these would lack the second pass
    asserts._write_pyc = lambda *a, **k: None

    def muted(f: Any) -> Any:
        def call(*args: Any, **kw: Any) -> Any:
            trace.muted += 1
            try:
                return f(*args, **kw)
            finally:
                trace.muted -= 1
        return call

    # The assertion has already failed when these describe it.
    for name in ("_saferepr", "_format_assertmsg", "_format_explanation", "_call_reprcompare"):
        if hasattr(asserts, name):
            setattr(asserts, name, muted(getattr(asserts, name)))


_given = _orders()


def pytest_configure(config: Any) -> None:
    if _given is not None:
        config.pluginmanager.register(_active, "doomsdate-scan")


@pytest.hookimpl(hookwrapper=True)
def pytest_cmdline_main(config: Any) -> Any:
    if _given is not None and hasattr(config.option, "numprocesses"):  # one process, one clock
        config.option.numprocesses = 0
        config.option.dist = "no"
    yield


# A run only speaks for the values drawn at random in it.  Plain hooks of this very
# module are called after those of pytest-randomly, which puts the generators back
# to the same state before each step, and before the step itself.

_rolled: list[tuple] = [()]


def pytest_runtest_setup(item: Any) -> None:
    _rolled[0] = _dice() if _given is not None else ()


def pytest_runtest_call(item: Any) -> None:
    pytest_runtest_setup(item)


def pytest_runtest_teardown(item: Any) -> None:
    pytest_runtest_setup(item)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_makereport(item: Any, call: Any) -> None:
    t = _active.tests.get(item.nodeid) if _given is not None else None
    if t is not None:
        now = _dice()
        if now != _rolled[0]:
            t.setdefault("dice", []).append(now)  # the same in two runs if the test sets the seed
        if call.when == "call" and _draws(item):
            t.setdefault("dice", []).append(_time_ns())


_active: Any = None
if _given is not None:
    _active = (Observer if _given["mode"] == "observe" else Outcomes)(_given)
