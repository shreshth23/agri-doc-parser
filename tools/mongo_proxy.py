"""
Route PyMongo connections through an HTTP CONNECT proxy (e.g. the IITD proxy).

PyMongo has no proxy option, and the lab PC (act4dws2) has no direct
internet: everything must go through proxy62.iitd.ac.in:3128, and only while
`bash ~/proxy.sh` is logged in (keep it running in tmux).

Usage (run.py does this for --target atlas):
    import mongo_proxy; mongo_proxy.enable()     # before MongoClient(...)

The proxy comes from MONGO_PROXY (e.g. http://proxy62.iitd.ac.in:3128) in the
environment or .env. If it is unset, nothing is patched and connections are
direct, so the same code works on a machine with normal internet.
"""

from __future__ import annotations

import os
import socket
from urllib.parse import urlparse

_enabled = False


def _tunnel(proxy_host: str, proxy_port: int, address, options) -> socket.socket:
    host, port = address
    timeout = getattr(options, "connect_timeout", None) or 20.0
    sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, True)
        sock.sendall(
            f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode()
        )
        reply = b""
        while b"\r\n\r\n" not in reply:
            chunk = sock.recv(4096)
            if not chunk:
                break
            reply += chunk
            if len(reply) > 65536:
                break
        status = reply.split(b"\r\n", 1)[0].decode(errors="replace")
        if " 200" not in status:
            raise OSError(
                f"proxy {proxy_host}:{proxy_port} refused CONNECT {host}:{port}: "
                f"{status or 'no reply'} (is ~/proxy.sh logged in?)"
            )
        return sock
    except Exception:
        sock.close()
        raise


def enable(proxy_url: str | None = None) -> bool:
    """Patch PyMongo to tunnel through the proxy. Returns True if enabled."""
    global _enabled
    if _enabled:
        return True
    proxy_url = proxy_url or os.environ.get("MONGO_PROXY", "").strip()
    if not proxy_url:
        return False
    u = urlparse(proxy_url if "://" in proxy_url else f"http://{proxy_url}")
    proxy_host, proxy_port = u.hostname, u.port or 3128

    import pymongo.pool_shared as ps

    original = ps._create_connection

    def _create_connection(address, options):
        host = address[0]
        if host.endswith(".sock") or host in ("localhost", "127.0.0.1", "::1"):
            return original(address, options)
        return _tunnel(proxy_host, proxy_port, address, options)

    ps._create_connection = _create_connection
    _enabled = True
    print(f"  [mongo_proxy] tunnelling MongoDB through {proxy_host}:{proxy_port}")
    return True
