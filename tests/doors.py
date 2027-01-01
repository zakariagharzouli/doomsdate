"""Ways for a clock-derived value to reach C code other than as an argument."""
import array, base64, bisect, collections, copy, csv, functools, hashlib, heapq, io, itertools, json, math, operator, re, sqlite3, string, struct, zlib, decimal, fractions, contextvars, contextlib, enum, dataclasses, types, typing, statistics, random, textwrap, urllib.parse, uuid, pickle, colorsys, ast, logging, os.path, pathlib, sys
from datetime import date, datetime, timedelta, timezone
def day(): return date.today().day
def text(): return date.today().isoformat()
class Num:
    def __len__(self): return day()
    def __index__(self): return day()
    def __int__(self): return day()
    def __float__(self): return day() * 1.0
    def __hash__(self): return day()
    def __round__(self, n=None): return day()
    def __abs__(self): return day()
    def __neg__(self): return -day()
    def __call__(self, *a): return text()
    def __trunc__(self): return day()
    def __ceil__(self): return day()
    def __bytes__(self): return text().encode()
    def __fspath__(self): return text()
    def __length_hint__(self): return day()
    def __reduce__(self): return (str, (text(),))
class Txt:
    def __str__(self): return text()
    def __repr__(self): return "<" + text() + ">"
    def __format__(self, spec): return text() + spec
class Map:
    def __getitem__(self, k): return text()
    def keys(self): return ["a"]
class Trans:
    def __getitem__(self, k): return text() if k == 97 else k
class Miss(dict):
    def __missing__(self, k): return text()
class It:
    def __init__(self): self.n = 0
    def __iter__(self): return self
    def __next__(self):
        self.n += 1
        if self.n > 2: raise StopIteration
        return day()
def re_sub(): return re.sub("x", lambda m: text(), "axb")
def pattern_sub(): return re.compile("x").sub(lambda m: text(), "axb")
def pattern_subn(): return re.compile("x").subn(lambda m: text(), "axb")
def sub_def():
    def f(m): return text()
    return re.compile("x").sub(f, "axb")
def sub_method(): return re.compile("x").sub(Num(), "axb")
def sub_partial(): return re.compile("x").sub(functools.partial(lambda a, m: text(), 1), "axb")
def sub_builtin():
    d = {"x": text()}
    return re.compile("x").sub(lambda m: d[m.group()], "axb")
def sub_get():
    d = {"x": text()}
    return re.compile("x").sub(lambda m: d.get(m.group(0)), "axb")
def json_default(): return json.dumps({"a": object()}, default=lambda o: text())
def json_default_list(): return json.dumps([object()], default=lambda o: [day()])
def json_hook(): return json.loads('{"a": 1}', object_hook=lambda d: text())
def json_int(): return json.loads('1', parse_int=lambda d: text())
def percent_str(): return "%s!" % Txt()
def percent_repr(): return "%r!" % Txt()
def percent_tuple(): return "%s %s" % (1, Txt())
def percent_num(): return "%d" % Num()
def percent_map(): return "%(a)s" % Map()
def format_obj(): return "{}".format(Txt())
def format_conv(): return "{!s} {!r}".format(Txt(), Txt())
def format_map(): return "{a}".format_map(Map())
def format_miss(): return "{a}".format_map(Miss())
def fstr(): return f"{Txt()}"
def fstr_spec(): return f"{Txt():abc}"
def fstr_nested(): return f"{[Txt()]}"
def str_obj(): return str(Txt()) + "."
def str_list(): return str([Txt()])
def str_dict(): return repr({"a": Txt()})
def str_date_list(): return str([date.today()])
def join_gen(): return "-".join(text() for _ in range(2))
def join_map(): return "-".join(map(str, [Txt(), Txt()]))
def join_strs(): return "-".join(str(x) for x in [day()])
def len_obj(): return len(Num())
def bool_obj(): return "y" if collections.UserList([1] * (day() % 2)) else "n"
def int_obj(): return int(Num())
def float_obj(): return float(Num())
def index_list(): return list(range(40))[Num()]
def op_index(): return operator.index(Num())
def range_obj(): return len(range(Num()))
def hash_obj(): return hash(Num())
def round_obj(): return round(Num())
def abs_obj(): return abs(Num())
def neg_obj(): return -Num()
def ceil_obj(): return math.ceil(Num())
def trunc_obj(): return math.trunc(Num())
def sqrt_obj(): return math.sqrt(Num())
def dict_hash(): return {day(): 1}.get(31, 0)
def set_len(): return len({day(), 31})
def bytes_gen(): return bytes(day() for _ in range(2))
def bytes_it(): return bytes(It())
def bytearray_gen(): return bytearray(day() for _ in range(2)).hex()
def bytes_obj(): return bytes(Num())
def array_gen(): return array.array("i", (day() for _ in range(2))).tolist()
def deque_gen(): return list(collections.deque(day() for _ in range(2)))
def sum_float(): return sum([0.5, day()])
def sum_float2(): return sum([day(), 0.5])
def sum_gen(): return sum(day() for _ in range(2))
def sum_mixed(): return sum((x for x in [1.5, day(), 2]), 0.0)
def fsum(): return math.fsum(day() for _ in range(3))
def prod(): return math.prod([0.5, day()])
def max_gen(): return max(day() for _ in range(2))
def sorted_key(): return sorted([1, 2, 3], key=lambda x: (x * day()) % 7)
def min_key(): return min([1, 2, 3], key=lambda x: (x * day()) % 7)
def heap(): return heapq.nsmallest(1, [30, day() % 7, 5])
def bisect_(): return bisect.bisect([1, 10, 20, 28, 30], day())
def bisect_key(): return bisect.bisect([1, 2, 3], 40, key=lambda x: x * day())
def sqlite_many():
    c = sqlite3.connect(":memory:"); c.execute("create table t(a)")
    c.executemany("insert into t values (?)", ((day(),) for _ in range(2)))
    return c.execute("select sum(a) from t").fetchone()
def sqlite_func():
    c = sqlite3.connect(":memory:"); c.create_function("today", 0, lambda: text())
    return c.execute("select today()").fetchone()
def sqlite_adapt():
    c = sqlite3.connect(":memory:")
    return c.execute("select ?", (text(),)).fetchone()
def csv_rows():
    o = io.StringIO(); csv.writer(o).writerows([day()] for _ in range(2)); return o.getvalue()
def csv_obj():
    o = io.StringIO(); csv.writer(o).writerow([Txt()]); return o.getvalue()
def stringio():
    o = io.StringIO(); o.write(text()); return o.getvalue()
def stringio_lines():
    o = io.StringIO(); o.writelines(text() for _ in range(2)); return o.getvalue()
def print_obj():
    o = io.StringIO(); print(Txt(), day(), file=o); return o.getvalue()
def print_gen():
    o = io.StringIO(); print(*(Txt() for _ in range(2)), file=o); return o.getvalue()
def translate(): return "abc".translate(Trans())
def translate_dict(): return "abc".translate({97: text()})
def maketrans(): return "abc".translate(str.maketrans({"a": text()}))
def template(): return string.Template("$a").substitute(a=text())
def template_map(): return string.Template("$a").substitute(Miss())
def reduce_(): return functools.reduce(lambda a, b: a + day(), [1, 2, 3])
def lru():
    @functools.lru_cache
    def f(): return text()
    return f()
def lru_arg():
    @functools.lru_cache
    def f(x): return x + 1
    return f(day())
def partial_(): return functools.partial(lambda a, b: a + b, 1)(day())
def ctx(): return contextvars.copy_context().run(text)
def cm():
    @contextlib.contextmanager
    def f(): yield text()
    with f() as x: return x
def chain(): return list(itertools.chain.from_iterable([day()] for _ in range(2)))
def accumulate(): return list(itertools.accumulate([day(), 1, 2]))
def accumulate_f(): return list(itertools.accumulate([1.5, day(), 2]))
def starmap(): return list(itertools.starmap(pow, [(day(), 2)]))
def groupby(): return [k for k, _ in itertools.groupby([1, 2, 3], key=lambda x: x > day() % 3)]
def islice_(): return list(itertools.islice(range(40), day()))
def combos(): return len(list(itertools.combinations(range(5), day() % 5)))
def takewhile(): return list(itertools.takewhile(lambda x: x < day(), range(40)))
def repeat_(): return len(list(itertools.repeat(1, day())))
def struct_(): return struct.pack("i", day())
def struct_obj(): return struct.pack("i", Num())
def crc(): return zlib.crc32(text().encode())
def b64(): return base64.b64encode(text().encode()).decode()
def md5(): return hashlib.md5(text().encode()).hexdigest()
def md5_upd():
    h = hashlib.md5(); h.update(text().encode()); return h.hexdigest()
def dec(): return decimal.Decimal(day()) / 7
def dec_ctx(): return decimal.Decimal(1.5) * day()
def frac(): return fractions.Fraction(day(), 7)
def frac_op(): return fractions.Fraction(1, 7) * day()
def complex_(): return complex(day(), 1)
def complex_op(): return 1j * day()
def enum_():
    class E(enum.IntEnum):
        A = 30; B = 31; C = 1; D = 2; F = 3
    return E(day() if day() in (30, 31, 1, 2, 3) else 3)
def dc():
    @dataclasses.dataclass
    class P: x: int; y: str = dataclasses.field(default_factory=text)
    return repr(P(day()))
def dc_eq():
    @dataclasses.dataclass(frozen=True)
    class P: x: int
    return P(day()) == P(31), hash(P(day())) == hash(P(31))
def nt():
    P = collections.namedtuple("P", "x y"); return P(day(), text())
def nt_hash():
    P = collections.namedtuple("P", "x y"); return {P(day(), 1): 1}.get(P(31, 1))
def tuple_in(): return (day(), 1) in {(31, 1): 1}
def tuple_eq(): return (day(), 1) == (31, 1)
def tuple_lt(): return (day(), 1) < (15, 1)
def list_index(): return [day(), 5, 31].index(31)
def list_count(): return [day(), 5, 31].count(31)
def list_in(): return 31 in [day(), 5]
def list_sort():
    x = [day(), 5, 20]; x.sort(); return x
def list_mul(): return len([0] * day())
def str_mul(): return "ab" * day()
def str_mul2(): return day() * "ab"
def tuple_mul(): return (1,) * day()
def list_slice(): return list(range(40))[:day()]
def list_del():
    x = list(range(40)); del x[day():]; return x
def list_set():
    x = list(range(40)); x[day()] = 0; return x
def list_pop(): return list(range(40)).pop(day())
def list_insert():
    x = list(range(40)); x.insert(day(), -1); return x
def str_index(): return ("abcdefgh" * 5)[day()]
def bytes_index(): return bytes(range(40))[day()]
def getattr_():
    ns = types.SimpleNamespace(**{f"d{i}": i for i in range(40)}); return getattr(ns, "d" + str(day()))
def setattr_():
    ns = types.SimpleNamespace(); setattr(ns, "d" + str(day()), 1); return vars(ns)
def dict_kw(): return dict(**{"a" + str(day()): 1})
def dict_pop(): return {31: 1}.pop(day(), 0)
def dict_setdefault():
    d = {31: 1}; return d.setdefault(day(), 0)
def dict_index():
    try: return {31: 1}[day()]
    except KeyError: return "no"
def dict_del():
    d = {i: i for i in range(40)}; del d[day()]; return len(d), 31 in d
def dict_store():
    d = {}; d[day()] = 1; d[31] = 2; return len(d)
def dict_eq(): return {"a": day()} == {"a": 31}
def set_add():
    s = {31}; s.add(day()); return len(s)
def set_op(): return len({day()} & {31})
def set_disc():
    s = {31, 1}; s.discard(day()); return s
def counter(): return collections.Counter([day(), 31]).most_common()
def defaultd():
    d = collections.defaultdict(text); return d["a"]
def chainmap(): return collections.ChainMap({"a": text()})["a"]
def match_():
    match day():
        case 31: return "last"
        case 1 | 2: return "first"
        case _: return "other"
def match_seq():
    match [day(), 1]:
        case [31, x]: return "last"
        case [a, b]: return "other"
def match_guard():
    match {"a": day()}:
        case {"a": 31}: return "last"
        case _: return "other"
def walrus(): return (y := day()) > 30, y % 2
def while_():
    n, k = day(), 0
    while n: n //= 2; k += 1
    return k
def for_range(): return sum(1 for _ in range(day()))
def comp_if(): return [x for x in range(40) if x == day()]
def ternary(): return "a" if day() % 2 else "b"
def not_(): return not day() % 2
def and_(): return day() % 2 and "x"
def is_(): return day() is None
def isinst(): return isinstance(day(), int), isinstance(text(), str)
def exc_msg():
    try: raise ValueError(text())
    except ValueError as e: return str(e)
def exc_fmt():
    try: raise ValueError(day())
    except ValueError as e: return "%s" % e
def exc_repr():
    try: raise ValueError(day())
    except ValueError as e: return repr(e), f"{e}"
def exc_key():
    try: {}[text()]
    except KeyError as e: return str(e)
def assert_msg():
    try: assert day() < 0, text()
    except AssertionError as e: return str(e)
def int_text(): return int(text()[:4]) % 4, int(text()[-2:])
def float_text(): return float(text()[-2:])
def text_bytes(): return bytes(text(), "utf8")[-1]
def text_iter(): return [c for c in text()][-1]
def text_unpack():
    *_, a, b = text(); return a + b
def text_list(): return list(text())[-1]
def text_set(): return "3" in set(text()[-2:])
def text_sorted(): return "".join(sorted(text()))
def text_rev(): return "".join(reversed(text())), text()[::-1]
def text_zip(): return ["".join(p) for p in zip(text(), "abcdefghij")][-1]
def text_cmp(): return text() < "2027", text() == "2026-12-31"
def text_find(): return text().find("3"), text().count("1")
def text_key(): return {text(): 1}.get("2026-12-31")
def text_start(): return text().endswith("31"), text().startswith("2026")
def text_enc(): return text().encode()[-1]
def text_quote(): return urllib.parse.quote(text() + "/é")
def text_wrap(): return textwrap.indent(text(), " ")
def text_re(): return re.match(r"(\d+)-(\d+)-(\d+)", text()).groups()
def text_split(): return text().rsplit("-", 1), text().partition("-")
def text_uuid(): return uuid.uuid5(uuid.NAMESPACE_DNS, text())
def text_rnd(): return random.Random(text()).random()
def rnd_seed():
    r = random.Random(); r.seed(day()); return r.random()
def text_path(): return pathlib.PurePath("/a") / text()
def text_ospath(): return os.path.join("/a", text())
def fspath(): return os.fspath(Num())
def pickled(): return pickle.loads(pickle.dumps(Num()))
def copied(): return copy.copy(Num())
def deep(): return copy.deepcopy({"a": [day()]})
def hexed(): return hex(day()), bin(day()), oct(day()), chr(day() + 65)
def divm(): return divmod(100, day()), pow(2, day()), pow(2, day(), 7)
def shifts(): return 1 << day(), day() & 3, day() | 64, day() ^ 5, ~day()
def rshift(): return 2 ** 40 >> day()
def fl(): return 1.5 * day(), day() / 7, 2 ** (day() / 10), day() ** 2, 7.5 // day(), 7.5 % day()
def fl_aug():
    x = 1.5; x += day(); x *= day(); return x
class Box: v = 1.5; w = [0.0]
def fl_attr():
    b = Box(); b.v += day(); b.v *= 2; return b.v
def fl_item():
    w = [0.5]; w[0] += day(); return w
def fl_dict():
    d = collections.defaultdict(float); d["a"] += day(); return dict(d)
def mathy(): return math.sin(day()), math.gcd(day(), 6), math.floor(day() / 7), math.isclose(day(), 31)
def rounding(): return round(day() / 7, 2), round(day() / 7), f"{day() / 7:.1f}", "%.1f" % (day() / 7)
def fmt_pad(): return "%02d" % day(), f"{day():02d}", "{:>5}".format(day()), str(day()).zfill(4), format(day(), "x")
def fmt_date(): return f"{date.today():%d/%m}", "{:%d}".format(date.today()), format(date.today(), "%j")
def stats(): return statistics.mean([day(), 1])
def td(): return timedelta(days=day()), timedelta(1) * day(), timedelta(100) / day()
def dt_sub(): return (date(2030, 1, 1) - date.today()).days % 10
def slots():
    class S:
        __slots__ = ("a",)
        def __init__(self): self.a = day()
        def __eq__(self, o): return self.a == o.a
        def __lt__(self, o): return self.a < o.a
        def __hash__(self): return hash(self.a)
    return S() == S(), sorted([S(), S()])[0].a
def proper():
    class S:
        @property
        def a(self): return day()
        @functools.cached_property
        def b(self): return text()
        def __contains__(self, x): return x == day()
        def __bool__(self): return day() == 31
        def __getattr__(self, n): return text()
    s = S(); return s.a, s.b, 31 in s, bool(s), s.zz
def boolish():
    class S:
        def __len__(self): return day() % 2
    return "y" if S() else "n"
def boolish_not():
    class S:
        def __len__(self): return day() % 2
    return not S()
def boolish_and():
    class S:
        def __len__(self): return day() % 2
    return (S() and 1) == 1
def anyall(): return any(x == day() for x in (31, 1)), all(day() > x for x in (5, 30))
def any_obj(): return any([day() % 2, 0])
def filter_(): return list(filter(lambda x: x == day(), range(40)))
def filter_none(): return list(filter(None, [day() % 2, 5]))
def compress(): return list(itertools.compress("ab", [day() % 2, 1]))
def gen_send():
    def g():
        x = yield 1
        yield x + day()
    it = g(); next(it); return it.send(2)
def yield_from():
    def g(): yield from (day() for _ in range(2))
    return list(g())
def unpack_call(): return "{}-{}".format(*(day() for _ in range(2)))
def star_kw(): return "{a}".format(**{"a": text()})
def literal(): return ast.literal_eval(repr(day()))
def eval_(): return eval("d + 1", {"d": day()})
def exec_():
    ns = {}; exec("import datetime\nx = datetime.date.today().day", ns); return ns["x"]
def eval_clock(): return eval("day() + 1")
def type_new(): return type("C" + str(day()), (), {}).__name__
def intern(): return sys.intern(text())
def rgb(): return colorsys.rgb_to_hls(day() / 31, 0, 0)
def logfmt():
    o = io.StringIO(); h = logging.StreamHandler(o); lg = logging.Logger("a"); lg.addHandler(h); lg.warning("%s %d", Txt(), day()); return o.getvalue()
import threading, queue, asyncio, concurrent.futures, time, select, signal
def frac_second(): return (day() - 30) / 1000
def ev_wait(): return threading.Event().wait(frac_second())
def lock_wait():
    l = threading.Lock(); l.acquire(); return l.acquire(timeout=abs(frac_second()))
def queue_wait():
    try: queue.Queue().get(timeout=abs(frac_second()))
    except queue.Empty: return "empty"
def queue_keep():
    q = queue.Queue(); q.put(text()); return q.get()
def simple_queue():
    q = queue.SimpleQueue(); q.put(text()); return q.get()
def aio():
    async def f(): await asyncio.sleep(abs(frac_second()) / 100); return text()
    return asyncio.run(f())
def aio_gather():
    async def g(): return day()
    async def f(): return await asyncio.gather(g(), g())
    return asyncio.run(f())
def futures():
    with concurrent.futures.ThreadPoolExecutor(1) as ex: return ex.submit(lambda a: a + 1, day()).result(timeout=5)
def select_(): return select.select([], [], [], abs(frac_second()) / 100)
def exit_code():
    try: sys.exit(day())
    except SystemExit as e: return e.code
def exec_str():
    ns = {"day": day}; exec("x = 1.5\nx += day()\ny = '%s' % day()", ns); return ns["x"], ns["y"]
def compiled(): return eval(compile("'-'.join([str(day())])", "x", "eval"))
def eval_kw(): return eval("[d for d in range(40) if d == day()]")
def future_flags(): return eval("lambda x: x + day()")(1)
def bytes_pct(): return b"%d" % day(), b"%s" % text().encode()
def mod_assign():
    s = "%s"; s %= Txt(); return s
def percent_many():
    try: return "%s" % (day(), 1)
    except TypeError as e: return str(e)
def percent_star(): return "%*d" % (day(), 5)
def percent_obj_attr(): return "%s %d %5.1f" % (Txt(), Num(), day() / 7)
def path_div():
    p = pathlib.PurePosixPath("/a"); p /= text(); return str(p)
def writelines_map():
    o = io.StringIO(); o.writelines(map(str, [day(), 5])); return o.getvalue()
def writelines_dict():
    o = io.StringIO(); o.writelines({text(): 1}); o.writelines({1: text()}.values()); return o.getvalue()
def writelines_zip():
    o = io.StringIO(); csv.writer(o).writerows(zip([day()], [text()])); return o.getvalue()
def json_nested(): return json.dumps({"a": [{"b": (day(), [day()])}], str(day()): 1})
def json_deep():
    x = day()
    for _ in range(30): x = [x]
    return json.dumps(x)
def json_key(): return json.dumps({day(): day() / 7})
def json_indent(): return json.dumps({"a": [day()]}, indent=1, sort_keys=True)
def json_nt():
    P = collections.namedtuple("P", "x y"); return json.dumps(P(day(), [day()]))
def json_twice():
    d = {"a": day()}; return json.dumps(d), json.dumps(d), d["a"] + 1
def shared():
    x = [day()]; return json.dumps([x, x]), x
def mean(): return statistics.pstdev([day(), 1.5])
def frac_mix(): return fractions.Fraction(3, 7) + day(), fractions.Fraction(3, 7) < day(), day() - fractions.Fraction(1, 2)
def dec_mix(): return decimal.Decimal("1.5") + day(), decimal.Decimal(30) < day(), day() > decimal.Decimal(30), day() == decimal.Decimal(31), 2 ** decimal.Decimal(2) + day()
def complex_mix(): return complex(1, 2) + day(), day() == complex(31), day() / 2j, day() != 1j
def float_mix(): return 1.5 < day(), 31.0 == day(), max(1.5, day()), min(30.5, day()), sorted([30.5, day()]), 31.0 in [day()], day() in (31.0, 2)
def tuple_float(): return (1.5, day()) < (1.5, 30.5), (day(), 1) < (30.5, 2)
def dict_float(): return {"a": 31.0} == {"a": day()}, {31.0: 1}.get(day())
def bisect_float(): return bisect.bisect([1.5, 10.5, 30.5], day()), bisect.insort([1.5], day())
def operator_float(): return operator.mul(1.5, day()), operator.lt(1.5, day()), operator.methodcaller("bit_length")(day())
def reduce_op(): return functools.reduce(operator.mul, [1.5, day(), 2]), functools.reduce(max, [1.5, day()])
def group_c(): return [k for k, _ in itertools.groupby([text(), "a"], str.upper)]
def star_c(): return list(itertools.starmap(math.pow, [(day(), 2)])), list(itertools.starmap("{}-{}".format, [(day(), 2)]))
def map_c(): return list(map(math.sqrt, [day()])), list(map(str.upper, [text()])), list(map(len, [text()])), list(map("{:03d}".format, [day()]))
def old_delta(): return OLD_DELTA * day(), day() * OLD_DELTA, OLD_DELTA < timedelta(days=day()), OLD_DATE + timedelta(day())
def number_attrs():
    x = day(); return x.real, x.imag, x.numerator, x.bit_length(), x.to_bytes(2, "big"), (x / 7).is_integer(), (x / 7).as_integer_ratio()
def number_types():
    x = day(); return type(x) is int, x.__class__ is int, isinstance(x, int), isinstance(x / 2, float), isinstance(x, (str, bool)), type(x / 2).__name__, callable(x)
def number_types2():
    import numbers; x = day(); return isinstance(x, numbers.Integral), isinstance(x, numbers.Real), isinstance(x / 7, numbers.Real), issubclass(type(x), int), type(x)(5)
def number_errs():
    out = []
    for f in (lambda: day() + "a", lambda: "a" + day(), lambda: day() < "a", lambda: [] < day(), lambda: day()[0], lambda: day().foo, lambda: day()(), lambda: len(day()), lambda: iter(day()), lambda: day() + None, lambda: object() * day(), lambda: day() / 0, lambda: {}[day()], lambda: [1][day()], lambda: int("x" + str(day()))):
        try: out.append(f())
        except Exception as e: out.append((type(e).__name__, str(e)))
    return out
def sentinel():
    m = object(); return day() == m, day() != m, day() is m, day() == [], day() == "a", text() == 5, day() == None, day() in ("a", None)
def user_op():
    class V:
        def __init__(self, x): self.x = x
        def __radd__(self, o): return V(o + self.x)
        def __add__(self, o): return V(self.x + o)
        def __eq__(self, o): return self.x == (o.x if isinstance(o, V) else o)
        def __gt__(self, o): return self.x > o
        def __rmul__(self, o): return o * self.x
    v = V(1.5); return (day() + v).x, (v + day()).x, day() == v, day() < v, day() * v
def slots_ret():
    class S:
        __slots__ = ("a", "b")
        def __init__(self): self.a = day(); self.b = [text()]
        def __repr__(self): return f"S({self.a},{self.b})"
    return S()
def obj_ret():
    class S:
        def __init__(self): self.a = {"x": (day(), [text()])}
        def __repr__(self): return f"S({self.a})"
    return S()
def deq_ret(): return collections.deque([day()]), collections.OrderedDict(a=day()), collections.Counter([day()]), frozenset([day()]), {day()}
def nt_nested():
    P = collections.namedtuple("P", "x"); return P(P([day()])), [P(day())]
def nested_deep():
    x = day()
    for _ in range(60): x = (x,)
    return x
def cyc():
    x = [day()]; x.append(x); return len(repr(x)), x[0]
def struct_ret(): return time.localtime()[:3], tuple(time.localtime())[2], time.gmtime().tm_mday
def time_fmt(): return time.strftime("%d", time.localtime()), time.strftime("%Y-%m-%d"), datetime.now().strftime("%A")
def raise_ret():
    raise KeyError(day())
def glob_fmt(): return "%(d)02d|%(t)s" % {"d": day(), "t": Txt()}
def fmt_attr(): return "{0.day} {0:%m} {a[0]}".format(date.today(), a=[day()])
def fmt_nested(): return "{:>{}}".format("a", day()), f"{'a':>{day()}}", f"{day()!r:>5}", f"{Txt()!s:>12}", f"{Txt()!r}", f"{Txt()!a}"
def str_enc(): return str(text().encode(), "ascii"), str(b"a", "ascii") + text()
def text_num(): return int(str(day())), float(str(day())), str(day()).isdigit(), str(day()).rjust(5, "0"), "31".startswith(str(day()))
def str_mapping(): return text().translate({45: None}), text().translate(str.maketrans("-", "/")), "x".join(text().split("-"))
def replace_(): return "D is $d".replace("$d", str(day())), text().replace("-", ""), "a-b".split(text()[4])
def dt_genuine(): return OLD_DATE.replace(day=day()), OLD_DATE < date.today(), date.today() - OLD_DATE > timedelta(1), OLD_DT.replace(hour=day() % 24)
def range_ops(): return day() in range(31, 40), range(day())[-1], range(0, 100, day())[1], list(reversed(range(day() % 4)))
def set_ops(): return sorted({day(), 5} | {1.5}), {day()} <= {31, 5}, {day(): 1}.keys() & {31}
def unpack_ops():
    a, *b = [day(), text()]; return a, b, [*range(day() % 3)], {**{"a": day()}}
def class_attr():
    class C: D = day(); T = f"{D}"
    return C.D, C.T, C().D + 1.5
def kw_default():
    def f(x=day()): return x * 1.5
    return f()
def exc_group():
    try: raise OSError(day(), "x")
    except OSError as e: return e.errno, str(e)
def urlenc(): return urllib.parse.urlencode({"d": day(), "t": text()})
def ordch(): return ord(chr(65 + day())), chr(65 + day()).lower()
def abs_float(): return abs(day() - 30.5), round(day() * 1.005, 2), math.fmod(day(), 7), math.hypot(day(), 1.5), int(day() / 7)
def compare_chain(): return 1.5 < day() < 30.5, 1 < day() <= 31
def sort_objs(): return sorted([text(), "2026-12-31x", "3"]), sorted([date.today(), date(2026, 12, 31)])[0].day
def lru_key():
    @functools.lru_cache
    def f(x): return x * 1.5
    return f(day()), f(31), f.cache_info().hits
def cached_text():
    d = {}; d[text()] = 1; return "2026-12-31" in d, d.get("2027-01-01"), list(d)
def memo_(): return bytes([day()]), bytearray([day()]), memoryview(bytes([day()]))[0]
def dump(): return pickle.loads(pickle.dumps({"a": [day(), text(), date.today()]})), copy.deepcopy([day()]) == [31]
OLD_DELTA, OLD_DATE, OLD_DT = timedelta(days=1), date(2020, 1, 1), datetime(2020, 1, 1)
# Native calls without any argument, which call back or read what they already hold.
def sqlite_during_fetch():
    c = sqlite3.connect(":memory:"); c.create_function("d", 1, lambda x: text() if x else "a")
    c.execute("create table t(a)"); c.executemany("insert into t values (?)", [(0,), (0,), (1,)])
    rows = c.execute("select d(a) from t"); return rows.fetchone(), rows.fetchone(), rows.fetchone()
def sqlite_rows():
    c = sqlite3.connect(":memory:"); c.create_function("d", 1, lambda x: text() if x else "a")
    c.execute("create table t(a)"); c.executemany("insert into t values (?)", [(0,), (0,), (1,)])
    return list(c.execute("select d(a) from t")), [r for r in c.execute("select d(a) from t")]
def ctypes_none():
    import ctypes
    f = ctypes.CFUNCTYPE(ctypes.c_int)(day); return f(), f() + 1
def ctypes_field():
    import ctypes
    v = ctypes.c_int(0); v.value = day(); a = (ctypes.c_int * 2)(); a[1] = day(); return v.value, a[1]
def buffers():
    b = bytearray(2); b[0] = day(); a = array.array("i", [0, 0]); a[1] = day(); m = memoryview(bytearray(1)); m[0] = day()
    return bytes(b), a.tolist(), m.tobytes()
def raw_file():
    class R(io.RawIOBase):
        def readable(self): return True
        def readinto(self, b): d = text().encode(); b[:len(d)] = d; self.readinto = lambda b: 0; return len(d)
    return io.BufferedReader(R()).read()
def reader_of_lines():
    class R:
        def __init__(self): self.n = 0
        def __iter__(self): return self
        def __next__(self):
            self.n += 1
            if self.n > 2: raise StopIteration
            return text() + ",1"
    return next(csv.reader(R())), list(csv.reader(R()))
def frames():
    def who(): return sys._getframe(1).f_code.co_name, sys._getframe().f_code.co_name
    return who(), day()
def weakref_dead():
    class T: pass
    import weakref
    out = []; t = T(); weakref.finalize(t, lambda: out.append(day())); del t; return out
def thread_result():
    import threading
    out = []; t = threading.Thread(target=lambda: out.append(day())); t.start(); t.join(); return out
def pool_result():
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(1) as ex: return ex.submit(day).result(), list(ex.map(lambda x: x + day(), [1, 2]))
def async_result():
    import asyncio
    async def f(): await asyncio.sleep(0); return day() * 1.5
    async def g(): return await asyncio.gather(f(), f())
    return asyncio.run(g())
def async_thread():
    import asyncio
    async def g(): return await asyncio.to_thread(day)
    return asyncio.run(g())
def object_with_dates():
    class T: pass
    t = T(); t.when = text(); return json.dumps(t, default=vars), pickle.loads(pickle.dumps(t.__dict__))
def thread_closure():
    import threading
    d, out = day(), []; t = threading.Thread(target=lambda x: out.append((d == 31, x + 1)), args=(d,)); t.start(); t.join(); return out
def pool_shared():
    return POOL.submit(lambda d: (d == 31, day()), day()).result()
def rows_of_rows():
    class Rows:
        def __iter__(self): return csv.reader(io_lines())
    def io_lines():
        for _ in range(2): yield text()
    a, b = Rows(); return list(Rows()), [*Rows()], a, b, dict(csv.reader(f"{x},{x}" for x in [text()]))
from concurrent.futures import ThreadPoolExecutor
POOL = ThreadPoolExecutor(1); POOL.submit(int).result()
# -- ordinary dates on the left of an operator, or as the owner of a method
EPOCH, BIRTH, HOUR, EIGHT = datetime(2020, 1, 1), date(2020, 1, 1), timedelta(hours=1), __import__("datetime").time(8)
def genuine_plus(): return str((EPOCH + (datetime.now() - EPOCH)).date()), BIRTH + (date.today() - BIRTH)
def genuine_minus(): return str(EPOCH - (EPOCH - datetime.now()))[:10], BIRTH - (BIRTH - date.today())
def genuine_in_place():
    x = BIRTH; x += date.today() - BIRTH; y = HOUR; y *= day(); return x, y
def genuine_replace(): return EPOCH.replace(day=day()), BIRTH.replace(day=day()), EIGHT.replace(minute=day())
def genuine_combine(): return datetime.combine(date.today(), EIGHT), datetime.combine(BIRTH, EIGHT.replace(minute=day()))
def genuine_deltas():
    d = date.today() - BIRTH
    return d + HOUR, HOUR + d, HOUR - d, HOUR * day(), d / HOUR, HOUR / d, d // HOUR, HOUR // d, divmod(HOUR * 90_000, d), divmod(d, HOUR)
def genuine_compare(): return max(BIRTH, date.today()), sorted([date.today(), BIRTH]), BIRTH < date.today(), sum([date.today() - BIRTH, HOUR], timedelta(0))
def genuine_unbound(): return datetime.__add__(EPOCH, date.today() - BIRTH), date.__sub__(BIRTH, date.today() - BIRTH), date.strftime(BIRTH, "%Y" + text())
def genuine_key(): return {date(2026, 12, 31): "last", date(2027, 1, 1): "first"}.get(date.today()), date.today() in {date(2027, 1, 1)}
class Stamp(datetime):
    pass
STAMP = Stamp(2020, 1, 1)
def subclass_plus(): return STAMP + (date.today() - BIRTH), type(STAMP + (date.today() - BIRTH)).__name__, STAMP - (date.today() - BIRTH), Stamp.combine(date.today(), EIGHT), Stamp.fromisoformat(text()), Stamp.strptime(text(), "%Y-%m-%d")
def date_types(): return type(date.today()) is date, type(datetime.now()) is datetime, isinstance(datetime.now(), date), datetime.now().__class__, {date: "d"}[type(date.today())], day()
def date_class_methods(): return list(map(date.fromisoformat, [text()])), list(map(datetime.strptime, [text()], ["%Y-%m-%d"])), date.today().max, date.today().fromordinal(700_000 + day())
def date_pickles(): return pickle.dumps([date.today(), day(), text(), date.today() - BIRTH]), copy.deepcopy({"d": date.today()})
# -- what is stored into native objects
import ctypes, xml.etree.ElementTree as ET
class Struct(ctypes.Structure): _fields_ = [("n", ctypes.c_int), ("s", ctypes.c_wchar_p)]
def native_attribute(): e = ET.Element("a"); e.text = text(); e.tail = text(); return ET.tostring(e)
def native_setattr(): e = ET.Element("a"); setattr(e, "text", text()); return ET.tostring(e)
def native_in_place(): e = ET.Element("a"); e.text = "it is "; e.text += text(); return ET.tostring(e)
def native_unpacked():
    e, f = ET.Element("a"), [0, 0]; e.text, (f[0], *f[1:]) = text(), (day(), day()); f[0], f[1] = f[1], f[0]; return ET.tostring(e), f
def native_chained(): e = ET.Element("a"); x = e.text = y = text(); return ET.tostring(e), x, y
def native_mapping(): e = ET.Element("a"); e.attrib["x"] = text(); e.set("y", text()); return ET.tostring(e)
def native_structure(): p = Struct(); p.n = day(); p.s = text(); p.n += day(); return p.n, p.s
def native_array(): a = array.array("i", [0] * 40); a[0] = day(); a[1:3] = array.array("i", [day(), 1]); a[day()] = 7; return a.tolist()
def native_bytes(): b = bytearray(4); b[0] = day(); memoryview(b)[1] = day(); b[2:3] = text().encode(); b[3] |= day(); return bytes(b)
class Counter:
    total = 0
    def add(self, n): self.total += n; self.seen = [0] * 3; self.seen[n % 3] += n; self.seen[1:] = [n]; self.seen[0:1] += [n]; return self
def ordinary_objects(): c = Counter().add(day()).add(1); c.name = "%s"; c.name %= day(); return vars(c)
def order_of_evaluation():
    log = []; say = lambda n, x: (log.append(n), x)[1]; o, l = types.SimpleNamespace(a=1), [1, 2, 3]
    say(1, o).a = say(2, day()); say(3, l)[say(4, 0)] = say(5, day()); say(6, o).a += say(7, day()); say(8, l)[say(9, 1)] -= say(10, day())
    i = 0; i, l[i] = 2, day(); l[i], i = 5, day(); return log, o.a, l, i
