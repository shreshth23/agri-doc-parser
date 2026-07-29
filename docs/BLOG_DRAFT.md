# VARTA-Seeds: Building an Open Intelligence Layer for India's Registered Seed Varieties

*A blog by Shreshth and Khushi | IIT Delhi Summer Project GDT*

---

## The Problem We Set Out to Solve

Every crop variety registered in India carries a fingerprint of where it thrives. The PPVFRA Plant Variety Journal — a monthly gazette published by the Protection of Plant Varieties and Farmers' Rights Authority — records for each new variety exactly which states and districts it is suited for, what rainfall and soil conditions it tolerates, how it responds to heat, drought, and salinity, and what yield a farmer can expect. Tens of thousands of such fingerprints have been published, one PDF at a time, with no API, no database, and no way to query across them.

The question we wanted to answer was practical: **given a district's climate — its rainfall pattern, its temperature range, its soil — which crop varieties are actually suited to grow there, and which ones have never been tried but should be?**

Answering that question requires two things working together. First, the variety data has to be extracted and structured — denomination, suitability districts, tolerance ratings, yield potential, maturity window, all of it pulled out of gazette PDFs and made queryable. Second, that data has to be joined with real climate signals at the district level, so a variety registered for Nashik can be evaluated against Nashik's actual rainfall and temperature, and then asked: would this variety also work in Aurangabad, or Latur, where the climate is similar but the variety has never been formally registered?

**VARTA-Seeds builds the first half of that pipeline.** We parse the PPVFRA gazettes, extract structured variety records, geotag them to districts using SOI boundary data, and store them in a queryable database. The goal downstream is a recommendation engine: given climate inputs for any district in India, surface the varieties that match — including varieties registered elsewhere whose tolerance profile fits the local conditions. The data is now structured. The climate layer is next.

---

## What Is in the Plant Variety Journal?

Each PVJ issue contains registration records for dozens of crop varieties. A single record typically includes:

- **Denomination** — the official registered name of the variety
- **Crop name and scientific name** — e.g. *Oryza sativa* (paddy), *Triticum aestivum* (wheat)
- **Applicant** — the breeder or institution (individual farmer, university, seed company, ICAR institute)
- **Filing and registration dates**
- **Category and variety type** — e.g. Essentially Derived Variety, New Variety, Farmers' Variety
- **States and districts of suitability** — where the variety performs
- **Agronomic attributes** — maturity duration, irrigation requirement, season, grain yield
- **Stress tolerance** — heat, frost, drought, salinity, waterlogging
- **Classification** — Kharif / Rabi / Zaid

We have processed journals spanning **December 2024 through May 2026** — over **12 gazette issues** covering more than **1,300 variety records** across India.

---

## Our Approach: From PDF to Database

### Step 1 — PDF to Markdown

We use **Docling**, an open-source document intelligence library, to convert each PVJ PDF into structured Markdown. Docling handles multi-column layouts, embedded tables, and header/footer noise that trip up simpler PDF parsers. Each PDF is processed in batches of 5 pages to manage memory.

### Step 2 — Chunking by Variety

The Markdown is split into per-variety chunks using a rule-based parser that detects variety record boundaries (typically delimited by variety denomination headings and structured attribute blocks). This produces one text chunk per registered variety.

### Step 3 — LLM Extraction

Each chunk is fed to a locally-running **Qwen 2.5 14B** language model (via Ollama) with a carefully designed prompt that extracts a structured JSON record. The model is instructed to:
- Identify fields from a strict schema (denomination, crop_name, states, districts, maturity, etc.)
- Normalize inconsistent spellings and abbreviations
- Return null for fields that are genuinely absent — not hallucinate values

A post-processing layer applies heuristic cleanup rules for the small fraction of records where the LLM output drifts from the schema.

### Step 4 — MongoDB Storage

Extracted records are stored in a local **MongoDB** database (`agri_db.varieties`). Each document has a deterministic `_id` derived from the hash of `(denomination, crop_name, filing_date)` — so re-running the pipeline on the same PDF is idempotent and never creates duplicates.

After insertion, two automatic post-processing steps run:

**State normalization** — Raw state strings from the gazette (abbreviations like "UP", "MH", old names like "Orissa", zone labels like "North Zone") are resolved to canonical Indian state names using a fuzzy lookup against Survey of India boundary data. A `states_normalized` field is written to each record.

**Geotagging** — Human applicants (individual farmers and breeders) are located at the finest geographic level available in their address: **village → tehsil → district → state**. Village coordinates come from a 4.2 GB pan-India village GeoJSON file streamed in chunks. Tehsil, district, and state records store both a centroid point and a boundary polygon — enabling future climate data to be spatially averaged over the entire area.

---

## The Dashboard: Making Data Explorable

We built a web dashboard (FastAPI backend + vanilla JS frontend with Leaflet maps) that lets anyone explore the registered variety database without writing a single line of code.

### Filter Sidebar

The left panel allows multi-select filtering across:
- **Crop name** — paddy, wheat, mustard, sorghum, and dozens more
- **Category** — New Variety, Farmers' Variety, Essentially Derived, etc.
- **Season** — Kharif, Rabi, Zaid
- **State** — all Indian states where varieties are registered
- **Maturity** — early, medium, late
- **Irrigation** — irrigated, rainfed, both
- **Stress tolerance** — cycling buttons for Heat / Frost / Drought / Salinity / Waterlogging, each cycling through Sensitive → Moderate → Tolerant → off

A live result count updates as filters are applied.

### Map View

Geotagged variety records are plotted on an interactive Leaflet map of India:

- **Village-level records** appear as individual clustered markers (aggregated at zoom-out, expanded on zoom-in)
- **Tehsil, District, and State-level records** appear as filled boundary polygons — with progressively lighter fills from tehsil (most precise, darker blue) to state (lightest)

Clicking any marker or polygon opens a popup showing the number of varieties at that location, a list of variety cards with denomination, crop, and applicant, and a link for full record inspection.

When boundaries overlap (e.g. a district polygon under a state polygon), a smart hit-test using ray-casting point-in-polygon identifies all overlapping layers and groups their records into a single popup — so no record is hidden behind another.

---

## The Data: What We Have So Far

| Period | Issues Processed | Approx. Records |
|--------|-----------------|-----------------|
| Dec 2024 | 1 | ~80 |
| Jan – May 2025 | 5 | ~350 |
| Jun – Nov 2025 | 6 | ~550 |
| Dec 2025 – May 2026 | 6 | ~400 |
| **Total** | **18** | **~1,380** |

Geotagging resolution breakdown across human applicants:
- **Village-level**: ~44% of records
- **District-level**: ~40%
- **Tehsil-level**: ~16%
- **State-level**: ~1%

---

## Technical Stack

| Component | Technology |
|-----------|-----------|
| PDF extraction | Docling (document intelligence) |
| LLM extraction | Qwen 2.5 14B via Ollama (local, offline) |
| Database | MongoDB |
| State normalization | Survey of India boundary GeoJSON + fuzzy matching |
| Village geotagging | 4.2 GB pan-India village GeoJSON (streamed) |
| Backend API | FastAPI (Python) |
| Frontend | Vanilla JS + Leaflet.js + MarkerCluster |
| Deployment | Render (web service) + MongoDB Atlas |

All code is open source.

---

## Get Involved

VARTA-Seeds is an early-stage open development. We are looking for:
- **Agronomists** who can validate our extraction schema against real PVJ data
- **Climate scientists** interested in connecting variety-level suitability data to climate datasets
- **Developers** interested in contributing to the extraction pipeline or dashboard
- **Domain experts** who can help define the suitability vector events for specific crops (paddy, wheat, mustard, pulses)

The dashboard will be publicly accessible. If you would like early access or want to contribute, reach out through GDT.

---

*This project is part of a summer research collaboration between IIT Delhi and GDT. The pipeline processes publicly available PPVFRA gazette data and does not reproduce copyrighted content.*
