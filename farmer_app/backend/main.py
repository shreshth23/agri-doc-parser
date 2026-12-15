"""
Farmer app — "Which rice varieties suit my district?" — FastAPI backend.

An independent app (not part of the web_service portal). It serves the page in
../frontend/ and a small JSON API over tools/advisor, which scores every rice
variety we hold for one district and runs the rule engine's checks with the
farmer's answers about the field.

Run (from this folder):  uvicorn main:app --port 8010
"""

import contextlib
import gzip
import io
import os
import sys
from pathlib import Path
from typing import Annotated, Literal, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, Response

HERE = Path(__file__).resolve().parent
FRONTEND = HERE.parent / "frontend"
REPO_ROOT = HERE.parent.parent          # agri-doc-parser/
sys.path.append(str(REPO_ROOT))         # append: agri-doc-parser/ has its own main.py

import geo  # noqa: E402  (backend/geo.py)
from tools.advisor.recommend import Advisor  # noqa: E402
from tools.rules.engine import rule_metadata  # noqa: E402

PORT = int(os.environ.get("PORT", 8010))
Water = Literal["", "rainfed", "irrigated"]
Establishment = Literal["", "transplanted", "direct_seeded"]
Sowing = Literal["", "on_time", "1_week_late", "2_weeks_late"]
Land = Literal["", "upland", "medium", "lowland", "deepwater"]
DURATIONS = ("short", "medium", "long")

_advisor: Optional[Advisor] = None


def advisor() -> Advisor:
    global _advisor
    if _advisor is None:
        with contextlib.redirect_stdout(io.StringIO()):   # the CSV loaders print one line per file
            _advisor = Advisor()
    return _advisor


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    advisor()
    yield


app = FastAPI(title="Rice variety advisor", version="1.0.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024)


def _farm(water: str, establishment: str, sowing: str, land: str = "") -> dict:
    return {k: v for k, v in (("water_regime", water), ("establishment_method", establishment),
                              ("sowing", sowing), ("land_type", land)) if v}


def _durations(value: str) -> str:
    """'all' or a comma list of short/medium/long."""
    if value in ("", "all"):
        return "all"
    items = [d.strip() for d in value.split(",") if d.strip()]
    if not items or any(d not in DURATIONS for d in items):
        raise HTTPException(status_code=400, detail=f"duration must be 'all' or a comma list of {DURATIONS}")
    return ",".join(items)


def _quiet(fn, *args, **kwargs):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return fn(*args, **kwargs)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc.args[0]))


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND / "index.html")


_map_bytes: dict[str, bytes] = {}


@app.get("/api/map")
def district_map(request: Request) -> Response:
    """Simplified district and state outlines, districts named as /api/recommend
    expects. Built once into backend/cache/ (see geo.py), gzipped once here."""
    if not _map_bytes:
        names = {code: name for name, code in advisor().index.code_of.items()}
        raw = geo.load(REPO_ROOT / "geodata" / "SOI_district_india.geojson", HERE / "cache" / "map.json", names)
        _map_bytes.update(raw=raw, gzip=gzip.compress(raw, 6))
    headers = {"Cache-Control": "public, max-age=86400", "Vary": "Accept-Encoding"}
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(_map_bytes["gzip"], media_type="application/json", headers={**headers, "Content-Encoding": "gzip"})
    return Response(_map_bytes["raw"], media_type="application/json", headers=headers)


@app.get("/api/districts")
def districts() -> dict:
    """{state: [district, ...]} — the Survey of India districts we have weather and soil for."""
    return advisor().index.by_state()


@app.get("/api/rules")
def rules() -> list[dict]:
    """The checks, with their plain names and sentences in English and Hindi."""
    a = advisor()
    out = []
    for r in a.rules:
        m = rule_metadata(r, a.catalog)
        out.append({
            "id": m["id"], "short_name": m["short_name"] or m["name"], "short_name_hi": m["short_name_hi"],
            "plain": m["plain"], "plain_hi": m["plain_hi"], "confidence": m["confidence"],
            # what a check needs; kind "farm" = a question for the farmer, "variety" = a recorded trait
            "requires": [{"id": n, "kind": "farm" if n in m["farm_inputs"] else "variety",
                          "label": (m["variety_inputs"].get(n) or {}).get("label") or n,
                          "label_hi": (m["variety_inputs"].get(n) or {}).get("label_hi")} for n in m["requires"]],
            "farm_context": m["farm_context"], "farm_inputs": m["farm_inputs"],
            "uses_weather": bool(m["signals"]), "caveats": m["caveats"], "evidence": m["evidence"],
        })
    return out


@app.get("/api/recommend")
def recommend(
    district: Annotated[str, Query()],
    water: Annotated[Water, Query(description="Is the field rainfed or irrigated?")] = "",
    establishment: Annotated[Establishment, Query(description="Transplanted or sown directly?")] = "",
    sowing: Annotated[Sowing, Query(description="Sowing time relative to the monsoon onset.")] = "",
    land: Annotated[Land, Query(description="Upland, medium land, low land or deep water.")] = "",
    duration: Annotated[str, Query(description="'all', or a comma list of short / medium / long.")] = "all",
) -> dict:
    """Every scorable rice variety for this district, best match first."""
    return _quiet(advisor().recommend, district, _farm(water, establishment, sowing, land), _durations(duration))


@app.get("/api/variety")
def variety(
    key: Annotated[str, Query(description="Registration number from /api/recommend")],
    district: Annotated[str, Query()],
    water: Annotated[Water, Query()] = "",
    establishment: Annotated[Establishment, Query()] = "",
    sowing: Annotated[Sowing, Query()] = "",
    land: Annotated[Land, Query()] = "",
) -> dict:
    """One variety in full for this district: every home district's match,
    its known traits and every check with its numbers."""
    return _quiet(advisor().variety_detail, key, district, _farm(water, establishment, sowing, land))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="localhost", port=PORT)
