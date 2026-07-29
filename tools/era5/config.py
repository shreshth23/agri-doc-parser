"""
Shared constants for the ERA5 GEE asset pipeline.
"""

# GEE project and asset root
GEE_PROJECT = "agri-503112"
ASSET_ROOT  = f"projects/{GEE_PROJECT}/assets"

# Input collections
ERA5_COLLECTION = "ECMWF/ERA5_LAND/DAILY_AGGR"
DISTRICTS_FC    = "FAO/GAUL/2015/level2"   # ADM1_NAME = state, ADM2_NAME = district
INDIA_FILTER    = ("ADM0_NAME", "India")

# ERA5-Land native resolution (metres)
SCALE = 9000


# ── Output asset IDs ───────────────────────────────────────────────────────────

def daily_asset_id(year: int) -> str:
    return f"{ASSET_ROOT}/era5_daily_{year}"

def weekly_asset_id(year: int) -> str:
    return f"{ASSET_ROOT}/era5_weekly_{year}"

def quarterly_weekly_asset_id(year: int, quarter: int) -> str:
    return f"{ASSET_ROOT}/era5_weekly_{year}_q{quarter}"


# ── Quarter → ISO week ranges (week 1 = Jan 1–7) ──────────────────────────────

QUARTER_WEEKS = {
    1: list(range(1,  14)),   # weeks  1–13  (Jan–Mar)
    2: list(range(14, 27)),   # weeks 14–26  (Apr–Jun)
    3: list(range(27, 40)),   # weeks 27–39  (Jul–Sep)
    4: list(range(40, 54)),   # weeks 40–53  (Oct–Dec)
}
