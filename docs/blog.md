# From Gazette PDF to Climate-Matched Seed Recommendations

### Building an open data pipeline for India's registered crop varieties

*by Shreshth & Khushi · IIT Delhi Summer Project*

---

Every crop variety registered in India carries a hidden fingerprint of *where* it thrives — which states and districts it suits, how it handles heat, drought and salinity, when it matures, and what yield a farmer can expect. All of this is published, one PDF at a time, in a monthly government gazette. There is no API, no database, and no way to ask a simple question across it:

> **Given a district's actual climate — its rainfall pattern, its temperature swings, its soil — which registered varieties genuinely suit it, including ones that were never formally registered there but whose profile fits?**

This post walks through the full pipeline we built to answer that question: from parsing gazette PDFs into structured, queryable data, all the way to computing per-district climate vectors on Google Earth Engine and joining them back to varieties to power a recommendation engine.

> **[IMAGE: `pipeline_diagram.png` — the full end-to-end pipeline diagram. Drop it here as the hero image.]**

---

## 1. The problem

The **Plant Variety Journal (PVJ)** is published every month by the **PPVFRA** (Protection of Plant Varieties and Farmers' Rights Authority). Each issue is a dense, multi-column PDF containing a "passport record" for every variety applied for that month. A single record typically holds:

- **Denomination** — the official registered variety name
- **Crop & scientific name** — e.g. *Oryza sativa* (rice), *Pennisetum glaucum* (pearl millet)
- **Applicant** — a farmer, university, ICAR institute or seed company
- **Suitability** — the states and districts where the variety is recommended
- **Agronomy** — season, maturity, irrigation need, soil fertility, yield potential
- **Stress tolerance** — heat, drought, salinity, water-stagnation
- **DUS morphology** — the Distinctness, Uniformity & Stability trait tables

We are processing **18+ monthly gazette issues** (December 2024 onward), covering **120+ crops** and **over 3,000 variety records — and growing**. The corpus expands every month as new gazettes are published.

Answering the recommendation question needs two things working together:

1. **Structure the variety data** — pull every record out of the PDFs and make it queryable.
2. **Join it to real climate** — evaluate each variety against the actual, district-level climate through its growth stages.

The rest of this post covers both halves.

---

## 2. Architecture at a glance

The system is two pipelines that meet at a shared database:

```
Pipeline 1  (varieties)
  PDF gazette → Markdown → per-variety chunks → LLM extraction → JSON
             → MongoDB → geotagging → Atlas (cloud) → browse web app

Pipeline 2  (climate)
  ERA5-Land + SoilGrids → Google Earth Engine assets (daily → weekly → growth-stage)
             → download CSV → join to varieties → similarity vectors → kNN recommender
```

> **[IMAGE: screenshot of `presentation.html` slide 1 — the horizontal arrow pipeline. Optional, complements the diagram above.]**

**The technology stack:**

| Component | Technology |
|---|---|
| PDF → Markdown | **Docling** (layout & table-aware document parsing) |
| Structured extraction | **Qwen 2.5 14B** via local **Ollama** (offline, temperature 0) |
| Database | **MongoDB** (local) → **MongoDB Atlas** (cloud) |
| Geotagging | **GADM 4.1** state/district boundaries + fuzzy matching |
| Browse web app | **FastAPI** + vanilla JS + **Leaflet.js** |
| Deployment | **Render** (free web service) |
| Climate compute | **Google Earth Engine** (server-side) |
| Climate data | **ERA5-Land** daily aggregates (~9 km) |
| Soil data | **SoilGrids ISRIC v2** (250 m) |
| Admin geometries | **FAO GAUL 2015 Level-2** (~573 Indian districts) |

---

## 3. Pipeline 1 — from gazette PDF to a queryable database

### 3.1 PDF → Markdown with Docling

Gazette PDFs are hostile to naive parsers: multi-column layouts, embedded morphology tables, repeated headers and footers. We use **Docling**, an open-source document-intelligence library, to convert each PDF into clean structured Markdown that preserves table structure.

To survive on modest hardware (this was tuned to run on a CPU-only, 8 GB laptop), the converter processes each PDF in **5-page batches**, keeps table-structure detection on, and turns OCR off. It stops automatically when a batch returns empty — i.e. the end of the document.

*(Code: `scripts/extract.py`.)*

### 3.2 Chunking by variety

A single gazette contains dozens of variety records back to back. A rule-based parser splits the Markdown at **"Application No."** boundaries — the marker that begins each record — producing **one clean text chunk per variety**. The chunker handles the many format variations the phrase takes across different monthly issues.

*(Code: `scripts/chunk.py`.)*

### 3.3 Multi-pass LLM extraction

Each variety chunk is handed to a **locally-running Qwen 2.5 14B** model (via Ollama, at temperature 0 so output is deterministic and never invented). Instead of asking the model for everything at once, we run **five focused passes**, each with a tightly-scoped prompt. Splitting the work keeps each prompt short, isolates hard sub-tasks (individual-vs-institution detection, the multi-column DUS tables), and dramatically improves accuracy over a single mega-prompt.

| Pass | What it extracts |
|---|---|
| **1 — Identity** | denomination, registration no., crop & scientific name, variety type, classification; crop *category* computed from a lookup table, never read from the PDF |
| **2 — Scalars, geography & dates** | season, maturity, irrigation, soil fertility, suitability states & districts, filing/acceptance/commercialization dates, reference varieties |
| **3 — Applicant** | applicant name, individual-vs-organisation flag, address, state, district |
| **4 — DUS tables (A / B / C)** | grouping characteristics, candidate distinguishing traits, and per-reference-variety comparison traits |
| **5 — Agronomic attributes** | yield, phenology (days to flowering/maturity), NPK fertiliser, seed rate, spacing, quality %s, stress tolerances, pest/disease resistance, growth habit |

After the passes merge, a **deterministic Python layer** cleans the result — no LLM involved. It strips trailing UPOV codes (`"Late (7)" → "Late"`, `"Green (1)" → "Green"`) so values are consistent for downstream ML, validates enums, and rejects malformed pathogen names. A running `CLEANUP_STATS` counter tracks how often these guardrails fire, so a rising override rate signals prompt drift rather than being silently patched over.

*(Code: `scripts/llm.py`.)*

> **[IMAGE: screenshot of `presentation.html` slide 3 — "5-Pass LLM Extraction".]**

A trimmed example of one extracted record:

```json
{
  "denomination": "B 2038",
  "crop_name": "Pearl Millet",
  "scientific_name": "Pennisetum glaucum",
  "category": "Cereal",
  "variety_type": "Extant (VCK)",
  "season": ["Kharif", "Rabi"],
  "maturity": "Early",
  "irrigation": "Both",
  "states": ["Andhra Pradesh", "Karnataka"],
  "districts": ["Karimnagar"],
  "applicant": "Mahyco Private Limited",
  "applicant_is_human": false,
  "agronomic_attributes": { "yield_potential": "5-6 q/acre" },
  "source_pdf": "2025_dec.pdf"
}
```

### 3.4 The schema

Each record carries **~22 scalar fields** plus **four nested sections** (`agronomic_attributes` and the three DUS blocks). The `agronomic_attributes` object is intentionally ML-ready: phenology in days, yield as `{min, max, unit}` ranges, NPK split by irrigated/rainfed condition, stress tolerances as `tolerant | moderate | sensitive`, and pest/disease resistance bucketed by severity. The full public field dictionary lives in `FIELDS.md` and the machine schema in `variety_schema.json`.

> **[IMAGE: `schema.png` — the database/record schema diagram (in the repo parent folder).]**

### 3.5 Storage & idempotent dedup

Records land in MongoDB (`agri_db.varieties`). Every document's `_id` is a **deterministic MD5 hash of `denomination | crop_name | filing_date`** — so re-running the pipeline on the same PDF never creates duplicates; it simply re-hashes to the same key. A parallel `locations` collection holds *only* geographic data, linked back by the same `_id`, so content and geometry join cleanly. State-name and variety-type normalizers run automatically after each insert.

*(Code: `tools/push_to_mongo.py`, `tools/normalize_states_mongo.py`.)*

### 3.6 Geotagging without an external API

Gazettes list places as free text — "UP", "Gujrat", "Bengaluru", "North Zone". We resolve these to coordinates using **GADM 4.1** boundary data (36 states, 666 districts) and a **four-stage matcher** that stops at the first hit. All matching happens in *normalized space* (lowercase, letters only) so spacing, punctuation and case never cause a miss.

| Stage | Method | Example |
|---|---|---|
| **alias** | Hardcoded dictionary of abbreviations, old names & city→district | `"UP" → Uttar Pradesh`; `"Bengaluru" → Bangalore` |
| **exact** | Normalized key lookup | `"Tamil Nadu" → "tamilnadu" → found` |
| **fuzzy** | Sequence-similarity ratio ≥ 0.78 | `"Gujrat" → 0.91 → Gujarat` |
| **unresolved** | Below threshold — stored raw, never plotted | `"North Zone"`, `"South Western"` |

Districts that share a name across states (there are many "Aurangabad"s) are disambiguated by first matching *within the variety's suitability state*. Each pin uses the district centroid where resolved, else the state centroid — the most precise location available, without fabricating precision. Everything is stored as GeoJSON with 2dsphere indexes for spatial queries.

### 3.7 Cloud + the interactive browse app

Local MongoDB mirrors to **MongoDB Atlas** via an idempotent sync (`ReplaceOne` upserts — safe to re-run, never duplicates). On top sits a **FastAPI + Leaflet** web app that lets anyone explore the corpus with no code:

- A filter sidebar spanning **9 dimensions** (crop, category, variety type, season, state, maturity, irrigation, applicant type, and cycling stress-tolerance buttons)
- A filterable, sortable data table with a slide-in detail panel showing all fields and DUS tables
- An interactive India map with clustered pins — blue for the applicant's location, category-coloured for suitability regions

A single shared `build_query()` guarantees the table and the map always respond to filters identically. The app is deployed on Render and is live:

**🔗 Live browse app: https://agri-doc-webapp.onrender.com**

> **[IMAGE: live screenshot of the browse app — MAP view with clustered pins over India.]**

> **[IMAGE: live screenshot of the browse app — TABLE view with the detail panel open.]**

---

## 4. Pipeline 2 — adding the climate layer with Google Earth Engine

Structured variety data answers *"where is this variety registered?"* To make recommendations we need the inverse: *"what is the actual climate a crop experiences, through each of its growth stages, in every district?"* We compute this entirely **server-side in Google Earth Engine (GEE)**, so nothing gigabyte-scale is ever downloaded — only the final, compact table.

### 4.1 Data sources

The environmental signal comes from two datasets — **climate and soil only** (no satellite vegetation indices are used):

| Purpose | GEE dataset ID | Resolution |
|---|---|---|
| Daily climate | `ECMWF/ERA5_LAND/DAILY_AGGR` | ~9 km |
| District geometries | `FAO/GAUL/2015/level2` (India, ~573 districts) | — |
| Soil properties | `projects/soilgrids-isric/*_mean` (SoilGrids v2) | 250 m |

### 4.2 The GEE asset staging chain

Rather than one giant computation, the data is refined through a chain of exported GEE assets, each built from the last:

1. **Daily** → 12 monthly assets. Each ERA5-Land band is unit-converted (Kelvin→°C, m→mm, dewpoint→relative humidity via the Magnus formula, etc.) and spatially averaged to one value per district per day with `reduceRegions`.
2. **Weekly** → 4 quarterly assets. Daily data aggregates to district-weeks, adding **9 derived agro-climatic indices**: water balance, moisture availability index (MAI), growing degree days, heat-stress days, rainy/dry days, longest dry spell, rainfall intensity and heavy-rain days.
3. **Annual weekly** → the quarterlies merge into one year-long weekly asset.
4. **Growth-stage features** → the final climate asset (see §4.4).

> **[IMAGE: screenshot of `presentation.html` — the "ERA5 Climate Data Pipeline — GEE Assets" slide.]**

### 4.3 Monsoon onset — the sowing anchor

You cannot align a crop's growth stages to a calendar without knowing when it was sown, and in rain-fed India that is anchored to the **monsoon onset**. For each district we detect it directly from the weekly data (an IMD-inspired rule):

> Onset = the **first week in the window 18–38** (≈ May–Sep) where **weekly rainfall ≥ 20 mm AND rainy days ≥ 3**. Fallback: week 24 (≈ mid-June) if no week qualifies.

The 2025 result matches the real monsoon's geography — arriving first on the SW coast and NE, progressing last into the NW plains:

| Onset week | Approx. date | Districts | Representative states |
|---|---|---|---|
| 18 | May 1–7 | 146 | Kerala, NE states, Sikkim |
| 19 | May 8–14 | 79 | Uttarakhand, Gujarat |
| 20 | May 15–21 | 88 | Karnataka, Jharkhand, Odisha |
| 21 | May 22–28 | 115 | Maharashtra, Andhra Pradesh, Bihar |
| 22–24 | May 29 – Jun 18 | 14 | Punjab, arid Rajasthan (fallback) |
| 25 | Jun 19–25 | 125 | Haryana, Uttar Pradesh, Delhi |
| 26–29 | Jun 26+ | 6 | Chandigarh, deep NW |

*(This table makes an excellent bar chart — onset week on the x-axis, district count on the y-axis. Say the word and I'll generate it as an image.)*

### 4.4 Growth-stage feature vectors

Once each district has a sowing week, we slice its year into **7 crop growth stages**, defined as fixed fractions of total crop duration, for **3 duration classes** (short 90 days, medium 120, long 150). Each stage's absolute weeks are computed as `sowing_week + offset`. Crucially, each stage aggregates only the climate features that are agronomically decisive *for that stage* — for example, heat-stress days and humidity at **flowering**, the sterility-critical window.

| # | Stage | % of duration | Key features aggregated |
|---|---|---|---|
| s1 | Establishment | 0–12.5% | rainfall, soil moisture, mean temp, water balance |
| s2 | Tillering | 12.5–37.5% | rainfall, GDD, soil moisture, water balance |
| s3 | Panicle initiation | 37.5–58.3% | rainfall, soil moisture, solar, temp, water balance |
| s4 | Booting | 58.3–66.7% | rainfall, soil moisture, temp, water balance |
| s5 | **Flowering ★** | 66.7–79.2% | rainfall, **heat-stress days**, **relative humidity**, soil moisture, temp, water balance |
| s6 | Grain filling | 79.2–95.8% | rainfall, temp, solar, GDD, water balance |
| s7 | Maturity | 95.8–100% | rainfall, temp |

The per-stage features are computed with transparent, documented formulas:

```
Water Balance   = Σ Rainfall − Σ PET
Growing Degree  = Σ max(0, Tmean − 10°C)
Heat Stress Days= Count(Tmax > 35°C)
Root-zone soil  = (layer1 + layer2 + layer3) / 3     # clay, SOC, pH, N, CEC, ...
```

The result is the asset **`era5_stage_features_2025`**: **573 districts × 3 duration classes = 1,719 rows**, each with **30 climate features**.

> **[IMAGE: screenshot of `Crop_Growth_Stage_Features.html` — the per-stage formula table. Alternatively use the "Stage Feature Asset" slide from `presentation.html`.]**

### 4.5 Downloading the final CSV

A paginating downloader pulls the finished asset out of GEE into a local file:

```
era5/downloads/era5_stage_features_2025.csv   →  1,719 rows × 37 columns
```

This compact table is the bridge back to the variety data.

---

## 5. Tying it together — crop similarity vectors

Conceptually, we designed a **"suitability vector"** as three crop lifecycle events — *sowing & area sown*, *gap-filling & field health*, and *emergence success & yield* — each mapped to specific parsed-JSON fields (documented in `suitability_vector.html`). In the current numeric implementation, each variety's vector is built as:

> **the variety's crop-duration class (from the parsed JSON) × the growth-stage climate of the districts where it is registered.**

We built this end-to-end for **rice** as the pilot crop.

> **[IMAGE: screenshot of `suitability_vector.html` — the 3-event → field-mapping table.]**

### 5.1 Classifying variety duration

Each rice variety is sorted into short / medium / long using a **3-tier priority** — the first signal that lands in a valid range wins, with sanity gates that reject OCR extraction errors:

| Priority | Source field | Thresholds | Sanity range |
|---|---|---|---|
| 1 | `days_to_flowering` | < 82 short · 82–98 medium · ≥ 99 long | 45–130 days |
| 2 | `days_to_maturity` | ≤ 115 short · 116–143 medium · > 143 long | 80–200 days |
| 3 | `maturity` text | Early → short · Medium → medium · Late → long | — |

Across **463 rice varieties** in the database:

| Class | Count | Share |
|---|---|---|
| short (90d) | 81 | 17% |
| medium (120d) | 191 | 41% |
| long (150d) | 118 | 26% |
| unclassifiable | 73 | 16% |

### 5.2 Building the vectors

Each classified variety is matched **only to its own suitability districts** (never cross-joined against all 573) against the stage-features table, keyed on `(district, duration_class)`. A variety registered for three districts produces three rows. The corpus funnels down cleanly:

| Stage | Count | Reason |
|---|---|---|
| Start — all rice varieties | 463 | in MongoDB |
| − unclassifiable | −73 | no duration signal |
| − no suitability districts | −281 | PDF listed only states |
| − district name mismatch | −28 | name not in the GAUL district set |
| **Built** | **186** | one row per (variety × district) |

### 5.3 The output & how recommendation will work

The build writes two files (**186 rows × 41 columns** = 11 identity + 30 climate):

```
era5/suitability_vectors/rice_similarity_vectors_2025.csv
era5/suitability_vectors/rice_similarity_vectors_2025_normalized.csv
```

| Column group | Type | Source |
|---|---|---|
| `variety_id`, `denomination` | string | MongoDB `_id`, variety name |
| `duration_class`, `duration_days` | short/med/long · 90/120/150 | classified above |
| `dtf`, `dtm` | int / null | parsed agronomic attributes |
| `ADM1_NAME`, `ADM2_NAME`, `ADM2_CODE` | string / int | district identity |
| `monsoon_onset_week` | int (18–29) | per-district GEE detection |
| `s1_*` … `s7_*` (30 cols) | float | stage-features table by duration class |

The **normalized** twin scales every feature to `[0, 1]` with in-corpus min-max, so no single variable (say, GDD in the hundreds) drowns out a small-range one (heat-stress days, 0–5).

That normalization sets up the recommendation step. The intended matcher is a **k-nearest-neighbours search by Euclidean distance** — *not* cosine similarity:

```python
query_vec = climate_vector(new_district, duration_class)
distances = euclidean(query_vec, normalized_vectors[feature_cols])
recommend = distances.nsmallest(10)["denomination"].unique()
```

For any district and duration class, you compute its climate vector, find the nearest stored variety vectors, and surface those varieties — including ones never formally registered there but whose climate profile fits. *(This kNN scoring step is designed and documented; wiring it into the live app is the next milestone.)*

---

## 6. Where this is going

The variety data is fully structured, geotagged, cloud-hosted and publicly browsable. The climate layer is built as reproducible GEE assets, and the first crop-specific similarity vectors exist for rice. What remains is joining the two into a live recommendation UI and extending the vector build beyond rice.

We would love collaborators:

- **Agronomists** to validate the extraction schema and the growth-stage windows against real practice
- **Climate scientists** interested in the district-climate ↔ variety-suitability matching
- **Developers** who want to contribute to the extraction pipeline, the GEE code, or the dashboard

**Explore the data yourself:** https://agri-doc-webapp.onrender.com

*This project processes publicly-available PPVFRA gazette data and does not reproduce any copyrighted content. Figures reflect an actively-growing corpus and change as new gazettes are added.*
