"""Run a third-party test suite without network, proxy settings or credentials.

    unshare -n python isolated.py command …
"""
import fcntl
import os
import re
import socket
import struct
import sys

with socket.socket() as s:
    request = struct.pack("16sh", b"lo", 0)
    flags = struct.unpack("16sh", fcntl.ioctl(s, 0x8913, request))[1]
    fcntl.ioctl(s, 0x8914, struct.pack("16sh", b"lo", flags | 1))
for name in list(os.environ):
    if re.search("PROXY|TOKEN|SECRET|PASSWORD|CREDENTIAL|ACCESS_KEY|AWS_", name, re.I):
        del os.environ[name]
os.execvp(sys.argv[1], sys.argv[1:])
