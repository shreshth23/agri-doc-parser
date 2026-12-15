"""
Lookup helpers for the uploaded pan-India boundary files.

Uses:
  - State_pan_india.json    properties.Name
  - District_pan_india.json properties.Name
  - SOI_tehsil.json         properties.STATE / District / TEHSIL

All bboxes are GeoJSON bboxes: [minLon, minLat, maxLon, maxLat].
"""

import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Optional

from .district_aliases import resolve_alias as _resolve_district_rename
from .district_aliases import BOUNDARY_FILE_ALIASES

ROOT = Path(__file__).resolve().parent.parent  # agri-doc-parser/

INDIA_POINT = {"type": "Point", "coordinates": [78.9629, 20.5937]}

STATE_ALIASES: dict[str, Optional[str]] = {
    # ── All India ──────────────────────────────────────────────────────────────
    "allindia": None,
    "entirecountry": None,
    "wholecountry": None,
    "pan india": None,
    "panindia": None,

    # ── State abbreviations (2–3 letter RTO / official codes) ─────────────────
    "an": "Andaman & Nicobar",
    "ap": "Andhra Pradesh",
    "ar": "Arunachal Pradesh",
    "arp": "Arunachal Pradesh",
    "as": "Assam",
    "bi": "Bihar",
    "bh": "Bihar",
    "br": "Bihar",
    "cg": "Chhattisgarh",
    "ch": "Chhattisgarh",
    "ct": "Chhattisgarh",
    "ga": "Goa",
    "gj": "Gujarat",
    "goa": "Goa",
    "ha": "Haryana",
    "hr": "Haryana",
    "hp": "Himachal Pradesh",
    "jh": "Jharkhand",
    "jk": "Jammu & Kashmir",
    "ka": "Karnataka",
    "kn": "Karnataka",
    "kl": "Kerala",
    "ke": "Kerala",
    "ld": "Lakshadweep",
    "mh": "Maharashtra",
    "ms": "Maharashtra",
    "ml": "Meghalaya",
    "mn": "Manipur",
    "mp": "Madhya Pradesh",
    "mz": "Mizoram",
    "ne": None,
    "nl": "Nagaland",
    "nw": None,
    "od": "Odisha",
    "or": "Odisha",
    "pb": "Punjab",
    "pj": "Punjab",
    "py": "Puducherry",
    "rj": "Rajasthan",
    "rn": "Rajasthan",
    "sk": "Sikkim",
    "tg": "Telangana",
    "tn": "Tamil Nadu",
    "tl": "Telangana",
    "tr": "Tripura",
    "ts": "Telangana",
    "ua": "Uttarakhand",
    "uk": "Uttarakhand",
    "up": "Uttar Pradesh",
    "wb": "West Bengal",

    # ── Alternate spellings / old names ───────────────────────────────────────
    "andamanandnicobar": "Andaman & Nicobar",
    "andamanandnicobarislands": "Andaman & Nicobar",
    "andamannicobar": "Andaman & Nicobar",
    "arunachalpradesh": "Arunachal Pradesh",
    "assam": "Assam",
    "bihar": "Bihar",
    "chattisgarh": "Chhattisgarh",
    "chhatisgarh": "Chhattisgarh",
    "delhi": "Delhi",
    "nctofdelhi": "Delhi",
    "delhincr": "Delhi",
    "ncr": "Delhi",
    "delhiandncr": "Delhi",
    "gujrat": "Gujarat",
    "himachalpradesh": "Himachal Pradesh",
    "jammuandkashmir": "Jammu & Kashmir",
    "jammukashmir": "Jammu & Kashmir",
    "jkstate": "Jammu & Kashmir",
    "karnataka": "Karnataka",
    "kerala": "Kerala",
    "ladakh": "Ladakh",
    "leh": "Ladakh",
    "maharashtra": "Maharashtra",
    "madhyapradesh": "Madhya Pradesh",
    "manipur": "Manipur",
    "meghalaya": "Meghalaya",
    "mizoram": "Mizoram",
    "nagaland": "Nagaland",
    "odisha": "Odisha",
    "orissa": "Odisha",
    "pondicherry": "Puducherry",
    "puducherry": "Puducherry",
    "punjab": "Punjab",
    "rajasthan": "Rajasthan",
    "sikkim": "Sikkim",
    "telangana": "Telangana",
    "tamilnadu": "Tamil Nadu",
    "tripura": "Tripura",
    "uttrakhand": "Uttarakhand",
    "uttaranchal": "Uttarakhand",
    "utterpradesh": "Uttar Pradesh",
    "uttarpradesh": "Uttar Pradesh",
    "westbengal": "West Bengal",

    # ── UP sub-region strings ──────────────────────────────────────────────────
    "easternup": "Uttar Pradesh",
    "easternuttarpradesh": "Uttar Pradesh",
    "westernup": "Uttar Pradesh",
    "westernuttarpradesh": "Uttar Pradesh",
    "centralup": "Uttar Pradesh",
    "easternandcentralup": "Uttar Pradesh",
    "easternandwesternup": "Uttar Pradesh",

    # ── Agro-climatic / ICAR zone labels → drop (no single-state mapping) ─────
    "central": None,
    "centralzone": None,
    "centralindia": None,
    "centralandsouthzone": None,
    "centralandeastindia": None,
    "centralandwesternpartsofu": None,   # truncated "Central and Western Parts of UP"
    "centralandwesternuttar": None,
    "centralandsouthindia": None,
    "centralandwesternpartsofuttarpradesh": None,
    "north": None,
    "northzone": None,
    "northindia": None,
    "northplains": None,
    "northplainzone": None,
    "northplainszones": None,
    "northandnortheast": None,
    "northandnortheastirrigated": None,
    "northandcentralindia": None,
    "northandnortheasternstates": None,
    "northwest": None,
    "northwestzone": None,
    "northeast": None,
    "northeastindia": None,
    "northeastzone": None,
    "northeasternstates": None,
    "northeasternhillzone": None,
    "neh": None,
    "nwp": None,
    "nwpzone": None,
    "south": None,
    "southzone": None,
    "southindia": None,
    "southernzone": None,
    "southernstates": None,
    "peninsular": None,
    "peninsularzone": None,
    "peninsularindia": None,
    "east": None,
    "eastindia": None,
    "eastern": None,
    "easternzone": None,
    "easternstates": None,
    "west": None,
    "westindia": None,
    "western": None,
    "westernzone": None,
    "southwestern": None,
    "southwesternzone": None,

    # ── Districts mistakenly placed in states field → drop ────────────────────
    "khagaria": None,       # district in Bihar
    "muzaffarpur": None,    # district in Bihar
    "patna": None,          # district in Bihar
    "ludhiana": None,       # district in Punjab
    "hyderabad": None,      # district in Telangana
    "pune": None,           # district in Maharashtra
    "nashik": None,         # district in Maharashtra
    "nagpur": None,         # district in Maharashtra
}

DISTRICT_ALIASES: dict[str, str] = {
    "ahilyanagar": "Ahmadnagar",
    "beed": "Bid",
    "bengaluru": "Bangalore",
    "bengaluururban": "Bangalore",
    "bengaluruurban": "Bangalore",
    "bhadrachalam": "Khammam",
    "chomu": "Jaipur",
    "coochbehar": "Koch Bihar",
    "dangs": "The Dangs",
    "delhi": "New Delhi",
    "delhimuradabad": "Moradabad",
    "eluru": "West Godavari",
    "elluru": "West Godavari",
    "hooghly": "Hugli",
    "janjgeer": "Janjgir-Champa",
    "mysuru": "Mysore",
    "prayagraj": "Allahabad",
    "proddatur": "Y.S.R.",
    "rajahmundry": "East Godavari",
    "rajamundry": "East Godavari",
    "rajmudary": "East Godavari",
    "rajumundry": "East Godavari",
    "ranebenur": "Haveri",
    "rangareddy": "Ranga Reddy",
    "sathupally": "Khammam",
    "westchamparan": "Pashchim Champaran",
}


def normalize(value: str) -> str:
    return re.sub(r"[^a-z]", "", value.lower())


def _iter_positions(geometry: dict[str, Any]):
    gtype = geometry.get("type")
    coords = geometry.get("coordinates")

    if gtype == "Point":
        yield coords
    elif gtype in {"LineString", "MultiPoint"}:
        yield from coords
    elif gtype in {"Polygon", "MultiLineString"}:
        for ring in coords:
            yield from ring
    elif gtype == "MultiPolygon":
        for polygon in coords:
            for ring in polygon:
                yield from ring
    elif gtype == "GeometryCollection":
        for child in geometry.get("geometries", []):
            yield from _iter_positions(child)


def _geometry_stats(geometry: dict[str, Any]) -> tuple[dict[str, Any], list[float]]:
    points = [p for p in _iter_positions(geometry) if p and len(p) >= 2]
    if not points:
        raise ValueError("geometry has no coordinate positions")

    lons = [float(point[0]) for point in points]
    lats = [float(point[1]) for point in points]
    lon = round(sum(lons) / len(lons), 5)
    lat = round(sum(lats) / len(lats), 5)
    return (
        {"type": "Point", "coordinates": [lon, lat]},
        [round(min(lons), 6), round(min(lats), 6), round(max(lons), 6), round(max(lats), 6)],
    )


def _best_fuzzy(query: str, keys: list[str], threshold: float) -> tuple[Optional[str], float]:
    best_key = None
    best_score = 0.0
    for key in keys:
        score = SequenceMatcher(None, query, key).ratio()
        if score > best_score:
            best_key = key
            best_score = score
    if best_score >= threshold:
        return best_key, best_score
    return None, 0.0


def load_state_lookup() -> dict[str, dict[str, Any]]:
    data = json.loads((ROOT / "geodata" / "State_pan_india.geojson").read_text(encoding="utf-8"))
    lookup = {}
    for feat in data["features"]:
        name = feat["properties"]["Name"]
        point, bbox = _geometry_stats(feat["geometry"])
        lookup[normalize(name)] = {
            "name": name, "point": point, "bbox": bbox,
            "geometry": feat["geometry"],
        }
    return lookup


def load_district_lookup() -> dict[str, list[dict[str, Any]]]:
    data = json.loads((ROOT / "geodata" / "District_pan_india.geojson").read_text(encoding="utf-8"))
    lookup: dict[str, list[dict[str, Any]]] = {}
    for feat in data["features"]:
        district = feat["properties"]["Name"]
        point, bbox = _geometry_stats(feat["geometry"])
        lookup.setdefault(normalize(district), []).append(
            {"district": district, "point": point, "bbox": bbox, "geometry": feat["geometry"]}
        )
    return lookup


def load_gaul_district_lookup() -> dict[int, dict[str, Any]]:
    """District boundaries sourced from FAO/GAUL/2015/level2 itself (see
    tools/export_gaul_boundaries.py) rather than the separate GADM-derived
    District_pan_india.geojson. Keyed by ADM2_CODE — an exact integer match,
    no fuzzy/alias matching needed, since anything already keyed by GAUL
    identity (era5 climate data, soilgrids district profiles) shares this
    exact code. Use this instead of load_district_lookup()/match_district()
    wherever the caller already has a GAUL adm2_code — it can't suffer the
    old-vs-new-boundary-vintage drift or the same-name-different-state
    collisions (e.g. Raigarh in both Chhattisgarh and Maharashtra) that
    name-based matching against the GADM file could hit."""
    data = json.loads((ROOT / "geodata" / "GAUL_district_india.geojson").read_text(encoding="utf-8"))
    lookup: dict[int, dict[str, Any]] = {}
    for feat in data["features"]:
        props = feat["properties"]
        lookup[int(props["ADM2_CODE"])] = {
            "district": props["ADM2_NAME"],
            "state": props["ADM1_NAME"],
            "geometry": feat["geometry"],
        }
    return lookup


def load_soi_district_lookup() -> dict[int, dict[str, Any]]:
    """Survey of India district boundaries (tools/export_soi_boundaries.py),
    keyed by ADM2_CODE = LGD district code — the identity of the SOI climate
    stage features and soil clusters. Same shape as load_gaul_district_lookup()."""
    data = json.loads((ROOT / "geodata" / "SOI_district_india.geojson").read_text(encoding="utf-8"))
    return {int(feat["properties"]["ADM2_CODE"]): {"district": feat["properties"]["ADM2_NAME"],
                                                   "state": feat["properties"]["ADM1_NAME"],
                                                   "geometry": feat["geometry"]}
            for feat in data["features"]}


def load_tehsil_lookup() -> dict[tuple[str, str], list[dict[str, Any]]]:
    data = json.loads((ROOT / "geodata" / "SOI_tehsil.geojson").read_text(encoding="utf-8"))
    lookup: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for feat in data["features"]:
        props = feat["properties"]
        state = str(props.get("STATE") or "").title()
        district = str(props.get("District") or "").title()
        tehsil = str(props.get("TEHSIL") or "").title()
        point, bbox = _geometry_stats(feat["geometry"])
        lookup.setdefault((normalize(district), normalize(tehsil)), []).append(
            {"state": state, "district": district, "tehsil": tehsil,
             "point": point, "bbox": bbox, "geometry": feat["geometry"]}
        )
    return lookup


def match_state(raw: str, state_lookup: dict[str, dict[str, Any]], threshold: float = 0.78) -> Optional[dict[str, Any]]:
    if not raw or not raw.strip():
        return None

    norm = normalize(raw)
    if norm in STATE_ALIASES:
        canonical = STATE_ALIASES[norm]
        if canonical is None:
            return None
        norm = normalize(canonical)

    if norm in state_lookup:
        return {**state_lookup[norm], "match_type": "exact"}

    best_key, score = _best_fuzzy(norm, list(state_lookup), threshold)
    if best_key:
        return {**state_lookup[best_key], "match_type": f"fuzzy:{score:.2f}"}
    return None


def match_district(
    raw_district: str,
    state_entry: Optional[dict[str, Any]],
    district_lookup: dict[str, list[dict[str, Any]]],
    threshold: float = 0.78,
) -> Optional[dict[str, Any]]:
    if not raw_district or not raw_district.strip():
        return None

    norm = normalize(raw_district)
    if norm in DISTRICT_ALIASES:
        norm = normalize(DISTRICT_ALIASES[norm])

    # A same-day-vs-boundary-file naming bridge for districts whose name is
    # ambiguous across states (era5 disambiguates as "Bilaspur (Chhattisgarh)";
    # this file happens to call that polygon "BilaspurC"). Checked before the
    # general DISTRICT_ALIASES/fuzzy path since it needs an exact "(State)"
    # match, not a fuzzy one. See district_aliases.BOUNDARY_FILE_ALIASES.
    if raw_district in BOUNDARY_FILE_ALIASES:
        norm = normalize(BOUNDARY_FILE_ALIASES[raw_district])

    candidates = district_lookup.get(norm)
    if candidates:
        entry = candidates[0]
        return {**entry, "state": state_entry.get("name") if state_entry else None, "match_type": "exact"}

    # Known official rename (Shivamogga/Shimoga, Kalaburagi/Gulbarga, ...) —
    # tried before fuzzy matching since several of these differ too much in
    # spelling for fuzzy matching to bridge reliably. See district_aliases.py.
    alias_norm = _resolve_district_rename(norm, district_lookup)
    if alias_norm:
        entry = district_lookup[normalize(alias_norm)][0]
        return {**entry, "state": state_entry.get("name") if state_entry else None, "match_type": "alias"}

    best_key, score = _best_fuzzy(norm, list(district_lookup), threshold)
    if best_key:
        entry = district_lookup[best_key][0]
        return {**entry, "state": state_entry.get("name") if state_entry else None, "match_type": f"fuzzy:{score:.2f}"}
    return None



def match_tehsil(
    raw_tehsil: str,
    raw_district: Optional[str],
    tehsil_lookup: dict[tuple[str, str], list[dict[str, Any]]],
    threshold: float = 0.78,
) -> Optional[dict[str, Any]]:
    if not raw_tehsil or not raw_tehsil.strip():
        return None

    norm_tehsil = normalize(raw_tehsil)
    norm_district = normalize(raw_district or "")

    if norm_district and (norm_district, norm_tehsil) in tehsil_lookup:
        return {**tehsil_lookup[(norm_district, norm_tehsil)][0], "match_type": "exact"}

    if norm_district:
        district_keys = [tehsil for district, tehsil in tehsil_lookup if district == norm_district]
        best_key, score = _best_fuzzy(norm_tehsil, district_keys, threshold)
        if best_key:
            return {**tehsil_lookup[(norm_district, best_key)][0], "match_type": f"fuzzy:{score:.2f}"}

    all_keys = list({tehsil for _, tehsil in tehsil_lookup})
    best_key, score = _best_fuzzy(norm_tehsil, all_keys, threshold)
    if best_key:
        for (district, tehsil), entries in tehsil_lookup.items():
            if tehsil == best_key:
                return {**entries[0], "match_type": f"fuzzy_global:{score:.2f}"}
    return None
