"""
One place that decides which MongoDB every part of the project talks to.

Used by run.py and the web services (browseData, analyseData, and through
them the portal). Order of precedence for mongo_uri():

  1. MONGO_URI from the environment   (e.g. set on Render / a server)
  2. ATLAS_URI from <repo>/.env       (the default: MongoDB Atlas)
  3. mongodb://localhost:27017        (local development fallback)

If MONGO_PROXY is set (lab PC act4dws2, which has no direct internet), remote
connections are tunnelled through it; see tools/mongo_proxy.py.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCAL_URI = "mongodb://localhost:27017"
DB_NAME = "agri_db"

_env_loaded = False


def load_env() -> None:
    """Load <repo>/.env once. Never overrides variables already set."""
    global _env_loaded
    if _env_loaded:
        return
    _env_loaded = True
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env", override=False)


def _clean(value: str | None) -> str:
    return (value or "").strip().strip('"').strip("'")


def _encode_password(uri: str) -> str:
    """Percent-encode a literal @ in the password so the URI parser copes."""
    m = re.match(r"^(mongodb(?:\+srv)?://[^:]+:)(.+?)(@[^@]+)$", uri)
    if m:
        return m.group(1) + m.group(2).replace("@", "%40") + m.group(3)
    return uri


def _enable_proxy() -> None:
    try:
        from tools import mongo_proxy
    except ImportError:
        import mongo_proxy  # type: ignore[no-redef]
    mongo_proxy.enable()


def atlas_uri() -> str | None:
    """ATLAS_URI from the environment/.env, or None if it is not set."""
    load_env()
    uri = _clean(os.environ.get("ATLAS_URI"))
    if not uri:
        return None
    _enable_proxy()
    return _encode_password(uri)


def mongo_uri() -> str:
    """The MongoDB the web services should use (see module docstring)."""
    load_env()
    explicit = _clean(os.environ.get("MONGO_URI"))
    if explicit:
        _enable_proxy()
        return _encode_password(explicit)
    return atlas_uri() or LOCAL_URI


def client_kwargs(uri: str, timeout_ms: int = 15000) -> dict:
    """MongoClient keyword arguments suited to the URI (Stable API for Atlas)."""
    kwargs: dict = {"serverSelectionTimeoutMS": timeout_ms}
    if uri.startswith("mongodb+srv"):
        from pymongo.server_api import ServerApi
        kwargs["server_api"] = ServerApi("1")
    return kwargs


def safe(uri: str) -> str:
    """URI with the password masked, for logs."""
    return re.sub(r"://([^:]+):[^@]+@", r"://\1:***@", uri)
