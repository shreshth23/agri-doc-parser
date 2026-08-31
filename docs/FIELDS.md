# JSON Field Reference — PPVFRA Variety Passport Extractor

Each record corresponds to one plant variety application from the PPVFRA Plant Variety Journal.

---

## Core Identity

### `denomination`
The official variety name as registered. Extracted from the "Denomination :" field in the passport section.  
**Type:** `string | null`  
**Example:** `"TAG 73 (TAG 14-73)"`, `"TMRH 2112"`

### `registration_no`
PPVFRA registration number, only present if the variety has been formally registered.  
Extracted from the sentence "has been accepted and given registration number ---REG/YYYY/NNNN---".  
**Type:** `string | null`  
**Format:** `REG/YYYY/NNNN`  
**Example:** `"REG/2022/0185"` — most records are `null`

### `crop_name`
Common name of the crop in title case.  
**Type:** `string | null`  
**Example:** `"Rice"`, `"Pearl Millet"`, `"Guava"`

### `crop_scientific_name`
Scientific (Latin) name of the crop.  
**Type:** `string | null`  
**Example:** `"Oryza sativa L."`, `"Arachis hypogaea L."`

---

## Crop Classification

### `crop_category`
Broad agricultural category of the crop.  
**Type:** `string | null`  
**Allowed values (exactly):**

| Value | Crops |
|-------|-------|
| `"Cereal"` | Rice, Wheat, Maize, Pearl Millet, Sorghum, Barley, Finger Millet, Little Millet, Kodo Millet |
| `"Oilseed"` | Groundnut, Mustard, Sunflower, Soybean, Sesame, Castor, Linseed |
| `"Pulse"` | Chickpea, Pigeon Pea, Lentil, Mung Bean, Black Gram, Cowpea |
| `"Vegetable"` | Tomato, Potato, Onion, Brinjal, Cauliflower, Cabbage, Bitter Gourd, Peas, Okra |
| `"Fruit"` | Mango, Banana, Guava, Papaya, Pomegranate, Citrus, Apple, Grape, Coconut |
| `"Flower"` | Lotus, Rose, Marigold, Chrysanthemum, Orchid, all ornamental/aquatic plants |
| `"Spice"` | Turmeric, Ginger, Chilli, Coriander, Cumin, Fenugreek |
| `"Fiber"` | Cotton, Jute |
| `"Other"` | Everything else (e.g. Sugarcane) |

### `variety_type`
How the variety was developed or registered.  
**Type:** `string | null`  
**Allowed values (exactly):**
- `"New"` — newly bred variety
- `"Farmer"` — farmer-developed/conserved variety
- `"Extant (VCK)"` — variety already in commercial use before registration

### `classification`
Breeding classification of the variety.  
**Type:** `string | null`  
**Allowed values (exactly):**
- `"Typical"` — open-pollinated or standard variety
- `"Hybrid"` — F1 hybrid
- `"Parental Line"` — inbred or CMS line used to produce hybrids

---

## Agronomic Profile

### `season`
Cropping season(s) the variety is suited for, inferred from the "Time of sowing" field.  
**Type:** `array of strings`  
**Allowed values (exactly):** `"Kharif"`, `"Rabi"`, `"Zaid"`, `"Perennial"`  
**Rules:**
- Fruit and Flower category crops → always `["Perennial"]`
- Kharif = sown June–September; Rabi = sown October–February; Zaid = sown March–May
- `"Perennial"` never appears alongside the other three
- Never empty — defaults to `["Kharif"]` if undetermined

**Example:** `["Kharif"]`, `["Kharif", "Rabi"]`, `["Perennial"]`

### `days_to_maturity`
Maturity class of the variety.  
**Type:** `string | null`  
**Allowed values (exactly):** `"Early"`, `"Medium"`, `"Late"`  
- `< 90 days` → `"Early"`, `90–120 days` → `"Medium"`, `> 120 days` → `"Late"`

### `irrigation_type`
Water requirement classification from the "Irrigated/Rainfed" row.  
**Type:** `string | null`  
**Allowed values (exactly):** `"Irrigated"`, `"Rainfed"`, `"Both"`

### `soil_fertility`
Soil fertility suitability from the "Low fertility/High fertility" row.  
**Type:** `string | null`  
**Allowed values (exactly):** `"Low"`, `"Medium"`, `"High"`, `"Low to High"`, `"Medium to High"`

### `suitability_states`
Indian states where the variety is recommended for cultivation.  
**Type:** `array of strings`  
**Values:** Standard Indian state names (e.g. `"Telangana"`, `"Maharashtra"`)  
- Zone codes alone (e.g. "Zone-II") → `[]`  
- "All India" or "entire country" → `["All India"]`  
- Districts are resolved to their state

---

## Applicant & Dates

### `applicant_name`
Name of the variety applicant (breeder or institution), from the "Applicant :" field in the passport section. Does not include filing agents or address details.  
**Type:** `string | null`  
**Example:** `"Bayer Crop Science LP"`, `"Dr. Panjabrao Deshmukh Krishi Vidyapeeth"`

### `date_of_filing`
Date the application was received by PPVFRA.  
**Type:** `string | null`  
**Format:** `DD/MM/YYYY`  
**Example:** `"14/12/2022"`

### `date_of_acceptance`
Date the application was formally accepted.  
**Type:** `string | null`  
**Format:** `DD/MM/YYYY`  
**Example:** `"15/12/2025"`

### `date_of_commercialization`
Date the variety was first commercialized (sold/released). Only present for Extant (VCK) varieties that were already in market before registration.  
**Type:** `string | null`  
**Format:** `DD/MM/YYYY`  
**Example:** `"24/12/2021"` — most New and Farmer varieties are `null`

---

## Variety Relationships

### `reference_varieties`
List of reference varieties used for DUS (Distinctness, Uniformity, Stability) comparison. From the "Name of reference variety" field in the passport section.  
**Type:** `array of strings`  
**Example:** `["Gangapuri", "JL-24"]`, `["Pan 802"]`

---

## Agronomic Attributes (`agronomic_attributes`)

Structured, ML-ready attributes extracted from Section E of the passport.  
All keys are optional — only keys with real document values are emitted.

### Phenology
| Key | Type | Unit | Description |
|-----|------|------|-------------|
| `days_to_flowering` | `int` | days | Days from sowing to 50% flowering |
| `days_to_maturity` | `int` | days | Total crop duration |
| `days_to_fruiting` | `int` | days | Days from fruit set to harvest (fruits/trees) |

### Yield
| Key | Type | Description |
|-----|------|-------------|
| `yield_potential` | `{min, max, unit}` | Grain/seed/pod yield in **q/acre** |
| `yield_lint` | `{min, max, unit}` | Cotton lint yield in **q/acre** |
| `yield_kapas` | `{min, max, unit}` | Cotton seed-cotton (kapas) yield in **q/acre** |
| `yield_secondary` | `{min, max, unit}` | Per-plant/per-tree yields that can't convert to q/acre (original unit kept) |

### Fertilizer NPK
Single-condition form:

| Key | Type | Unit |
|-----|------|------|
| `fertilizer_n_kg_ha` | `float` | kg/ha |
| `fertilizer_p_kg_ha` | `float` | kg/ha |
| `fertilizer_k_kg_ha` | `float` | kg/ha |
| `fertilizer_condition` | `"irrigated"\|"rainfed"\|"both"\|null` | — |

When separate irrigated and rainfed doses both appear:

| Key | Type |
|-----|------|
| `fertilizer_irrigated` | `{n, p, k}` floats in kg/ha |
| `fertilizer_rainfed` | `{n, p, k}` floats in kg/ha |

### Agronomic Inputs
| Key | Type | Unit |
|-----|------|------|
| `seed_rate` | `{min, max, unit}` | kg/acre |
| `spacing_row_cm` | `float` | cm |
| `spacing_plant_cm` | `float` | cm |

### Seed/Grain Quality
| Key | Type | Unit |
|-----|------|------|
| `seed_weight_g` | `float` | grams (1000-seed weight) |
| `oil_content_pct` | `float` | % |
| `protein_content_pct` | `float` | % |

### Fiber Quality (Cotton)
| Key | Type | Unit/Values |
|-----|------|-------------|
| `fiber_length_mm` | `float` | mm |
| `fiber_fineness_micronaire` | `float` | micronaire |
| `fiber_uniformity_pct` | `float` | % |
| `fiber_colour` | `string` | `"white"` \| `"cream"` \| `"brown"` |

### Stress Tolerance
Each key is `"tolerant"` | `"moderate"` | `"sensitive"`:

`tolerance_temperature`, `tolerance_water_stagnation`, `tolerance_drought`, `tolerance_salinity`

### Pest & Disease Resistance
```json
"pest_disease_resistance": {
  "resistant":             ["bacterial_leaf_blight", "bph"],
  "moderately_resistant":  [],
  "tolerant":              ["blast", "alternaria"],
  "moderately_susceptible": [],
  "susceptible":           ["powdery_mildew"],
  "overall": "moderate"
}
```
`overall` is `"high"` | `"moderate"` | `"low"` | `null`.  
Pathogen names are standardized snake_case (e.g. `bacterial_leaf_blight`, `bph`, `whitefly`, `jassid`).

### Growth Habit
| Key | Allowed values |
|-----|----------------|
| `growth_habit` | `"determinate"` \| `"indeterminate"` \| `"semi-determinate"` |
| `plant_form` | `"erect"` \| `"spreading"` \| `"semi-erect"` \| `"semi-spreading"` |

### Post-Harvest (horticulture only)
| Key | Type | Unit/Values |
|-----|------|-------------|
| `shelf_life_days` | `int` | days |
| `transport_potential_days` | `int` | days |
| `fruit_firmness` | `string` | `"soft"` \| `"medium"` \| `"firm"` \| `"very_firm"` |
| `fruit_sweetness_brix` | `float` | °Brix |
| `fruit_weight_g` | `float` | grams |

### Crop-Specific
| Key | Crops | Type |
|-----|-------|------|
| `sucrose_pct` | Sugarcane | float |
| `pol_content_pct` | Sugarcane | float |
| `ccs_t_ha` | Sugarcane | float (commercial cane sugar t/ha) |
| `fat_content_pct` | Cocoa | float |
| `nib_recovery_pct` | Cocoa | float |
| `dry_bean_weight_g` | Cocoa | float (single dry bean) |
| `dry_endosperm_weight_g` | Coconut | float |
| `shell_integrity` | Walnut | `"weak"` \| `"intermediate"` \| `"strong"` |
| `kernel_pct` | Walnut | float |

### Free Text
| Key | Description |
|-----|-------------|
| `ipm_schedule` | IPM / plant protection schedule (verbatim) |
| `notes` | Any other relevant info, unique selling proposition |

---

## DUS Characteristics

These three fields capture the DUS (Distinctness, Uniformity, Stability) testing data from the variety description section.

### `grouping_characteristics`
Traits from **Section A** of the DUS table — used to group varieties for comparison. The table may have 2 or 3 columns; trait names and values are extracted as-is including numeric DUS codes in parentheses.  
**Type:** `object` — `{ "trait name": "value" }`  
**Example:**
```json
{
  "Plant: Growth habit": "Erect",
  "Time of heading (50% of plants with panicles) (Characteristics 20)": "Medium (5)",
  "Decorticated grain: Length (Characteristics 54)": "Extra-long (9)"
}
```

### `distinct_characteristics_candidate`
Traits from **Section B** — characteristics that make the candidate variety distinct from the reference. Free-text sentence format with variable separators (`:`, `-`, `is`, `;`).  
**Type:** `object` — `{ "trait name": "value" }`  
**Example:**
```json
{
  "Stem: Pubescence": "Sparse",
  "Grain Width": "Narrow"
}
```

### `distinct_characteristics_reference`
Traits from **Section C** — the corresponding values for each reference variety, showing how it differs from the candidate.  
**Type:** `array of objects`  
**Structure:** `[{ "name": "VarietyName", "characteristics": { "trait": "value" } }]`  
**Example:**
```json
[
  { "name": "Gangapuri", "characteristics": { "Stem: Pubescence": "Medium" } },
  { "name": "JL-24",    "characteristics": { "Stem: Pubescence": "Absent" } }
]
```

---

## Metadata

### `source_pdf`
Name of the source PDF file this record was extracted from. Added programmatically, not by the LLM.  
**Type:** `string`  
**Example:** `"2025_dec.pdf"`, `"2026_jan.pdf"`

### `year`
PVJ issue year. Added programmatically (not by the LLM) via regex over `source_pdf` — see `tools/extract_year.py`. `null` if no 4-digit year could be found in `source_pdf`.  
**Type:** `int | null`  
**Example:** `2025`, `2026`
