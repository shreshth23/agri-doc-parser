"""
Canonical groups of equivalent Indian district names — official renames and
respellings, mostly from the last ~25 years, where the old and new spellings
diverge too much for fuzzy string matching to bridge reliably on its own
(e.g. "Kalaburagi" vs "Gulbarga" scores ~0.22 on difflib's ratio — nowhere
near any fuzzy-match threshold in this codebase).

Why this exists: era5/district_suitability.py's climate data is keyed by
FAO GAUL ADM2_NAME (a dataset that hasn't tracked every state rename), and
tools/pan_lookup.py's boundary polygons are GADM-derived (same problem).
Meanwhile district names arriving from PPVFRA variety records or typed by a
user are current, official spellings. "Shivamogga" (current) vs "Shimoga"
(what's actually in the climate data) is a real example that used to just
fail with a 404, even though difflib's own suggestion already knew the
answer — it just never got auto-applied.

Not exhaustive. India has renamed 40+ districts since 2000 and is still
doing it (Maharashtra alone renamed 3 in 2023). Add a group whenever a
mismatch like this is discovered — every name that's shown up in a real
dataset for that district belongs in its group, not just old+new.
"""

from __future__ import annotations

import re

# Each inner list is one district's known name variants (any casing/spacing
# is fine — resolve_alias() normalizes before comparing). Every member of a
# group is treated as interchangeable with every other member.
ALIAS_GROUPS: list[list[str]] = [
    # ── Karnataka — 2014 official Kannada-spelling renames ──────────────────
    ["Bengaluru", "Bangalore"],
    ["Bengaluru Urban", "Bangalore Urban"],
    ["Bengaluru Rural", "Bangalore Rural"],
    ["Mysuru", "Mysore"],
    ["Belagavi", "Belgaum"],
    ["Kalaburagi", "Gulbarga"],
    ["Ballari", "Bellary"],
    ["Vijayapura", "Bijapur"],
    ["Shivamogga", "Shimoga"],
    ["Tumakuru", "Tumkur"],
    ["Chikkamagaluru", "Chikmagalur"],
    ["Chamarajanagar", "Chamrajnagar"],
    ["Ramanagara", "Ramnagar", "Ramanagar"],
    ["Chikkaballapur", "Chikballapur"],

    # ── Uttar Pradesh ─────────────────────────────────────────────────────
    ["Prayagraj", "Allahabad"],
    ["Ayodhya", "Faizabad"],

    # ── Maharashtra — 2023 renames ───────────────────────────────────────
    ["Ahilyanagar", "Ahmadnagar", "Ahmednagar"],
    ["Chhatrapati Sambhajinagar", "Sambhajinagar", "Aurangabad"],
    ["Dharashiv", "Osmanabad"],
    ["Beed", "Bid"],

    # ── Odisha — 2011 English-spelling standardization ──────────────────
    ["Angul", "Anugul"],
    ["Baleshwar", "Balasore"],
    ["Boudh", "Baudh", "Bauda"],
    ["Debagarh", "Deogarh"],
    ["Kendujhar", "Keonjhar"],
    ["Sonepur", "Subarnapur", "Sonapur"],
    ["Jagatsinghpur", "Jagatsinghapur"],

    # ── West Bengal — 2011 English-spelling standardization ─────────────
    ["Hooghly", "Hugli"],
    ["Howrah", "Haora"],
    ["Bardhaman", "Burdwan"],
    ["Koch Bihar", "Cooch Behar", "Coochbehar"],
    ["Paschim Medinipur", "West Midnapore", "Medinipur West", "Paschim Medinipore", "Pashchim Medinipur"],
    ["Purba Medinipur", "East Midnapore", "Medinipur East", "Purba Medinipore"],
    ["Darjiling", "Darjeeling"],
    ["Maldah", "Malda"],
    ["Purulia", "Puruliya"],

    # ── Tamil Nadu ────────────────────────────────────────────────────────
    ["Thoothukudi", "Tuticorin"],
    ["Kanniyakumari", "Kanyakumari"],
    ["Tiruvallur", "Thiruvallur"],
    ["Nagapattinam", "Negapatam"],
    ["Viluppuram", "Villupuram"],
    ["Tiruppur", "Tirupur"],
    ["Thanjavur", "Tanjore"],
    ["Tirunelveli", "Tinnevelly", "Tirunelveli Kattabo", "Tirunelveli Kattabomman"],
    ["Kancheepuram", "Kanchipuram"],
    ["Puducherry", "Pondicherry"],

    # ── Andhra Pradesh / Telangana ────────────────────────────────────────
    ["Y.S.R.", "YSR", "Kadapa", "Cuddapah"],
    ["Rangareddy", "Ranga Reddy"],
    ["Hanumakonda", "Hanamkonda", "Warangal Urban"],   # renamed 2021
    ["Warangal", "Warangal Rural"],                    # renamed 2021
    ["West Godavari", "Eluru"],
    ["East Godavari", "Rajahmundry", "Rajamundry"],

    # ── Gujarat ───────────────────────────────────────────────────────────
    ["The Dangs", "Dangs", "Dang"],
    ["Chhota Udaipur", "Chhotaudepur"],

    # ── Bihar ─────────────────────────────────────────────────────────────
    ["Pashchim Champaran", "West Champaran"],
    ["Purba Champaran", "East Champaran"],

    # ── Chhattisgarh ──────────────────────────────────────────────────────
    ["Janjgir-Champa", "Janjgeer"],

    # ── Delhi ─────────────────────────────────────────────────────────────
    ["Delhi", "New Delhi"],

    # ── Manipur — word-order swap between GAUL/soil-vector data and the
    # pan-India boundary file ────────────────────────────────────────────
    ["Imphal East", "East Imphal"],
    ["Imphal West", "West Imphal"],

    # ── Uttar Pradesh (more renames) ─────────────────────────────────────
    ["Amroha", "Jyotiba Phule Nagar"],

    # ── Punjab ────────────────────────────────────────────────────────────
    ["Shahid Bhagat Singh Nagar", "Nawan Shehar", "Nawanshahr"],

    # ── Uttarakhand — fuzzy score (paurigarhwal vs garhwal ≈ 0.737) falls
    # just under the 0.78 threshold; explicit alias is safer than lowering
    # the global threshold for everyone else ────────────────────────────
    ["Garhwal", "Pauri Garhwal"],

    # ── Chhattisgarh (more renames) ──────────────────────────────────────
    ["Uttar Bastar Kanker", "Kanker"],
]

# Deliberately left unaliased (same judgment call as the Bilaspur-style
# ambiguous cases above — see soilViewer's blank-map-patches investigation):
#   - "East" (Sikkim, correct name "East Sikkim") — a bare, generic single
#     word; aliasing it globally risks silently mis-resolving an unrelated
#     future "East ___" lookup elsewhere in this shared file. One district,
#     real collision risk — not worth it.
#   - Kavaratti (Lakshadweep), Mumbai Suburban, Andaman Islands — genuine
#     unit-granularity mismatches against geodata/District_pan_india.geojson
#     (a combined UT/city polygon, or a district split into two polygons
#     there). No alias can fix a missing polygon.

# ── Same district name used in >1 state ──────────────────────────────────
# build_stage_vectors.py disambiguates these as "Name (State)" in the era5
# climate data (its ambiguous_names handling) since grouping by bare name
# there was silently blending two unrelated districts' climate weeks
# together (discovered via Bilaspur — Chhattisgarh's is a monsoon-heavy
# ~1130mm/season district, Himachal's a rain-shadow ~800mm/season one;
# they'd been merged into one meaningless average before that fix).
#
# Deliberately NOT part of ALIAS_GROUPS / resolve_alias(): those exist for
# confident 1:1 renames where auto-resolving is safe (Shivamogga always
# means Shimoga, full stop). "Bilaspur" alone is genuinely ambiguous between
# two different real districts — auto-resolving it to just one would silently
# guess wrong roughly half the time, which is worse than the old crash this
# whole mechanism was built to avoid. So a bare "Bilaspur" query for scoring
# still (correctly) 404s with both disambiguated names as suggestions,
# forcing an explicit choice — see districtScoring/main.py's resolve_district.
#
# This table exists only to let tools/pan_lookup.py's map/boundary matching
# resolve an already-disambiguated era5 name ("Bilaspur (Chhattisgarh)") to
# whatever the pan-India boundary file (geodata/District_pan_india.geojson)
# happens to call that specific polygon — it independently hand-patched 3 of
# these 5 collisions with its own ad-hoc suffixes before this fix existed.
# Junagadh (Gujarat/Daman & Diu) and Raigarh (Chhattisgarh/Maharashtra) only
# have ONE polygon in that file each (confirmed by centroid: Gujarat's
# Junagadh, Chhattisgarh's Raigarh) — the minority district has no boundary
# to draw at all; /api/geo reports it unmatched rather than drawing the
# wrong polygon. Climate scoring for it is unaffected either way.
BOUNDARY_FILE_ALIASES: dict[str, str] = {
    "Bilaspur (Himachal Pradesh)": "Bilaspur",
    "Bilaspur (Chhattisgarh)": "BilaspurC",
    "Aurangabad (Maharashtra)": "Aurangabad",
    "Aurangabad (Bihar)": "AurangabadB",
    "Hamirpur (Himachal Pradesh)": "Hamirpur",
    "Hamirpur (Uttar Pradesh)": "Hamirpurup",
    "Junagadh (Gujarat)": "Junagadh",
    "Raigarh (Chhattisgarh)": "Raigarh",
}


def normalize(value: str) -> str:
    return re.sub(r"[^a-z]", "", value.lower())


# {normalized_name: group} — built once at import time so resolve_alias()
# doesn't re-scan every group on every call.
_GROUP_BY_NORM: dict[str, list[str]] = {}
for _group in ALIAS_GROUPS:
    for _name in _group:
        _GROUP_BY_NORM[normalize(_name)] = _group


def resolve_alias(name: str, known):
    """If `name` isn't in `known` but a same-district alias of it is, return
    the alias exactly as it appears in `known`. `known` may be any
    iterable of strings (a set, dict keys, a list) — membership is checked
    by normalized (case/punctuation-insensitive) comparison.

    Returns None if `name` isn't in any alias group, or none of that
    group's other spellings are present in `known` either — callers should
    fall back to fuzzy matching in that case, same as before this existed.
    """
    norm = normalize(name)
    group = _GROUP_BY_NORM.get(norm)
    if not group:
        return None

    known_by_norm = {normalize(k): k for k in known}
    for candidate in group:
        cn = normalize(candidate)
        if cn == norm:
            continue
        if cn in known_by_norm:
            return known_by_norm[cn]
    return None
