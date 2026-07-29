"""
GADM-based geo lookup for Indian states and districts.
Loads gadm41_IND_1.json (states) and gadm41_IND_2.json (districts),
computes centroids, and exposes fuzzy-match functions.

No external dependencies — uses stdlib difflib only.
"""

import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

GEODATA = Path(__file__).parent.parent.parent / "geodata"

# GeoJSON Point for India's geographic centre — used for "All India" entries
INDIA_POINT = {"type": "Point", "coordinates": [78.9629, 20.5937]}

# ── GADM name fixes ────────────────────────────────────────────────────────────
# GADM names have no spaces; fix ones where simple camelCase split fails
_GADM_NAME_FIX: dict[str, str] = {
    "NCTofDelhi":           "Delhi",
    "JammuandKashmir":      "Jammu and Kashmir",
    "DadraandNagarHaveli":  "Dadra and Nagar Haveli",
    "DamanandDiu":          "Daman and Diu",
    "AndamanandNicobar":    "Andaman and Nicobar Islands",
    "NorthandMiddleAndaman":"North and Middle Andaman",
}

# ── State aliases: normalize(alias) → canonical state name ────────────────────
# Covers abbreviations, old names, typos, and regional zone labels found in data.
# This is the single shared source for both geotagging (geotag_mongo.py) and
# state-name normalization (tools/normalize_states*.py) — do not duplicate
# this dict elsewhere.
STATE_ALIASES: dict[str, Optional[str]] = {
    # 2-letter / short abbreviations
    "ap":  "Andhra Pradesh",
    "arp": "Arunachal Pradesh",
    "bh":  "Bihar",
    "cg":  "Chhattisgarh",
    "hp":  "Himachal Pradesh",
    "hr":  "Haryana",
    "jh":  "Jharkhand",
    "jk":  "Jammu and Kashmir",
    "ka":  "Karnataka",
    "kl":  "Kerala",
    "mh":  "Maharashtra",
    "mp":  "Madhya Pradesh",
    "mz":  "Mizoram",
    "od":  "Odisha",
    "pb":  "Punjab",
    "rj":  "Rajasthan",
    "sk":  "Sikkim",
    "tg":  "Telangana",
    "tn":  "Tamil Nadu",
    "ts":  "Telangana",
    "ua":  "Uttarakhand",
    "uk":  "Uttarakhand",
    "up":  "Uttar Pradesh",
    "wb":  "West Bengal",
    # Old / alternate / misspelled names
    "orissa":               "Odisha",
    "utterpradesh":         "Uttar Pradesh",
    "easternuttarpradesh":  "Uttar Pradesh",
    "westernuttarpradesh":  "Uttar Pradesh",
    "centralandwesternpartsofuttarpradesh": "Uttar Pradesh",
    "chattisgarh":          "Chhattisgarh",
    "gujrat":               "Gujarat",
    "uttrakhand":           "Uttarakhand",
    "uttaranchal":          "Uttarakhand",
    "nctofdelhi":           "Delhi",
    "jammuandkashmir":      "Jammu and Kashmir",
    "jammukashmir":         "Jammu and Kashmir",
    # Sub-region descriptors that still identify exactly one state
    "northernkarnataka":    "Karnataka",
    "southernkarnataka":    "Karnataka",
    "westernmaharashtra":   "Maharashtra",
    # A district name that occasionally leaks into the states field
    "khagaria":             "Bihar",
    # Non-geographic zones / multi-state descriptors — no single state,
    # map to None so normalize_state_name() drops them rather than keeping
    # the raw junk string.
    "allindia":           None,
    "northzone":          None,
    "northwest":          None,
    "northeast":          None,
    "southwestern":       None,
    "northeasternstates": None,
    "centralzone":        None,
    "southzone":          None,
    "southcentralzone":   None,
    "southindianstates":  None,
    "westzone":           None,
    "westandsouth":       None,
    "centralandeastindia": None,
    "ladakh":       None,  # UT, not in GADM L1 — preserved by SPECIAL_STATE_NAMES below
    # Union Territories outside the ~31-value canonical domain used by the
    # extraction prompt (PASS2 in scripts/llm.py) — drop rather than expand.
    "chandigarh":   None,
    "pondicherry":  None,
}

# ── District aliases: normalize(alias) → (canonical_district, canonical_state) ─
# Handles city names used as districts, renamed districts, and GADM gaps
DISTRICT_ALIASES: dict[str, tuple[str, str]] = {
    # Karnataka
    "bengaluru":          ("Bangalore",      "Karnataka"),
    "bengaluururban":     ("Bangalore",      "Karnataka"),
    "bengaluruurban":     ("Bangalore",      "Karnataka"),
    # Delhi — GADM L2 has incomplete district data; fall back to state centroid
    "newdelhi":           ("West",           "Delhi"),
    "delhi":              ("West",           "Delhi"),
    # Telangana — Secunderabad is a city inside Hyderabad
    "secunderabad":       ("Hyderabad",      "Telangana"),
    "rangareddy":         ("Ranga Reddy",    "Telangana"),
    # Maharashtra
    "aurangabad":         ("Aurangabad",     "Maharashtra"),
    "mumbai":             ("Mumbai",         "Maharashtra"),
    # Bihar
    "patna":              ("Patna",          "Bihar"),
    # Andhra Pradesh
    "tirupati":           ("Chittoor",       "Andhra Pradesh"),
    # Odisha (old name)
    "puri":               ("Puri",           "Odisha"),
}

# ── Helpers ───────────────────────────────────────────────────────────────────
def normalize(s: str) -> str:
    """Lowercase, strip everything that isn't a letter."""
    return re.sub(r"[^a-z]", "", s.lower())


def _gadm_canonical(raw: str) -> str:
    """Convert GADM camelCase name to a human-readable canonical name."""
    if raw in _GADM_NAME_FIX:
        return _GADM_NAME_FIX[raw]
    # Insert space before each capital that follows a lowercase letter
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", raw)


def _multipolygon_centroid(geometry: dict) -> tuple[float, float]:
    """
    Return (lon, lat) centroid for a GeoJSON MultiPolygon.
    Picks the largest polygon (most exterior-ring vertices) and averages them.
    """
    polys = geometry["coordinates"]
    exterior_rings = [poly[0] for poly in polys]
    ring = max(exterior_rings, key=len)
    lon = round(sum(c[0] for c in ring) / len(ring), 5)
    lat = round(sum(c[1] for c in ring) / len(ring), 5)
    return lon, lat


def _geojson_point(lon: float, lat: float) -> dict:
    return {"type": "Point", "coordinates": [lon, lat]}


# ── Loader functions ──────────────────────────────────────────────────────────
def load_state_lookup() -> dict[str, dict]:
    """
    Returns { normalize(canonical_name): {name, lon, lat, point} }
    """
    data = json.loads((GEODATA / "gadm41_IND_1.json").read_text(encoding="utf-8"))
    lookup: dict[str, dict] = {}
    for feat in data["features"]:
        canonical = _gadm_canonical(feat["properties"]["NAME_1"])
        lon, lat  = _multipolygon_centroid(feat["geometry"])
        key = normalize(canonical)
        lookup[key] = {
            "name":  canonical,
            "lon":   lon,
            "lat":   lat,
            "point": _geojson_point(lon, lat),
        }
    return lookup


def load_district_lookup() -> dict[tuple[str, str], dict]:
    """
    Returns { (normalize(state), normalize(district)): {state, district, lon, lat, point} }
    Duplicate keys (same district name in same state) keep the last-seen entry.
    """
    data = json.loads((GEODATA / "gadm41_IND_2.json").read_text(encoding="utf-8"))
    lookup: dict[tuple[str, str], dict] = {}
    for feat in data["features"]:
        props     = feat["properties"]
        state_can = _gadm_canonical(props["NAME_1"])
        dist_can  = _gadm_canonical(props["NAME_2"])
        lon, lat  = _multipolygon_centroid(feat["geometry"])
        key = (normalize(state_can), normalize(dist_can))
        lookup[key] = {
            "state":    state_can,
            "district": dist_can,
            "lon":      lon,
            "lat":      lat,
            "point":    _geojson_point(lon, lat),
        }
    return lookup


# ── Fuzzy matchers ────────────────────────────────────────────────────────────
def match_state(
    raw: str,
    state_lookup: dict,
    threshold: float = 0.78,
) -> Optional[dict]:
    """
    Resolve a raw state string to a lookup entry.
    Returns entry dict with an added 'match_type' key, or None.
    """
    if not raw or not raw.strip():
        return None

    norm = normalize(raw)

    # 1. Direct alias lookup (abbreviations, typos, old names)
    if norm in STATE_ALIASES:
        canonical = STATE_ALIASES[norm]
        if canonical is None:
            return None  # non-geographic zone
        norm = normalize(canonical)

    # 2. Exact match against GADM keys
    if norm in state_lookup:
        return {**state_lookup[norm], "match_type": "exact"}

    # 3. Fuzzy match
    best_key, best_score = _best_fuzzy(norm, list(state_lookup.keys()), threshold)
    if best_key:
        return {**state_lookup[best_key], "match_type": f"fuzzy:{best_score:.2f}"}

    return None


def match_district(
    raw_district: str,
    state_entry: Optional[dict],
    district_lookup: dict,
    threshold: float = 0.78,
) -> Optional[dict]:
    """
    Resolve a raw district string, preferring matches within the given state.
    Returns entry dict with 'match_type', or None.
    """
    if not raw_district or not raw_district.strip():
        return None

    norm_dist = normalize(raw_district)
    norm_state = normalize(state_entry["name"]) if state_entry else None

    # 0. Explicit alias lookup (city names, renamed districts, GADM gaps)
    if norm_dist in DISTRICT_ALIASES:
        can_dist, can_state = DISTRICT_ALIASES[norm_dist]
        key = (normalize(can_state), normalize(can_dist))
        if key in district_lookup:
            return {**district_lookup[key], "match_type": "alias"}

    # 1. Exact match within state
    if norm_state and (norm_state, norm_dist) in district_lookup:
        return {**district_lookup[(norm_state, norm_dist)], "match_type": "exact"}

    # 2. Exact match globally (any state)
    global_exact = [v for (s, d), v in district_lookup.items() if d == norm_dist]
    if len(global_exact) == 1:
        return {**global_exact[0], "match_type": "exact"}

    # 3. Fuzzy within state
    if norm_state:
        state_keys  = [d for (s, d) in district_lookup if s == norm_state]
        best_key, score = _best_fuzzy(norm_dist, state_keys, threshold)
        if best_key:
            full_key = (norm_state, best_key)
            return {**district_lookup[full_key], "match_type": f"fuzzy:{score:.2f}"}

    # 4. Fuzzy globally
    all_dist_keys = list({d for (_, d) in district_lookup})
    best_key, score = _best_fuzzy(norm_dist, all_dist_keys, threshold)
    if best_key:
        # Pick first matching (state, district) pair
        for (s, d), v in district_lookup.items():
            if d == best_key:
                return {**v, "match_type": f"fuzzy_global:{score:.2f}"}

    return None


def _best_fuzzy(
    query: str,
    keys: list[str],
    threshold: float,
) -> tuple[Optional[str], float]:
    """Return (best_matching_key, score) or (None, 0) if below threshold."""
    best_key   = None
    best_score = 0.0
    for key in keys:
        score = SequenceMatcher(None, query, key).ratio()
        if score > best_score:
            best_score = score
            best_key   = key
    if best_score >= threshold:
        return best_key, best_score
    return None, 0.0
