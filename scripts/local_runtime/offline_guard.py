"""G1 Python-only egress guard. This is a test boundary, not an OS sandbox."""

import ipaddress
import json
import os
from pathlib import Path
import socket
import sys


def install():
    original = socket.getaddrinfo
    log_path = (
        Path(os.environ["DEEPTUTOR_HOME"]).parent / "runtime-evidence" / "blocked-egress.jsonl"
    )
    log_path.parent.mkdir(parents=True, exist_ok=True)

    def allowed(host):
        if host in (None, "", "localhost"):
            return True
        try:
            return ipaddress.ip_address(str(host).split("%")[0]).is_loopback
        except ValueError:
            return False

    def deny(host, operation):
        with log_path.open("a") as f:
            f.write(json.dumps({"operation": operation, "host": str(host)}) + "\n")
        raise PermissionError("G1 offline test allows loopback connections only")

    def resolve(host, *args, **kwargs):
        if not allowed(host):
            deny(host, "getaddrinfo")
        return original(host, *args, **kwargs)

    def audit(event, args):
        if event == "socket.connect":
            address = args[1]
            if isinstance(address, tuple) and address and not allowed(address[0]):
                deny(address[0], event)

    socket.getaddrinfo = resolve
    sys.addaudithook(audit)
