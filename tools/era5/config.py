"""
Shared constants for the ERA5 GEE asset pipeline.
"""

import re
from pathlib import Path

# GEE project and asset root
GEE_PROJECT = "agri-503112"
ASSET_ROOT  = f"projects/{GEE_PROJECT}/assets"

# Input collections
ERA5_COLLECTION = "ECMWF/ERA5_LAND/DAILY_AGGR"
DISTRICTS_FC    = "projects/ext-datasets/assets/datasets/SOI_districts"   # STATE, District, DISTRICT_L (LGD code)

# Previous district source. The soil pipeline (tools/soilgrids, tools/export_gaul_boundaries.py)
# still runs on it; the climate pipeline moved to DISTRICTS_FC via districts_fc() below.
GAUL_DISTRICTS_FC = "FAO/GAUL/2015/level2"   # ADM1_NAME = state, ADM2_NAME = district
GAUL_INDIA_FILTER = ("ADM0_NAME", "India")

# ERA5-Land native resolution (metres)
SCALE = 9000

# Every asset and task built on the SOI boundaries carries this prefix, so
# nothing collides with the GAUL-era era5_daily_* / era5_weekly_* assets.
TASK_PREFIX = "era5_soi"

# Local outputs, kept apart from the GAUL-era era5/weekly and era5/stage_features.
_ERA5_DATA_DIR     = Path(__file__).resolve().parents[2] / "era5"
WEEKLY_DIR         = _ERA5_DATA_DIR / "weekly_soi"
STAGE_FEATURES_DIR = _ERA5_DATA_DIR / "stage_features_soi"


# ── Output asset IDs ───────────────────────────────────────────────────────────

def daily_asset_id(year: int) -> str:
    return f"{ASSET_ROOT}/{TASK_PREFIX}_daily_{year}"

def weekly_asset_id(year: int) -> str:
    return f"{ASSET_ROOT}/{TASK_PREFIX}_weekly_{year}"

def quarterly_weekly_asset_id(year: int, quarter: int) -> str:
    return f"{ASSET_ROOT}/{TASK_PREFIX}_weekly_{year}_q{quarter}"


# ── Districts ──────────────────────────────────────────────────────────────────

# LGD code → current official name, for districts renamed after the SOI
# snapshot (~2020). Renames only — the polygon is whatever the asset has.
DISTRICT_NAME_OVERRIDES: dict[int, str] = {
    686: "Hanumakonda",   # asset: WARANGAL (URBAN), renamed 2021
    522: "Warangal",      # asset: WARANGAL (RURAL), renamed 2021
}


def _title(name: str) -> str:
    """SOI names are UPPERCASE; 'JAMMU AND KASHMIR' → 'Jammu and Kashmir'."""
    return re.sub(r"\bAnd\b", "and", " ".join(name.split()).title())


def districts_fc(ee):
    """SOI districts as ADM1_NAME / ADM2_NAME / ADM2_CODE features — the field
    names every later step (weekly join, CSV columns, stage vectors) keys on.

    Features without an LGD code are dropped: the "DISPUTED (...)" boundary
    slivers, Mirpur and Muzaffarabad. ADM2_CODE is the LGD code as a number.
    """
    fc = ee.FeatureCollection(DISTRICTS_FC).filter(ee.Filter.neq("DISTRICT_L", ""))

    roster = fc.select(["DISTRICT_L", "District", "STATE"], None, False).getInfo()["features"]
    names, states = {}, {}
    for feat in roster:
        props = feat["properties"]
        code  = props["DISTRICT_L"]
        names[code]  = DISTRICT_NAME_OVERRIDES.get(int(code), _title(props["District"]))
        states[code] = _title(props["STATE"])
    names, states = ee.Dictionary(names), ee.Dictionary(states)

    def normalise(f):
        code = ee.String(f.get("DISTRICT_L"))
        return ee.Feature(f.geometry(), {
            "ADM1_NAME": states.get(code),
            "ADM2_NAME": names.get(code),
            "ADM2_CODE": ee.Number.parse(code),
        })

    return fc.map(normalise)


# ── Quarter → ISO week ranges (week 1 = Jan 1–7) ──────────────────────────────

QUARTER_WEEKS = {
    1: list(range(1,  14)),   # weeks  1–13  (Jan–Mar)
    2: list(range(14, 27)),   # weeks 14–26  (Apr–Jun)
    3: list(range(27, 40)),   # weeks 27–39  (Jul–Sep)
    4: list(range(40, 54)),   # weeks 40–53  (Oct–Dec)
}
