"""Newline-delimited JSON between the brain and the gate.

On macOS/Linux this is a Unix socket and the kernel tells the gate which user is on
the other end, so the brain can't pretend to be someone else. Windows has no such
socket in Python, so there it is a localhost port plus a secret key. In locked mode the
key is in a file that Windows only lets the AI's own account read, so holding the key
proves who is calling.
"""

from __future__ import annotations

import ctypes
import json
import os
import socket
import struct
import sys
from pathlib import Path

MAX_LINE = 32 * 1024 * 1024  # screenshots travel as base64


def is_tcp(address: str) -> bool:
    return address.startswith("tcp:")


def tcp_parts(address: str) -> tuple[str, int]:
    _, host, port = address.split(":")
    if host != "127.0.0.1":
        raise ValueError("the gate only listens on 127.0.0.1")
    return host, int(port)


def peer_uid(sock: socket.socket) -> int:
    """The user id of the process on the other end, as reported by the kernel."""
    if sys.platform.startswith("linux"):
        raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        return struct.unpack("3i", raw)[1]
    libc = ctypes.CDLL(None, use_errno=True)
    uid, gid = ctypes.c_uint32(), ctypes.c_uint32()
    if libc.getpeereid(sock.fileno(), ctypes.byref(uid), ctypes.byref(gid)) != 0:
        raise OSError(ctypes.get_errno(), "getpeereid failed")
    return uid.value


def read_line(stream) -> dict | None:
    line = stream.readline(MAX_LINE + 1)
    if not line:
        return None
    if len(line) > MAX_LINE:
        raise ValueError("message too large")
    message = json.loads(line)
    if not isinstance(message, dict):
        raise ValueError("expected a JSON object")
    return message


def write_line(stream, message: dict) -> None:
    stream.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
    stream.flush()


def connect(address: str, token_file: str | None = None, timeout: float | None = None) -> socket.socket:
    if is_tcp(address):
        sock = socket.create_connection(tcp_parts(address), timeout=timeout)
        token = Path(os.path.expanduser(token_file or "")).read_text(encoding="utf-8").strip()
        sock.sendall(json.dumps({"token": token}).encode() + b"\n")
        return sock
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    sock.connect(os.path.expanduser(address))
    return sock
