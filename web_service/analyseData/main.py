"""
VARTA-Seeds Data Analyser — FastAPI backend
Run:  uvicorn main:app --reload --port 8001
"""

import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure

# Database: MONGO_URI env (e.g. on Render) > ATLAS_URI in <repo>/.env > local
# Mongo. On the lab PC, MONGO_PROXY in .env tunnels it. See tools/db_config.py.
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root
from tools.db_config import mongo_uri  # noqa: E402
MONGO_URI  = mongo_uri()
DB_NAME    = "agri_db"
COLLECTION = "varieties"
LOC_COL    = "locations"
PORT       = int(os.environ.get("PORT", 8001))
HERE       = Path(__file__).parent

TOLERANCE_FIELDS = ["heat", "frost", "drought", "salinity", "water_stagnation", "temperature"]

_col     = None
_loc_col = None
_db_error: str | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _col, _loc_col, _db_error
    safe_uri = re.sub(r"://([^:]+):[^@]+@", r"://\1:***@", MONGO_URI)
    client = None
    try:
        kwargs: dict = {"serverSelectionTimeoutMS": 8000}
        if MONGO_URI.startswith("mongodb+srv"):
            from pymongo.server_api import ServerApi
            kwargs["server_api"] = ServerApi("1")
        client   = MongoClient(MONGO_URI, **kwargs)
        client.admin.command("ping")
        _col     = client[DB_NAME][COLLECTION]
        _loc_col = client[DB_NAME][LOC_COL]
        print(f"MongoDB connected -> {safe_uri}")
    except Exception as exc:
        _db_error = f"Cannot connect to MongoDB ({safe_uri}): {exc}"
        print(f"ERROR: {_db_error}")
    yield
    if client:
        client.close()


app = FastAPI(title="VARTA-Seeds Analyser", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])


def require_db():
    if _col is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=503, detail=_db_error or "DB not connected")


# ── Helpers ───────────────────────────────────────────────────────────────────

DTF_DURATION_RANGES = {
    "short":  (0,   82),
    "medium": (82,  99),
    "long":   (99, 999),
}

def _build_filter_query(
    has_district: bool,
    has_suit_states: bool,
    has_suit_districts: bool,
    has_agronomic: bool,
    has_yield: bool,
    has_tolerance: bool,
    has_maturity: bool,
    has_irrigation: bool,
    has_dtf: bool,
    has_dtm: bool,
    crop: list[str],
    category: list[str],
    source_pdf: list[str],
    applicant_type: str,
    variety_type: list[str],
    classification: list[str],
    duration_class: list[str],
) -> dict:
    q: dict = {}

    if has_district:
        q["applicant_district"] = {"$nin": [None, "", []]}
    if has_suit_states:
        q["states"] = {"$exists": True, "$not": {"$size": 0}, "$ne": None}
    if has_suit_districts:
        q["districts"] = {"$exists": True, "$not": {"$size": 0}, "$ne": None}
    if has_agronomic:
        q["agronomic_attributes"] = {"$exists": True, "$not": {"$in": [None, {}]}}
    if has_yield:
        q["agronomic_attributes.yield_potential"] = {"$exists": True, "$ne": None}
    if has_tolerance:
        tol_clauses = [
            {f"agronomic_attributes.tolerance_{tf}": {"$exists": True, "$ne": None}}
            for tf in TOLERANCE_FIELDS
        ]
        existing = q.get("$or")
        if existing:
            q["$and"] = [{"$or": existing}, {"$or": tol_clauses}]
            del q["$or"]
        else:
            q["$or"] = tol_clauses
    if has_maturity:
        q["maturity"] = {"$nin": [None, ""]}
    if has_irrigation:
        q["irrigation"] = {"$nin": [None, ""]}
    if has_dtf:
        q["agronomic_attributes.days_to_flowering"] = {"$type": "number"}
    if has_dtm:
        q["agronomic_attributes.days_to_maturity"] = {"$type": "number"}

    if crop:
        q["crop_name"] = {"$in": crop} if len(crop) > 1 else crop[0]
    if category:
        q["category"] = {"$in": category} if len(category) > 1 else category[0]
    if source_pdf:
        q["source_pdf"] = {"$in": source_pdf} if len(source_pdf) > 1 else source_pdf[0]
    if applicant_type == "individual":
        q["applicant_is_human"] = True
    elif applicant_type == "institutional":
        q["applicant_is_human"] = False
    if variety_type:
        q["variety_type"] = {"$in": variety_type} if len(variety_type) > 1 else variety_type[0]
    if classification:
        q["classification"] = {"$in": classification} if len(classification) > 1 else classification[0]

    # Duration class filter — translates to DTF range(s)
    if duration_class:
        clauses = []
        for dc in duration_class:
            if dc in DTF_DURATION_RANGES:
                lo, hi = DTF_DURATION_RANGES[dc]
                clauses.append({"agronomic_attributes.days_to_flowering": {"$gte": lo, "$lt": hi}})
        if clauses:
            existing_or = q.get("$or")
            if existing_or:
                q["$and"] = q.get("$and", []) + [{"$or": existing_or}, {"$or": clauses}]
                del q["$or"]
            else:
                q["$or"] = clauses

    return q


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(HERE / "index.html")


@app.get("/api/meta")
def get_meta() -> dict:
    require_db()
    def distinct(field):
        return sorted(v for v in _col.distinct(field) if isinstance(v, str) and v.strip())

    total         = _col.count_documents({})
    has_district  = _col.count_documents({"applicant_district": {"$nin": [None, "", []]}})
    has_states    = _col.count_documents({"states": {"$exists": True, "$not": {"$size": 0}, "$ne": None}})
    has_districts = _col.count_documents({"districts": {"$exists": True, "$not": {"$size": 0}, "$ne": None}})
    has_agro      = _col.count_documents({"agronomic_attributes": {"$not": {"$in": [None, {}]}}})
    has_yield     = _col.count_documents({"agronomic_attributes.yield_potential": {"$exists": True, "$ne": None}})
    has_maturity  = _col.count_documents({"maturity": {"$nin": [None, ""]}})
    has_irrigation= _col.count_documents({"irrigation": {"$nin": [None, ""]}})
    has_tol       = _col.count_documents({"$or": [
        {f"agronomic_attributes.tolerance_{tf}": {"$exists": True, "$ne": None}}
        for tf in TOLERANCE_FIELDS
    ]})
    has_dtf_count = _col.count_documents({"agronomic_attributes.days_to_flowering": {"$type": "number"}})
    has_dtm_count = _col.count_documents({"agronomic_attributes.days_to_maturity":  {"$type": "number"}})

    tol_breakdown = {}
    for tf in TOLERANCE_FIELDS:
        fp = f"agronomic_attributes.tolerance_{tf}"
        tol_breakdown[tf] = {
            "present":   _col.count_documents({fp: {"$exists": True, "$ne": None}}),
            "sensitive": _col.count_documents({fp: "sensitive"}),
            "moderate":  _col.count_documents({fp: "moderate"}),
            "tolerant":  _col.count_documents({fp: "tolerant"}),
        }

    # geo resolution
    geo = {}
    if _loc_col is not None:
        for level in ("village", "tehsil", "district", "state", "unresolved"):
            geo[level] = _loc_col.count_documents({"applicant_geo.point_level": level})

    return {
        "total": total,
        "field_counts": {
            "applicant_district":   has_district,
            "suitability_states":   has_states,
            "suitability_districts":has_districts,
            "agronomic_attributes": has_agro,
            "yield_potential":      has_yield,
            "any_tolerance":        has_tol,
            "maturity":             has_maturity,
            "irrigation":           has_irrigation,
            "days_to_flowering":    has_dtf_count,
            "days_to_maturity":     has_dtm_count,
        },
        "tolerance_breakdown": tol_breakdown,
        "geo_resolution": geo,
        "crops":           distinct("crop_name"),
        "categories":      distinct("category"),
        "source_pdfs":     distinct("source_pdf"),
        "variety_types":   distinct("variety_type"),
        "classifications": distinct("classification"),
    }


@app.get("/api/summary")
def get_summary(
    has_district:       Annotated[bool,       Query()] = False,
    has_suit_states:    Annotated[bool,       Query()] = False,
    has_suit_districts: Annotated[bool,       Query()] = False,
    has_agronomic:      Annotated[bool,       Query()] = False,
    has_yield:          Annotated[bool,       Query()] = False,
    has_tolerance:      Annotated[bool,       Query()] = False,
    has_maturity:       Annotated[bool,       Query()] = False,
    has_irrigation:     Annotated[bool,       Query()] = False,
    has_dtf:            Annotated[bool,       Query()] = False,
    has_dtm:            Annotated[bool,       Query()] = False,
    crop:               Annotated[list[str],  Query()] = [],
    category:           Annotated[list[str],  Query()] = [],
    source_pdf:         Annotated[list[str],  Query()] = [],
    applicant_type:     Annotated[str,        Query()] = "",
    variety_type:       Annotated[list[str],  Query()] = [],
    classification:     Annotated[list[str],  Query()] = [],
    duration_class:     Annotated[list[str],  Query()] = [],
) -> dict:
    require_db()
    q = _build_filter_query(
        has_district, has_suit_states, has_suit_districts,
        has_agronomic, has_yield, has_tolerance, has_maturity, has_irrigation,
        has_dtf, has_dtm,
        crop, category, source_pdf, applicant_type, variety_type, classification,
        duration_class,
    )
    total = _col.count_documents(q)

    def agg(group_field, limit=50):
        return list(_col.aggregate([
            {"$match": q},
            {"$group": {"_id": f"${group_field}", "count": {"$sum": 1}}},
            {"$sort":  {"count": -1}},
            {"$limit": limit},
        ]))

    def agg_unwind(field, limit=40):
        return list(_col.aggregate([
            {"$match": q},
            {"$unwind": f"${field}"},
            {"$group": {"_id": f"${field}", "count": {"$sum": 1}}},
            {"$sort":  {"count": -1}},
            {"$limit": limit},
        ]))

    crops_agg      = agg("crop_name")
    category_agg   = agg("category")
    source_agg     = agg("source_pdf")
    states_agg     = agg_unwind("states_normalized") or agg_unwind("states")
    maturity_agg   = agg("maturity")
    irrigation_agg = agg("irrigation")
    season_agg     = agg_unwind("season")

    def _bucket_agg(field, boundaries, labels):
        raw = list(_col.aggregate([
            {"$match": {**q, field: {"$type": "number"}}},
            {"$bucket": {
                "groupBy": f"${field}",
                "boundaries": boundaries,
                "default": "Other",
                "output": {"count": {"$sum": 1}},
            }},
        ]))
        result = [
            {"name": labels[boundaries.index(d["_id"])] if d["_id"] in boundaries[:-1] else str(d["_id"]),
             "count": d["count"]}
            for d in raw if d["_id"] != "Other"
        ] + [{"name": "Other", "count": d["count"]} for d in raw if d["_id"] == "Other"]
        return result

    # Days to flowering bucketed — Short (<82), Medium (82–99), Long (≥99)
    flowering_agg = _bucket_agg(
        "agronomic_attributes.days_to_flowering",
        [0, 55, 70, 82, 99, 120, 999],
        ["<55", "55–70", "70–82 (Short)", "82–99 (Medium)", "99–120 (Long)", "120+"],
    )

    # Days to maturity bucketed
    maturity_days_agg = _bucket_agg(
        "agronomic_attributes.days_to_maturity",
        [0, 80, 100, 115, 130, 143, 160, 999],
        ["<80", "80–100", "100–115 (Short)", "115–130", "130–143 (Medium)", "143–160 (Long)", "160+"],
    )

    # Duration class counts within filtered set (for sidebar badge display)
    duration_counts = {
        dc: _col.count_documents({**q,
            "agronomic_attributes.days_to_flowering": {"$gte": lo, "$lt": hi, "$type": "number"}})
        for dc, (lo, hi) in DTF_DURATION_RANGES.items()
    }

    # field presence within filtered set
    def present(field):
        return _col.count_documents({**q, field: {"$nin": [None, "", []]}})

    field_fill = {
        "applicant_district":    present("applicant_district"),
        "suitability_states":    _col.count_documents({**q, "states": {"$exists": True, "$not": {"$size": 0}}}),
        "suitability_districts": _col.count_documents({**q, "districts": {"$exists": True, "$not": {"$size": 0}}}),
        "yield_potential":       present("agronomic_attributes.yield_potential"),
        "days_to_maturity":      present("agronomic_attributes.days_to_maturity"),
        "any_tolerance":         _col.count_documents({**q, "$or": [
            {f"agronomic_attributes.tolerance_{tf}": {"$exists": True, "$ne": None}}
            for tf in TOLERANCE_FIELDS
        ]}),
        "maturity":              present("maturity"),
        "irrigation":            present("irrigation"),
        "soil_fertility":        present("soil_fertility"),
        "commercialization_date":present("commercialization_date"),
    }

    return {
        "total":           total,
        "field_fill":      field_fill,
        "duration_counts": duration_counts,
        "by_crop":         [{"name": d["_id"] or "—", "count": d["count"]} for d in crops_agg],
        "by_category":     [{"name": d["_id"] or "—", "count": d["count"]} for d in category_agg],
        "by_source":       [{"name": d["_id"] or "—", "count": d["count"]} for d in source_agg],
        "by_state":        [{"name": d["_id"] or "—", "count": d["count"]} for d in states_agg],
        "by_maturity":     [{"name": d["_id"] or "—", "count": d["count"]} for d in maturity_agg],
        "by_irrigation":   [{"name": d["_id"] or "—", "count": d["count"]} for d in irrigation_agg],
        "by_season":       [{"name": d["_id"] or "—", "count": d["count"]} for d in season_agg],
        "by_flowering":    flowering_agg,
        "by_maturity_days":maturity_days_agg,
    }


@app.get("/api/records")
def get_records(
    has_district:       Annotated[bool,       Query()] = False,
    has_suit_states:    Annotated[bool,       Query()] = False,
    has_suit_districts: Annotated[bool,       Query()] = False,
    has_agronomic:      Annotated[bool,       Query()] = False,
    has_yield:          Annotated[bool,       Query()] = False,
    has_tolerance:      Annotated[bool,       Query()] = False,
    has_maturity:       Annotated[bool,       Query()] = False,
    has_irrigation:     Annotated[bool,       Query()] = False,
    has_dtf:            Annotated[bool,       Query()] = False,
    has_dtm:            Annotated[bool,       Query()] = False,
    crop:               Annotated[list[str],  Query()] = [],
    category:           Annotated[list[str],  Query()] = [],
    source_pdf:         Annotated[list[str],  Query()] = [],
    applicant_type:     Annotated[str,        Query()] = "",
    variety_type:       Annotated[list[str],  Query()] = [],
    classification:     Annotated[list[str],  Query()] = [],
    duration_class:     Annotated[list[str],  Query()] = [],
    page:               Annotated[int,        Query(ge=1)] = 1,
    limit:              Annotated[int,        Query(ge=1, le=200)] = 50,
) -> dict:
    require_db()
    q = _build_filter_query(
        has_district, has_suit_states, has_suit_districts,
        has_agronomic, has_yield, has_tolerance, has_maturity, has_irrigation,
        has_dtf, has_dtm,
        crop, category, source_pdf, applicant_type, variety_type, classification,
        duration_class,
    )
    total = _col.count_documents(q)
    docs  = list(_col.find(q).skip((page-1)*limit).limit(limit))
    for d in docs:
        d["_id"] = str(d["_id"])
    return {"total": total, "page": page, "limit": limit, "data": docs}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="localhost", port=PORT, reload=True)
