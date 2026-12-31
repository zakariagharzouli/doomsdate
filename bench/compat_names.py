"""Names removed from the standard library since, put back for old projects."""
import base64
import collections
import collections.abc
import inspect

for _n in collections.abc.__all__:
    setattr(collections, _n, getattr(collections.abc, _n))
base64.decodestring, base64.encodestring = base64.decodebytes, base64.encodebytes
if not hasattr(inspect, "getargspec"):
    inspect.getargspec = lambda f: inspect.ArgSpec(*inspect.getfullargspec(f)[:4])
    inspect.ArgSpec = collections.namedtuple("ArgSpec", "args varargs keywords defaults")
