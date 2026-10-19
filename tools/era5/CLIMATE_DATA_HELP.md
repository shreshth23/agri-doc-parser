# ERA5 Climate Data Pipeline — Reference Guide

Full sequence from GEE authentication to suitability vectors.

GEE Project: `agri-503112`  
Asset root:  `projects/agri-503112/assets/`

---

## One-time setup

```powershell
pip install earthengine-api
earthengine authenticate        # opens browser → sign in with new account → paste code
```

Verify:
```powershell
python -c "import ee; ee.Initialize(project='agri-503112'); print('auth ok')"
```

---

## Step 1 — Export daily ERA5 assets to GEE

Submits one GEE task per month. Each task reads ERA5-Land daily bands for all Indian
districts and writes a FeatureCollection asset — no local download.

**Output assets:** `projects/agri-503112/assets/era5_soi_daily_{year}_{MM}`  
**Schema:** one feature per (district × day)  
**Properties:** date, year, month, week, state, district, district_code + 11 climate bands

```powershell
# Kharif season only (May–Nov covers even 150-day Long varieties)
python -m tools.era5.export_daily --year 2025 --months 5 6 7 8 9 10 11

# Full year (needed if you also want Rabi or off-season crops)
python -m tools.era5.export_daily --year 2025

# Check task status
python -m tools.era5.export_daily --year 2025 --check
```

Monitor at: https://code.earthengine.google.com/tasks  
**Runtime:** ~10–30 min per month (GEE runs all months in parallel).  
Wait for all tasks to show **COMPLETED** before running Step 2.

---

## Step 2 — Aggregate daily → weekly (quarterly assets)

Reads the monthly daily assets and aggregates to ISO-week summaries, split into
4 quarterly assets to keep each GEE task within memory limits.

**Output assets:** `projects/agri-503112/assets/era5_soi_weekly_{year}_q{1-4}`  
**Schema:** one feature per (district × week)  
**Raw (10):** weekly_precip_mm, weekly_pet_mm, weekly_temp_mean/max/min_C,
weekly_rh_pct, weekly_soil_moisture_m3m3, weekly_solar_MJ_m2, weekly_wind_speed_mps, weekly_pressure_hPa  
**Derived (9):** water_balance_mm, mai, weekly_gdd, heat_stress_days, rainy_days,
dry_days, longest_dry_spell, rainfall_intensity, heavy_rain_days

```powershell
# All 4 quarters
python -m tools.era5.export_weekly --year 2025

# Single quarter (faster for testing — Kharif = Q3 + Q4)
python -m tools.era5.export_weekly --year 2025 --quarter 3
python -m tools.era5.export_weekly --year 2025 --quarter 4

# Single district test (much faster — use to verify before full run)
python -m tools.era5.export_weekly --year 2025 --quarter 3 --district Karimnagar

# Check status
python -m tools.era5.export_weekly --year 2025 --check
```

**Runtime:** ~20–60 min per quarter.  
Wait for all 4 quarterly tasks to show **COMPLETED** before Step 3.

**Note:** If you only exported Kharif months (5–11) in Step 1, Q1 and Q2 (Jan–Jun)
will have partial or empty data — that is fine if you only need Kharif vectors.

---

## Step 3 — Merge quarterly assets into one annual asset

Flattens the 4 quarterly assets into a single `era5_soi_weekly_{year}` asset.

**Output asset:** `projects/agri-503112/assets/era5_soi_weekly_{year}`

```powershell
# Merge (checks all 4 quarters exist first)
python -m tools.era5.merge_weekly --year 2025

# Check status
python -m tools.era5.merge_weekly --year 2025 --check
```

**Runtime:** ~5–15 min (just a flatten operation).

---

## Step 4a — Download the merged weekly asset to a local CSV

Downloads the single merged annual asset (`era5_soi_weekly_{year}`) in batches.
No MongoDB needed — this is pure GEE → local climate data.

**Prerequisite:** Step 3 (`merge_weekly`) must be COMPLETED.  
**Output:** `era5/downloads/ERA5_weekly_{year}.csv` — one row per (district × ISO week)

```powershell
python -m tools.era5.download_weekly --year 2025
```

**Runtime:** 5–15 min (~33K rows, batched GEE API calls).

---

## Step 4b — Build stage feature vectors (one config → one CSV)

One crop config JSON intersects with the full-year weekly CSV to produce one output file.
Run once per duration class (or crop). Adding a new crop = write a new JSON + one run.

For each district:
1. Detects monsoon onset week from weekly precipitation (≥20mm AND ≥3 rainy days)
2. Maps stage day windows to week offsets: `week_offset = day // 7`
3. Aggregates weekly ERA5 values for each stage window

No MongoDB needed — output is per district. Variety matching happens downstream.

**Output:** `era5/downloads/era5_stage_features_{year}_{duration}_{crop}.csv`  
**Schema:** `ADM1_NAME, ADM2_CODE, ADM2_NAME, duration_class, duration_days, monsoon_onset_week, s1_*, ..., s7_*, year`

```powershell
# One run per config
python -m tools.era5.build_stage_vectors --year 2025 --config tools/era5/crops/rice_short_kharif.json
python -m tools.era5.build_stage_vectors --year 2025 --config tools/era5/crops/rice_medium_kharif.json
python -m tools.era5.build_stage_vectors --year 2025 --config tools/era5/crops/rice_long_kharif.json

# Single district test
python -m tools.era5.build_stage_vectors --year 2025 --config tools/era5/crops/rice_short_kharif.json --district Karimnagar
```

> **Note on warm_night_index:** Will be `None` until `export_weekly.py` is extended
> to emit a `warm_nights` count per week (days where Tmin > threshold). All other
> stage features are fully populated from the weekly asset.

---

## Step 5 — Build suitability vectors (join stage features + MongoDB)

Reads the stage features CSV and MongoDB varieties collection.
For each variety matching the crop and duration class, looks up each suitability
district in the CSV and emits one row per (variety × district).

**Duration matching** uses DTF / DTM / maturity text (same logic as `classify_duration`).  
**District matching** joins on district name from MongoDB `districts` array ↔ `ADM2_NAME`.

**Output:**
- `era5/downloads/suitability_vectors_{year}_{duration}_{crop}.csv`
- `era5/downloads/suitability_vectors_{year}_{duration}_{crop}_normalized.csv`

```powershell
python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/rice_short_kharif.json
python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/rice_medium_kharif.json
python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/rice_long_kharif.json

# Test on single district
python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/rice_short_kharif.json --district Karimnagar
```

---

## Full run sequence (copy-paste)

```powershell
# Step 1 — Export daily assets to GEE (submit, then wait for COMPLETED)
python -m tools.era5.export_daily --year 2025 --months 5 6 7 8 9 10 11
python -m tools.era5.export_daily --year 2025 --check

# Step 2 — Aggregate daily → weekly quarterly assets (submit, then wait)
python -m tools.era5.export_weekly --year 2025
python -m tools.era5.export_weekly --year 2025 --check

# Step 3 — Merge quarterly assets into annual (optional — Step 4a uses quarterly)
python -m tools.era5.merge_weekly --year 2025
python -m tools.era5.merge_weekly --year 2025 --check

# Step 4a — Download merged weekly asset to local CSV
python -m tools.era5.download_weekly --year 2025

# Step 4b — One config → one stage features CSV
python -m tools.era5.build_stage_vectors --year 2025 --config tools/era5/crops/rice_short_kharif.json
python -m tools.era5.build_stage_vectors --year 2025 --config tools/era5/crops/rice_medium_kharif.json
python -m tools.era5.build_stage_vectors --year 2025 --config tools/era5/crops/rice_long_kharif.json

# Step 5 — Join with MongoDB → suitability vectors
python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/rice_short_kharif.json
python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/rice_medium_kharif.json
python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/rice_long_kharif.json
```

---

## Stage windows per duration class

Day 0 = sowing date (monsoon onset + 5d nursery lag for Kharif).

| Stage | Name | Short (90d) | Medium (120d) | Long (150d) | Features |
|---|---|---|---|---|---|
| s1 | Establishment | days 0–11   | days 0–15    | days 0–19    | rainfall, soil_moisture, temp_mean, water_balance |
| s2 | Tillering      | days 11–33  | days 15–45   | days 19–56   | GDD, rainfall, soil_moisture, water_balance |
| s3 | Panicle Init.  | days 33–52  | days 45–70   | days 56–87   | rainfall, soil_moisture, solar_MJ, temp_mean, water_balance |
| s4 | Booting        | days 52–60  | days 70–80   | days 87–100  | rainfall, soil_moisture, temp_mean, water_balance |
| s5 | Flowering ★   | days 60–71  | days 80–95   | days 100–119 | heat_stress_days, rainfall, relative_humidity, soil_moisture, temp_mean, water_balance |
| s6 | Grain Filling  | days 71–86  | days 95–115  | days 119–144 | GDD, rainfall, solar_MJ, temp_mean, water_balance |
| s7 | Maturity       | days 86–90  | days 115–120 | days 144–150 | rainfall, temp_mean |

★ Critical — heat stress here causes spikelet sterility.

**Season features (6):** season_rainfall_mm · season_solar_MJ · season_heat_stress_days ·
season_warm_night_index · season_water_balance_mm · season_GDD_total

**Total output columns:** 11 identity + 30 stage + 6 season = **47 columns**

---

## Thresholds (from crop config JSON)

| Threshold | Value | Used for |
|---|---|---|
| gdd_base_C | 10°C | GDD accumulation (s2, s6, season) |
| heat_stress_tmax_C | 35°C | heat_stress_days (s5, season) |
| warm_night_tmin_C | 25°C | warm_night_index (season) |

---

## ERA5 bands used

| Output column | ERA5 band | Conversion |
|---|---|---|
| temp_mean_C | temperature_2m | K − 273.15 |
| temp_max_C | temperature_2m_max | K − 273.15 |
| temp_min_C | temperature_2m_min | K − 273.15 |
| dewpoint_C | dewpoint_temperature_2m | K − 273.15 |
| precipitation_mm | total_precipitation_sum | m × 1000 |
| solar_radiation_MJ_m2 | surface_solar_radiation_downwards_sum | J m⁻² ÷ 1e6 |
| soil_moisture_m3m3 | volumetric_soil_water_layer_1 | m³/m³ (no change) |
| pet_mm | potential_evaporation_sum | m × −1000 (sign flip) |
| relative_humidity_pct | derived from dewpoint + temp | Magnus formula |
| wind_speed_mps | u/v wind 10m | √(u² + v²) |
| pressure_hPa | surface_pressure | Pa ÷ 100 |

Collection: `ECMWF/ERA5_LAND/DAILY_AGGR`  
Districts: `projects/ext-datasets/assets/datasets/SOI_districts` (731 with an LGD code; see `districts_fc()` in `config.py`)  
Scale: 9 km (mean reducer over district polygon)

---

## Adding a new crop

1. Write `tools/era5/crops/{crop}_{duration}.json` using `rice_short_kharif.json` as template
2. Set `"season": "kharif"` or `"rabi"`
3. Adjust `"thresholds"` for crop-specific GDD base or stress temperatures
4. Define stage windows and features
5. Run `python -m tools.era5.suitability_vector --year 2025 --config tools/era5/crops/{crop}_{duration}.json`

No Python changes needed.
