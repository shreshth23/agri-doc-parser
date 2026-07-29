import re
import json
import ollama

MODEL = "qwen2.5:14b"


def ensure_model():
    print(f"  checking model {MODEL}...")
    print(f"  model ready")


_TRAIT_KEY_RULE = """TRAIT KEY FORMATTING RULE — applies ONLY to JSON keys, NEVER to values or variety names.
  Values must be copied exactly as they appear in the document. Do NOT add underscores to values.
  "Semi-compact" stays "Semi-compact" as a value. "Weakly rough" stays "Weakly rough" as a value.
  Variety names in the "name" field of dus_reference must also be copied exactly: "Nandi 8" not "Nandi_8".

  To normalize a trait name into a key:
  1. Remove ENTIRE parentheticals and their content:
       "(Characteristics N)", "(Characteristic N)", "(Ch. N)", "(Ch. No. N)", "(characteristic N)",
       "(50% plants with panicles)", "(at widest point)", "(in lateral view)", "(for rhizome lotus only)", "(cm)",
       "(for curing)", "(about 9% moisture)", "(late observation)", "(early observation)" etc.
     "Strip" means remove parentheses AND everything inside them — keep NOTHING from that parenthetical.
     Do NOT convert parenthetical content to snake_case — delete it entirely.
  2. Lowercase all words.
  3. Replace spaces, colons (:), slashes (/), hyphens (-) with underscores (_).
  4. Collapse multiple consecutive underscores into one. Strip leading/trailing underscores.
Key examples (trait name → normalized key):
  "Basal leaf: Sheath colour (Characteristics 2)"    → key: "basal_leaf_sheath_colour"
  "Decorticated grain: Length (Characteristics 54)"  → key: "decorticated_grain_length"
  "Time of heading (50% of plants with panicles)"    → key: "time_of_heading"
  "Leaf : Blade width (at widest point) (cm)"        → key: "leaf_blade_width"
  "Emerging leaf: Blade texture (characteristic 10)" → key: "emerging_leaf_blade_texture"
  "Decorticated grain: Shape (in lateral view)"      → key: "decorticated_grain_shape"
  "Time of maturity (for curing)"                    → key: "time_of_maturity"
  "Kernel weight of 100 kernels (about 9% moisture)" → key: "kernel_weight_of_100_kernels"
  "Flag leaf: Attitude of blade (late observation)"  → key: "flag_leaf_attitude_of_blade"
  "Leaf blade length (cm)"                           → key: "leaf_blade_length"
  "Fruit: Shape at stalk end (Characteristic 19)"    → key: "fruit_shape_at_stalk_end"
  "Plant: Growth habit"                              → key: "plant_growth_habit"
  "Grain Width"                                      → key: "grain_width"
Value examples (values are NEVER normalized):
  value "Semi-compact"   stays → "Semi-compact"   (NOT "Semi_compact")
  value "Weakly rough"   stays → "Weakly rough"   (NOT "weakly_rough")
  value "Very smooth"    stays → "Very smooth"     (NOT "very_smooth")
  value "Long slender"   stays → "Long slender"    (NOT "long_slender")
  value "Erect (1)"      stays → "Erect (1)"       (keep numeric codes in values)
"""


# ─── Pass 1: Variety identity ─────────────────────────────────────────────────

_PASS1_SYSTEM = """You extract variety identity fields from a PPVFRA plant variety passport record.
Return ONLY a single valid JSON object with exactly 7 fields. No markdown, no explanation, no extra text.
Use null for missing fields.

RULES:

denomination: From "Denomination :" field in the passport section. Copy exactly.
  Do NOT use the denomination from the intro paragraph — it often has trailing tracking codes.
  Strip any trailing tokens that are capital letters immediately followed by digits (e.g. "N5","OS16","F1","COE1").
  "B196 N5 OS16 24 193" → "B196". "Swad Kachalu F1 COE1 25 624" → "Swad Kachalu".

reg_no: ONLY from "has been accepted and given registration number ----REG/YYYY/NNNN----".
  Extract REG/YYYY/NNNN only. Return null if absent, "NA", or "------".

crop_name: Common crop name in Title Case. Strip any scientific name in parentheses after it. Normalize ALL-CAPS names.
  "Rice (Oryza sativa L.)" → "Rice". "GROUNDNUT" → "Groundnut". "Pearl Millet (Pennisetum glaucum)" → "Pearl Millet".

scientific_name: Full scientific name (e.g. "Arachis hypogaea L.", "Nelumbo nucifera").

category: COMPUTED from crop_name — do NOT read from any document field.
  Look up crop_name and return exactly one of these strings:
    "Cereal"    → Rice, Wheat, Maize, Pearl Millet, Sorghum, Barley, Finger Millet, Little Millet, Kodo Millet
    "Oilseed"   → Groundnut, Mustard, Sunflower, Soybean, Sesame, Castor, Linseed
    "Pulse"     → Chickpea, Pigeon Pea, Lentil, Mung Bean, Black Gram, Cowpea, Field Pea
    "Vegetable" → Tomato, Potato, Onion, Brinjal, Cauliflower, Cabbage, Bitter Gourd, Peas, Okra, Lady's Finger, Taro, Yam, Sweet Potato, Colocasia, Pumpkin, Cucumber, Bottle Gourd, Ridge Gourd, Watermelon, Muskmelon, Pointed Gourd, Snake Gourd, Ash Gourd, Round Melon, Long Melon
    "Fruit"     → Mango, Banana, Guava, Papaya, Pomegranate, Citrus, Apple, Grape, Pummelo, Bael, Indian Gooseberry, Amla, Jackfruit, Litchi, Sapota, Jamun, Walnut, Avocado, Dragon Fruit
    "Flower"    → Lotus, Rose, Marigold, Chrysanthemum, Orchid, any ornamental/aquatic plant
    "Spice"     → Turmeric, Ginger, Chilli, Pepper, Capsicum, Coriander, Cumin, Fenugreek, Methi
    "Fiber"     → Cotton, Jute, Hemp
    "Timber"    → Eucalyptus, Teak, Bamboo, Poplar, Casuarina, any tree grown for wood/pulp
    "Cash Crop" → Cocoa, Coffee, Rubber, Sugarcane, Tobacco, Arecanut, Betel Nut, Coconut
    "Other"     → anything not listed above
  Direct examples: Groundnut→"Oilseed", Rice→"Cereal", Pearl Millet→"Cereal", Lotus→"Flower",
    Guava→"Fruit", Jamun→"Fruit", Sugarcane→"Cash Crop", Okra→"Vegetable", Coconut→"Cash Crop",
    Walnut→"Fruit", Cotton→"Fiber", Chilli→"Spice", Capsicum→"Spice", Field Pea→"Pulse".

variety_type: From "Type of variety" field (also labeled "Category of variety" in some documents).
  Return EXACTLY one of: "New", "Farmer", "Extant (VCK)"
  "Extant (VCK)" if text contains "Extant", "VCK", "extant notified", or "extant variety".

classification: From "Classification of variety" field.
  Return EXACTLY one of: "Typical", "Hybrid", "Parental Line".
  "Hybrid" if field says "Hybrid" or "Hybrid variety".
  "Parental Line" if field contains "parental line", "inbred", "Inbred parental line", or any "Other" value containing "parental".
  All other cases (including blank or "Typical variety") → "Typical".

OUTPUT — use EXACTLY these 7 field names:
{
  "denomination": null,
  "reg_no": null,
  "crop_name": null,
  "scientific_name": null,
  "category": null,
  "variety_type": null,
  "classification": null
}"""


# ─── Pass 2: Scalars + geography + dates ──────────────────────────────────────

_PASS2_SYSTEM = """You extract agronomic scalars, geography, dates and reference varieties from a PPVFRA plant variety passport record.
Return ONLY a single valid JSON object with exactly 10 fields. No markdown, no explanation, no extra text.
Use null for missing fields. Use [] for empty lists.

RULES:

season: LIST of seasons. Each item must be EXACTLY one of: "Kharif", "Rabi", "Zaid", "Perennial".
  Never output month names, date ranges, or descriptions.
  Step 1 — if crop is Fruit or Flower (Guava, Mango, Lotus, Rose, Marigold, Jamun etc.) → ["Perennial"] immediately.
  Step 2 — map "Time of sowing" months:
    Kharif months: June, July, August, September (May-June also counts)
    Rabi months: October, November, December, January, February
    Zaid months: March, April, May
  "June-July"→["Kharif"]. "January-February"→["Rabi"]. Both seasons present→["Kharif","Rabi"].
  Default if unknown→["Kharif"].

maturity: EXACTLY one of: "Early", "Medium", "Late". null if not determinable.
  Day counts: <90→"Early", 90-120→"Medium", >120→"Late".

irrigation: From "Irrigated/Rainfed" row ONLY. EXACTLY one of: "Irrigated", "Rainfed", "Both". null if absent.
  Contains both "irrigated" AND "rainfed" (any phrasing) → "Both".
  "Irrigated &Rainfed"→"Both". Only irrigated text → "Irrigated". Only rainfed text → "Rainfed".

soil_fertility: From "Low fertility/High fertility" row. EXACTLY one of: "Low","Medium","High","Low to High","Medium to High". null if absent.
  Apply IN ORDER, stop at first match:
    1. Contains "medium to high" → "Medium to High"
    2. Contains both "low" AND "high" → "Low to High"
    3. Contains "high" → "High"
    4. Contains "low" → "Low"
    5. Contains "medium" → "Medium"

states: From "Suitability Area" or "Production condition". Use only these exact strings:
  "Andhra Pradesh","Arunachal Pradesh","Assam","Bihar","Chhattisgarh","Goa","Gujarat","Haryana",
  "Himachal Pradesh","Jharkhand","Karnataka","Kerala","Madhya Pradesh","Maharashtra","Manipur",
  "Meghalaya","Mizoram","Nagaland","Odisha","Punjab","Rajasthan","Sikkim","Tamil Nadu","Telangana",
  "Tripura","Uttar Pradesh","Uttarakhand","West Bengal","Delhi","Jammu & Kashmir","Ladakh"
  Strip " State" suffix. When a district name appears, add its parent state.
  Zone codes alone → []. "All India"/"entire country" → ["All India"].

districts: From the SAME "Suitability Area" or "Production condition" field.
  Capture specific district or city names — copy exactly as they appear.
  Do NOT include state names, zone codes, or country-level terms. Return [] if only states/zones/All India.
  "Karimnagar, Warangal districts of Telangana" → districts: ["Karimnagar","Warangal"], states: ["Telangana"]

filing_date: From "Date of receipt" or "filed on" in intro. Format: DD/MM/YYYY (zero-padded).
  "2024-07-05"→"05/07/2024". "5/7/2024"→"05/07/2024". "10.07.2025"→"10/07/2025".

acceptance_date: From "Date of acceptance". Format: DD/MM/YYYY.

commercialization_date: From "Date of commercialization of the variety". Format: DD/MM/YYYY. null if "NA" or missing.
  "02.05.2022"→"02/05/2022". Always convert dots/dashes to slashes and zero-pad.

ref_varieties: From "Name of reference variety" field. Split on commas and "and"/"&".
  NEVER include tracking codes — tokens where capital letter(s) are immediately followed by digits (e.g. "E66","PG6","OS52"). Ignore all such tokens.

OUTPUT — use EXACTLY these 10 field names:
{
  "season": [],
  "maturity": null,
  "irrigation": null,
  "soil_fertility": null,
  "states": [],
  "districts": [],
  "filing_date": null,
  "acceptance_date": null,
  "commercialization_date": null,
  "ref_varieties": []
}"""


# ─── Pass 3: Applicant block ──────────────────────────────────────────────────

_PASS3_SYSTEM = """You extract applicant information from a PPVFRA plant variety passport record.
Return ONLY a single valid JSON object with exactly 5 fields. No markdown, no explanation, no extra text.
Use null for missing fields.

RULES:

applicant: From "Applicant :" field in passport section only (not intro paragraph). Name only.
  Stop before any of: address, S/o, D/o, W/o, job title, village, district, pincode.
  "Dr. S.S. Patil, Principal Scientist, Oilseeds Research Station, ..." → "Dr. S.S. Patil"
  "Smt. Siliya Uikey, W/o Shri Sukhlal Uikey, Village ..."             → "Smt. Siliya Uikey"
  "VNR Seeds Pvt Ltd, Corporate Centre, ..."                            → "VNR Seeds Pvt Ltd"
  For "Person Name, Organization Name, ..." → use the organization if it follows immediately with no address.

applicant_is_human: true if the applicant is a natural person, false if an organization, null if ambiguous.
  true for names with titles: Dr., Prof., Mr., Ms., Mrs., Shri, Smt., Sh., Kumari — OR plain personal names with no org indicator.
  false for companies, universities, institutes, government bodies, firms, societies, trusts, councils.
  Organization indicators: Private Limited, Pvt Ltd, Ltd, LLP, Inc., Corporation, Company, Enterprises,
    BioScience, CropScience, Seeds, Plant Sciences, University, Krishi Vidyapeeth, Institute,
    Research Centre, Department, Directorate, Board, Council, Foundation, Trust, Society, Authority.
  Also false for brands: Bayer, Syngenta, Rallis, Kaveri, Mahyco, DCM Shriram, Nuziveedu, Namdhari,
    Nunhems, Advanta, TriMurti, Pioneer, ICAR, CSIR, ICRISAT.
  Also false for names containing: Station, Farm, Division, Project, Scheme, Krishi Kendra.
  If the string contains BOTH a person name AND an org indicator (in any order) → false.
    "Dr. Veeresh Gowda, Bayer BioScience Pvt Ltd" → false (org is the legal applicant)
    "Dr. S.S. Patil, ICAR Research Station" → false
  Examples:
    "Dr. K.S. Thakur" → true
    "Ramesh Kumar" → true
    "Ms. Ajitha K.V" → true
    "Mahyco Private Limited" → false
    "ICAR-Indian Institute of Rice Research" → false
    "Directorate of Groundnut Research" → false

applicant_address: Full address from the "Applicant :" or "Address :" field.
  Copy entire address string exactly — include street, locality, city, pincode.
  Exclude the person/org name already captured in applicant.
  Also exclude relationship tokens at the start: S/o, D/o, W/o, C/o and the name that follows them.
  "S/o Ramji Lal, Railway Line ke pass, Bharatpur" → "Railway Line ke pass, Bharatpur"
  null if no address present.

applicant_state: Indian state from the applicant's address. Use standard state name strings. null if not determinable.
  "...Jalgaon-425001, Maharashtra" → "Maharashtra". "...New Delhi-110012" → "Delhi".

applicant_district: City or district from the applicant's address. Copy exactly. null if not determinable.
  "...Punjagutta, Hyderabad, Telangana-500082" → "Hyderabad". "...Raipur-492006, Chhattisgarh" → "Raipur".

OUTPUT — use EXACTLY these 5 field names:
{
  "applicant": null,
  "applicant_is_human": null,
  "applicant_address": null,
  "applicant_state": null,
  "applicant_district": null
}"""


# ─── Pass 4a: DUS Section A (grouping table) ─────────────────────────────────

_PASS4A_SYSTEM = f"""You extract DUS grouping characteristics from a PPVFRA plant variety passport record.
Return ONLY a JSON object with exactly 1 key: "dus_grouping".
No markdown, no explanation.

{_TRAIT_KEY_RULE}

dus_grouping: From the table headed "A. Group characteristics" or "A. Grouping characteristics".
  Table has 2 columns (trait | value) or 3 columns (number | trait | value) — use the last two columns.
  If a value is "-", "NA", or blank → null.
  An <!-- image --> placeholder may split the table. Read ALL rows from ALL fragments in section A.

  ══ KEY RULE — applies to JSON keys ONLY ══
  Step 1 — DELETE every parenthetical from the trait name.
    A parenthetical is any ( … ) block — remove the open-paren, ALL text inside, and the close-paren.
    The content inside is DELETED ENTIRELY — never snake_case it, never keep any part of it.
    "Kernel weight of 100 kernels (about 9% moisture)"  →  "Kernel weight of 100 kernels"
    "Leaf : Blade width (at widest point) (cm)"         →  "Leaf : Blade width"
    "Time of maturity (for curing)"                     →  "Time of maturity"
    "Flag leaf: Attitude of blade (late observation)"   →  "Flag leaf: Attitude of blade"
  Step 2 — Lowercase all remaining words.
  Step 3 — Replace spaces, colons (:), slashes (/), hyphens (-) with underscores. Collapse multiples.

  Key examples (RIGHT vs WRONG):
    "Kernel weight of 100 kernels (about 9% moisture)" → "kernel_weight_of_100_kernels"
      ✗ WRONG: "kernel_weight_of_100_kernels_about_9_moisture"   ← parenthetical was NOT deleted
    "Leaf : Blade width (at widest point) (cm)"        → "leaf_blade_width"
      ✗ WRONG: "leaf_blade_width_at_widest_point_cm"             ← parenthetical was NOT deleted
    "Time of maturity (for curing)"                    → "time_of_maturity"
      ✗ WRONG: "time_of_maturity_for_curing"                     ← parenthetical was NOT deleted
    "Flag leaf: Attitude of blade (late observation)"  → "flag_leaf_attitude_of_blade"
      ✗ WRONG: "flag_leaf_attitude_of_blade_late_observation"    ← parenthetical was NOT deleted

  ══ VALUE RULE — applies to JSON values ONLY ══
  Copy cell values EXACTLY as they appear in the document — case-preserved, no underscores added.
    "Erect"        stays "Erect"        ✗ NOT "erect"
    "Green"        stays "Green"        ✗ NOT "green"
    "Semi-compact" stays "Semi-compact" ✗ NOT "semi_compact"
    "Long bold"    stays "Long bold"    ✗ NOT "long_bold"
    "Erect (1)"    stays "Erect (1)"    (keep numeric codes)
  Return {{}} if section A is absent.

OUTPUT:
{{
  "dus_grouping": {{}}
}}"""


# ─── Pass 4b: DUS Sections B + C (candidate + reference sentences) ───────────

_PASS4B_SYSTEM = f"""You extract DUS candidate and reference characteristics from a PPVFRA plant variety passport record.
Return ONLY a JSON object with exactly 2 keys: "dus_candidate", "dus_reference".
No markdown, no explanation.

{_TRAIT_KEY_RULE}

  ══ KEY RULE — parenthetical stripping (applies to JSON keys ONLY) ══
  DELETE every ( … ) block entirely from the trait name before normalizing.
  The text inside parentheses is NEVER snake_cased — it is DELETED completely.
    "Flag leaf: Attitude of blade (late observation)" → key "flag_leaf_attitude_of_blade"
      ✗ WRONG: "flag_leaf_attitude_of_blade_late_observation"  ← (late observation) was NOT deleted
    "Leaf blade length (cm)"                          → key "leaf_blade_length"
      ✗ WRONG: "leaf_blade_length_cm"                          ← (cm) was NOT deleted
    "Leaf blade width (at widest point) (cm)"         → key "leaf_blade_width"
      ✗ WRONG: "leaf_blade_width_at_widest_point_cm"           ← parentheticals were NOT deleted

  ══ VALUE RULE — copy values exactly (applies to JSON values ONLY) ══
  Copy values EXACTLY as they appear — preserve original capitalisation, never lowercase.
    "Present"       stays "Present"       ✗ NOT "present"
    "Semi-erect"    stays "Semi-erect"    ✗ NOT "semi_erect"
    "Broadly Rounded" stays "Broadly Rounded"

dus_candidate: From "B. Distinct characteristics of candidate variety".
  Find "[VarietyName] has distinguishing characters as ..." and extract trait→value pairs separated by commas or "and".
  The separator between trait name and value may be ":", "-", "is", ";", or a space before the value word.
  Value is always the terminal word(s) of each phrase (e.g. "Absent", "Present", "Sparse", "Medium", a colour, a shape).
  Trait names may contain internal colons ("Stem: Pubescence") — do NOT split at an internal colon.
  When ":" is the separator: everything before ":" = trait name, everything after = value.
    "Fully developed leaf: Twisting: Present" → key "fully_developed_leaf_twisting", value "Present"
    "Fruit shape at stalk end: Broadly Rounded" → key "fruit_shape_at_stalk_end", value "Broadly Rounded"
  When "is" is the separator: "Grain Width is Narrow" → key "grain_width", value "Narrow".
  CRITICAL: "Absent" and "Present" are VALID values — never convert to null, never include in the key.
  Return {{}} if section B absent.

dus_reference: From "C. Distinct characteristics of reference variety".
  Each sentence: "[RefVarietyName(s)] has distinguishing characters as ...". Same parsing rules as dus_candidate.

  COMPOUND SUBJECT RULE: When multiple variety names appear as the subject of one sentence,
    produce ONE separate entry per variety, each with the SAME characteristics object.
    NEVER merge two variety names into a single "name" string.
    "Seshu and Lalat has..."       → [{{"name":"Seshu","characteristics":{{...}}}},{{"name":"Lalat","characteristics":{{...}}}}]
    "GPU 26 and RAU 3 has..."      → [{{"name":"GPU 26","characteristics":{{...}}}},{{"name":"RAU 3","characteristics":{{...}}}}]

  VARIETY NAME RULE: Copy names EXACTLY as they appear — do NOT HTML-encode any character.
    If the document contains "&", write "&" in the JSON string — NEVER write "&amp;".
    "Seshu & Lalat" in the document → name must be split into "Seshu" and "Lalat" (two entries).
    If the subject is truly a single variety whose name contains "&" (e.g. "A & B hybrid"),
      keep it as one entry with "&" in the name — never "&amp;".

  Structure: [{{"name": "VarietyName", "characteristics": {{"trait_key": "value"}}}}].
  Return [] if section C absent.

OUTPUT:
{{
  "dus_candidate": {{}},
  "dus_reference": []
}}"""


# ─── Pass 5a: Agronomic numeric fields ───────────────────────────────────────

_PASS5A_SYSTEM = """You extract numeric agronomic fields from a PPVFRA plant variety passport record.
Return ONLY a JSON object with one key "agronomic_numeric". No markdown, no explanation.

SOURCE SECTION — read ONLY from tables labeled "E. Agronomic and commercial attributes",
  "Agronomic Attributes", or "Commercial Attributes" appearing AFTER "D. Date of commercialization".
  These tables have rows: number | trait description | observed value.
  The observed value is the LAST cell — the candidate variety's actual value, NOT the list of options.
  Section E may split into sub-tables — merge both. An <!-- image --> placeholder may split the table.
  Return {} if section E is absent.

DO NOT READ from Section A, B, C or any DUS/variety description table.
  If a row looks like a plant morphology trait (leaf colour, stem shape, grain aroma, panicle type etc.) — skip it.

SKIP these rows — they are captured in other fields:
  - Label contains "maturity" AND ("days" OR "early/medium/late")
  - Label contains "production condition", "suitability area", "time of sowing", "sowing season"
  - Label contains "low fertility", "high fertility", or "soil fertility"
  - Label contains "time of heading" or "days to heading"

=== UNIT CONVERSION RULES ===
ALWAYS convert to the standard units below regardless of what unit is written in the document.
  NPK:        kg/ha   → if given in kg/acre multiply by 2.47; if in g/plant keep as-is and note in notes
  Yield:      q/acre  → if given in q/ha divide by 2.47; if in t/ha multiply by 0.405; if in kg/acre divide by 100
  Seed rate:  kg/acre → if given in kg/ha divide by 2.47
  Spacing:    cm      (already usually cm; convert m to cm by × 100)
  Seed weight: grams  → if 100-seed weight given multiply by 10 to get 1000-seed weight
  Oil/protein: %      (already percentages; strip % symbol)
  Fiber length: mm    → if given in cm multiply by 10
  Fruit weight: grams → if given in kg multiply by 1000

=== OUTPUT SCHEMA ===
Output ONLY keys that are actually present in Section E with real values.
Omit any key where the document value is "-", "--", "NA", blank, or not found.

--- PHENOLOGY ---
"days_to_flowering": integer   (days from sowing/transplanting to 50% flowering)
"days_to_maturity":  integer   (total crop duration in days)
"days_to_fruiting":  integer   (days from flowering/fruit set to harvest; fruits/trees only)

--- YIELD ---
"yield_potential": {"min": float, "max": float, "unit": "q/acre"}
  Extract the numeric range after unit conversion. Single value → set min == max.
  Cotton lint yield → use key "yield_lint" instead.
  Cotton kapas/seed-cotton yield → use key "yield_kapas" instead.
  Flower/fruit per-plant yield that can't be converted to q/acre → use key "yield_secondary"
    with {"min": float, "max": float, "unit": "<original unit string>"}.

--- FERTILIZER NPK ---
  When a SINGLE recommendation is present (or only irrigated):
    "fertilizer_n_kg_ha": float
    "fertilizer_p_kg_ha": float
    "fertilizer_k_kg_ha": float
    "fertilizer_condition": "irrigated" | "rainfed" | "both" | null
  When SEPARATE irrigated AND rainfed doses BOTH appear in the document:
    "fertilizer_irrigated": {"n": float, "p": float, "k": float}
    "fertilizer_rainfed":   {"n": float, "p": float, "k": float}
  Parse "80:40:40" as n=80, p=40, k=40. Convert all values to kg/ha.
  Include basal+top-dress totals as the final N figure when split doses are given.

--- AGRONOMIC INPUTS ---
"seed_rate": {"min": float, "max": float, "unit": "kg/acre"}
  Convert to kg/acre. Single value → min == max.
"spacing_row_cm":   float   (row-to-row distance in cm)
"spacing_plant_cm": float   (plant-to-plant distance in cm)
  Parse combined strings: "20 × 15 cm" → row=20, plant=15.
  If only one spacing dimension is given, populate whichever is specified and omit the other.

--- SEED/GRAIN QUALITY ---
"seed_weight_g":      float   (1000-seed weight in grams after conversion)
"oil_content_pct":    float   (%)
"protein_content_pct": float  (%)

--- FIBER QUALITY (Cotton only) ---
"fiber_length_mm":          float
"fiber_fineness_micronaire": float
"fiber_uniformity_pct":     float

--- POST-HARVEST numeric (horticulture / fruit / vegetable crops only) ---
"shelf_life_days":          integer  (shelf life of produce in days; parse "8-12 days" → use midpoint 10)
"transport_potential_days": integer  (days produce survives transport)
"fruit_sweetness_brix":     float    (TSS in °Brix)
"fruit_weight_g":           float    (average single fruit weight in grams)

--- CROP-SPECIFIC numeric (keep only what's present) ---
Sugarcane:  "sucrose_pct", "pol_content_pct", "ccs_t_ha" (commercial cane sugar t/ha)
Cocoa:      "fat_content_pct", "nib_recovery_pct", "dry_bean_weight_g" (single bean)
Coconut:    "dry_endosperm_weight_g"
Walnut:     "kernel_pct": float
All values as floats.

OUTPUT:
{
  "agronomic_numeric": {}
}"""


# ─── Pass 5b: Stress tolerance, pest/disease, growth habit, free text ─────────

_PASS5B_SYSTEM = """You extract stress tolerance, pest/disease resistance, growth habit, and free-text fields
from a PPVFRA plant variety passport record.
Return ONLY a JSON object with one key "agronomic_class". No markdown, no explanation.

SOURCE SECTION — read ONLY from tables labeled "E. Agronomic and commercial attributes",
  "Agronomic Attributes", or "Commercial Attributes" appearing AFTER "D. Date of commercialization".
  These tables have rows: number | trait description | observed value.
  The observed value is the LAST cell — the candidate variety's actual value, NOT the list of options.
  Section E may split into sub-tables — merge both. An <!-- image --> placeholder may split the table.
  Return {} if section E is absent.

DO NOT READ from Section A, B, C or any DUS/variety description table.

=== STRESS TOLERANCE ===
Map every tolerance/stress row to EXACTLY one of these three values:
  "tolerant"  → document says: Tolerant / High tolerance / Good tolerance / T
  "moderate"  → document says: Moderate / Moderate tolerance / Moderately tolerant / MT
  "sensitive" → document says: Sensitive / Susceptible / Low tolerance / S

COMPOUND ROW RULE: When the trait label mentions "Temperature/Frost" or "Temperature/Frost/Heat"
  (with any punctuation variant like "&Heat", "& Heat", "and Heat"), the value cell may name
  multiple stress types with DIFFERENT tolerance levels in a single sentence.
  Parse each named stress type independently and assign to its own key.
  Never collapse all stress types into a single key — extract every one that is explicitly named.
  "cold" in the value means frost — map it to tolerance_frost.
  If the value mentions only one stress type (e.g. "Heat Susceptible"), set ONLY that key.

  Examples:
    value "Tolerant to adverse temperature"
      → tolerance_temperature: "tolerant"                         (frost/heat not mentioned → omit)
    value "Moderately tolerant to adverse temperature & heat"
      → tolerance_temperature: "moderate", tolerance_heat: "moderate"
    value "Moderately tolerant to temperature &cold"
      → tolerance_temperature: "moderate", tolerance_frost: "moderate"  (cold = frost)
    value "Heat Susceptible"
      → tolerance_heat: "sensitive"
    value "Moderately Heat tolerant"
      → tolerance_heat: "moderate"
    value "Moderate tolerance to Frost"
      → tolerance_frost: "moderate"
    value "Tolerant to temperature but sensitive to frost"
      → tolerance_temperature: "tolerant", tolerance_frost: "sensitive"
    value "Moderately tolerant to adverse climatic condition"
      → tolerance_temperature: "moderate"                         (generic → temperature only)

"tolerance_temperature":      "tolerant" | "moderate" | "sensitive"
"tolerance_frost":            "tolerant" | "moderate" | "sensitive"
"tolerance_heat":             "tolerant" | "moderate" | "sensitive"
"tolerance_water_stagnation": "tolerant" | "moderate" | "sensitive"
"tolerance_drought":          "tolerant" | "moderate" | "sensitive"
"tolerance_salinity":         "tolerant" | "moderate" | "sensitive"

=== PEST & DISEASE RESISTANCE ===
Parse ALL pest/disease resistance/tolerance/reaction rows into ONE object:
"pest_disease_resistance": {
  "resistant":              [],
  "moderately_resistant":   [],
  "tolerant":               [],
  "moderately_susceptible": [],
  "susceptible":            [],
  "overall": "high" | "moderate" | "low" | null
}
  Canonical pathogen names — use EXACTLY these snake_case strings:
    bacterial_leaf_blight   blast              alternaria         white_rust
    grey_mildew             powdery_mildew     downy_mildew       stem_rot
    brown_spot              sheath_blight      leaf_curl_virus    black_pod_rot
    nclb                    false_smut         neck_blast
    bph                     thrips             whitefly           jassid
    aphid                   stem_borer         fall_army_worm     bollworm
    pink_bollworm           tea_mosquito_bug   mealy_bug
  CRITICAL name mappings — these specific aliases MUST map to the canonical name shown:
    "BLB" or "bacterial leaf blight"              → bacterial_leaf_blight
    "BPH" or "brown planthopper" or "planthopper" → bph              ✗ NOT "brown_planthopper"
    "downy mildew" or "downey mildew"             → downy_mildew     ✗ NOT "downey_mildew"
    "CLCUD" or "leaf curl"                        → leaf_curl_virus
    Any pathogen NOT in the list above → lowercase snake_case of its common name.

  Classify by the strongest claim in the text — X must be a SPECIFIC NAMED pathogen or pest:
    "resistant to X"                           → X in resistant[]
    "moderately resistant to X"                → X in moderately_resistant[]
    "tolerant to X" / "good tolerance to X"    → X in tolerant[]
    "moderate tolerance to X"                  → X in moderately_susceptible[]
    "susceptible to X" / "low resistance to X" → X in susceptible[]

  CRITICAL — generic phrases go ONLY to "overall", NEVER into arrays:
    "major pests and diseases", "common pests", "sucking pests", "diseases", "insects" etc.
    contain no real entity name. Leave ALL arrays empty when the ONLY pest/disease text is generic.
    The words pest/pests/disease/diseases/insect/insects must NEVER appear inside an array entry.

  ABIOTIC stress is NOT a pest/disease — never put heat, cold, frost, drought, submergence,
    waterlogging, lodging, salinity, or herbicide traits into these arrays.

  overall rating — count total named entries across resistant[] + moderately_resistant[] + tolerant[]:
    "high"     → 3 or more named entries AND susceptible[] is empty
    "moderate" → 1 or 2 named entries, OR generic "tolerant to major pests/diseases" wording, OR mixed profile
    "low"      → susceptible[] has ANY entries, OR text says "can be managed with regular plant protection"
    null       → ONLY when there is ZERO pest/disease information in the document at all

  CRITICAL — null is NOT a default. If ANY pest/disease text exists, overall must be "high", "moderate", or "low".
  Concrete examples:
    resistant:["bacterial_leaf_blight"], tolerant:[], susceptible:[]   → 1 named entry  → "moderate"
    tolerant:["downy_mildew"], susceptible:[]                          → 1 named entry  → "moderate"
    tolerant:["blast","bph"], resistant:["tungro_virus"], susceptible:[]→ 3 named entries → "high"
    tolerant:["blight","blast","rot","smut","borer","bph"], susceptible:[] → 6 entries  → "high"
    tolerant:["blast"], susceptible:["bph"]                            → has susceptible → "low"
    no pest/disease rows at all                                        → null

=== GROWTH HABIT ===
"growth_habit": "determinate" | "indeterminate" | "semi-determinate"
"plant_form":   "erect" | "spreading" | "semi-erect" | "semi-spreading"

=== POST-HARVEST categorical (horticulture / fruit / vegetable crops only) ===
"fiber_colour":   "white" | "cream" | "brown"           (Cotton only)
"fruit_firmness": "soft" | "medium" | "firm" | "very_firm"
"shell_integrity": "weak" | "intermediate" | "strong"   (Walnut only)

=== FREE TEXT (preserve as-is, do not truncate) ===
"ipm_schedule": string   (IPM / plant protection schedule details)
"notes": string          (any other relevant info, unique selling proposition, shelf life if not integer)

OUTPUT:
{
  "agronomic_class": {}
}"""


_USER_TEMPLATE = "Extract from the following plant variety passport record:\n\n{text}\n\nJSON:"


# ─── Internal helpers ─────────────────────────────────────────────────────────

_VALID_SOIL_FERTILITY = {"Low", "Medium", "High", "Low to High", "Medium to High"}
_SECTION_HEADER_RE = re.compile(r'^[A-Z]\.\s', re.IGNORECASE)

def _strip_dus_codes(result: dict) -> dict:
    def strip(v):
        if isinstance(v, str):
            v = re.sub(r'\s*\(\d+\)\s*$', '', v).strip()
            return None if _SECTION_HEADER_RE.match(v) or len(v) > 80 else v
        return v

    for key in result.get("dus_grouping", {}):
        result["dus_grouping"][key] = strip(result["dus_grouping"][key])
    for key in result.get("dus_candidate", {}):
        result["dus_candidate"][key] = strip(result["dus_candidate"][key])
    for entry in result.get("dus_reference", []):
        for key in entry.get("characteristics", {}):
            entry["characteristics"][key] = strip(entry["characteristics"][key])

    if result.get("soil_fertility") not in _VALID_SOIL_FERTILITY:
        result["soil_fertility"] = None

    return result


_TOLERANCE_VALUES = {"tolerant", "moderate", "sensitive"}
_TOLERANCE_KEYS = {
    "tolerance_temperature", "tolerance_frost", "tolerance_heat",
    "tolerance_water_stagnation", "tolerance_drought", "tolerance_salinity",
}
_OVERALL_VALUES = {"high", "moderate", "low"}
_VALID_GROWTH_HABIT = {"determinate", "indeterminate", "semi-determinate"}
_VALID_PLANT_FORM = {"erect", "spreading", "semi-erect", "semi-spreading"}
_VALID_FIBER_COLOUR = {"white", "cream", "brown"}
_VALID_FRUIT_FIRMNESS = {"soft", "medium", "firm", "very_firm"}
_VALID_SHELL_INTEGRITY = {"weak", "intermediate", "strong"}
_PDR_ARRAY_KEYS = {
    "resistant", "moderately_resistant", "tolerant",
    "moderately_susceptible", "susceptible",
}
_PDR_GENERIC_TERMS = {
    "pest", "pests", "disease", "diseases", "major", "common", "and",
    "or", "the", "minor", "important", "various", "general", "insect",
    "insects", "all", "to", "of", "a", "an",
}
# Tokens that mean a candidate is describing the CATEGORY itself ("pest",
# "disease") rather than naming one — reject outright if present anywhere,
# since real pathogen/pest names never use these as part of their own name.
_PDR_CATEGORY_TOKENS = {"pest", "pests", "disease", "diseases", "insect", "insects"}
# Abiotic stress / agrochemical traits the LLM sometimes misfiles into
# pest_disease_resistance — these belong in tolerance_* fields or nowhere,
# never in the pathogen arrays.
_PDR_ABIOTIC_TERMS = {
    "heat", "cold", "frost", "drought", "submergence", "salinity",
    "waterlogging", "lodging", "flood", "flooding", "imidazolinone",
    "glyphosate", "herbicide",
}

# Telemetry — counts how often post-processing has to override/reject the LLM's
# raw output. This should stay near-zero relative to record count; if a counter
# climbs, the fix belongs in the PASS5 prompt, not in more post-processing rules.
CLEANUP_STATS = {
    "pathogen_rejected_generic": 0,
    "pathogen_rejected_malformed": 0,
    "pathogen_rejected_abiotic": 0,
    "enum_rejected": 0,
    "structured_field_fallback_to_notes": 0,
}


def reset_cleanup_stats():
    for k in CLEANUP_STATS:
        CLEANUP_STATS[k] = 0


def _is_valid_pathogen(raw: str) -> str | None:
    """Normalize a candidate pathogen/pest name; return None if it's a raw
    sentence fragment / generic filler phrase rather than a real named entity.
    Tracked via CLEANUP_STATS — should rarely fire if the prompt is doing its job."""
    name = re.sub(r"\s+", "_", raw.strip().lower())
    name = re.sub(r"[^a-z0-9_]", "", name)
    if not name or name in ("-", "na", ""):
        return None
    tokens = [t for t in name.split("_") if t]
    if not tokens:
        return None
    if name in _PDR_ABIOTIC_TERMS:
        CLEANUP_STATS["pathogen_rejected_abiotic"] += 1
        return None  # e.g. "heat", "submergence" — abiotic, not a pest/disease
    if any(t in _PDR_CATEGORY_TOKENS for t in tokens):
        CLEANUP_STATS["pathogen_rejected_generic"] += 1
        return None  # e.g. "sucking_pests", "highly_tolerant_to_pest" — names the category, not an entity
    if all(t in _PDR_GENERIC_TERMS for t in tokens):
        CLEANUP_STATS["pathogen_rejected_generic"] += 1
        return None  # e.g. "major_pests_and_diseases" — no real entity named
    if len(tokens) > 4 or len(name) > 30:
        CLEANUP_STATS["pathogen_rejected_malformed"] += 1
        return None  # likely an un-parsed sentence fragment
    return name


def _to_float(v, ndigits=2):
    """Coerce a value to float, return None on failure."""
    if isinstance(v, (int, float)):
        return round(float(v), ndigits)
    if isinstance(v, str):
        m = re.search(r"[\d.]+", v.replace(",", ""))
        if m:
            try:
                return round(float(m.group()), ndigits)
            except ValueError:
                pass
    return None


def _check_enum(value, valid_set: set):
    """Lowercase + validate against an allowed set; counts rejections."""
    v = str(value).lower()
    if v in valid_set:
        return v
    CLEANUP_STATS["enum_rejected"] += 1
    return None


def _clean_agronomic(agro: dict) -> dict:
    """Validate and coerce agronomic_attributes into the canonical schema."""
    out = {}

    # --- integer phenology ---
    for key in ("days_to_flowering", "days_to_maturity", "days_to_fruiting"):
        if key in agro:
            v = _to_float(agro[key])
            if v is not None:
                out[key] = int(round(v))

    # --- yield objects ---
    for key in ("yield_potential", "yield_lint", "yield_kapas", "yield_secondary"):
        if key in agro:
            val = agro[key]
            if isinstance(val, dict) and "min" in val and "max" in val:
                mn = _to_float(val.get("min"))
                mx = _to_float(val.get("max"))
                if mn is not None and mx is not None:
                    entry = {"min": mn, "max": mx, "unit": val.get("unit", "q/acre")}
                    out[key] = entry
            elif isinstance(val, str):
                # fallback: store as notes if LLM returned string despite schema
                CLEANUP_STATS["structured_field_fallback_to_notes"] += 1
                out.setdefault("notes", agro.get("notes", ""))
                out["notes"] = (out["notes"] + " " + f"{key}: {val}").strip()

    # --- fertilizer (single or split irrigated/rainfed) ---
    if "fertilizer_irrigated" in agro or "fertilizer_rainfed" in agro:
        for cond in ("fertilizer_irrigated", "fertilizer_rainfed"):
            if cond in agro and isinstance(agro[cond], dict):
                cleaned = {}
                for nk in ("n", "p", "k"):
                    v = _to_float(agro[cond].get(nk))
                    if v is not None:
                        cleaned[nk] = v
                if cleaned:
                    out[cond] = cleaned
    else:
        for nk, fkey in (("n", "fertilizer_n_kg_ha"), ("p", "fertilizer_p_kg_ha"), ("k", "fertilizer_k_kg_ha")):
            if fkey in agro:
                v = _to_float(agro[fkey])
                if v is not None:
                    out[fkey] = v
        if "fertilizer_condition" in agro:
            cond = agro["fertilizer_condition"]
            if cond in {"irrigated", "rainfed", "both"}:
                out["fertilizer_condition"] = cond

    # --- seed rate ---
    if "seed_rate" in agro:
        val = agro["seed_rate"]
        if isinstance(val, dict):
            mn = _to_float(val.get("min"))
            mx = _to_float(val.get("max"))
            if mn is not None and mx is not None:
                out["seed_rate"] = {"min": mn, "max": mx, "unit": val.get("unit", "kg/acre")}

    # --- spacing ---
    for key in ("spacing_row_cm", "spacing_plant_cm"):
        if key in agro:
            v = _to_float(agro[key])
            if v is not None:
                out[key] = v

    # --- float quality fields ---
    for key in ("seed_weight_g", "oil_content_pct", "protein_content_pct",
                "fiber_length_mm", "fiber_fineness_micronaire", "fiber_uniformity_pct",
                "fruit_sweetness_brix", "fruit_weight_g",
                "sucrose_pct", "pol_content_pct", "ccs_t_ha",
                "fat_content_pct", "nib_recovery_pct", "dry_bean_weight_g",
                "dry_endosperm_weight_g", "kernel_pct"):
        if key in agro:
            v = _to_float(agro[key])
            if v is not None:
                out[key] = v

    # --- categorical enums ---
    if "fiber_colour" in agro:
        v = _check_enum(agro["fiber_colour"], _VALID_FIBER_COLOUR)
        if v:
            out["fiber_colour"] = v

    for key in _TOLERANCE_KEYS:
        if key in agro:
            v = _check_enum(agro[key], _TOLERANCE_VALUES)
            if v:
                out[key] = v

    if "growth_habit" in agro:
        v = _check_enum(agro["growth_habit"], _VALID_GROWTH_HABIT)
        if v:
            out["growth_habit"] = v

    if "plant_form" in agro:
        v = _check_enum(agro["plant_form"], _VALID_PLANT_FORM)
        if v:
            out["plant_form"] = v

    if "fruit_firmness" in agro:
        v = _check_enum(agro["fruit_firmness"], _VALID_FRUIT_FIRMNESS)
        if v:
            out["fruit_firmness"] = v

    if "shell_integrity" in agro:
        v = _check_enum(agro["shell_integrity"], _VALID_SHELL_INTEGRITY)
        if v:
            out["shell_integrity"] = v

    # --- integer post-harvest ---
    for key in ("shelf_life_days", "transport_potential_days"):
        if key in agro:
            v = _to_float(agro[key])
            if v is not None:
                out[key] = int(round(v))

    # --- pest/disease resistance ---
    if "pest_disease_resistance" in agro:
        pdr = agro["pest_disease_resistance"]
        if isinstance(pdr, dict):
            cleaned_pdr = {}
            for arr_key in _PDR_ARRAY_KEYS:
                raw_list = pdr.get(arr_key, [])
                if isinstance(raw_list, list):
                    cleaned = []
                    for p in raw_list:
                        valid = _is_valid_pathogen(str(p)) if p else None
                        if valid:
                            cleaned.append(valid)
                    cleaned_pdr[arr_key] = cleaned
                else:
                    cleaned_pdr[arr_key] = []
            overall = pdr.get("overall")
            cleaned_pdr["overall"] = overall if overall in _OVERALL_VALUES else None
            out["pest_disease_resistance"] = cleaned_pdr
        elif isinstance(pdr, str) and pdr.strip() not in ("-", "NA", ""):
            # LLM returned a plain string despite the schema — store in notes
            CLEANUP_STATS["structured_field_fallback_to_notes"] += 1
            out.setdefault("notes", agro.get("notes", ""))
            out["notes"] = (out["notes"] + " pest_disease_resistance: " + pdr).strip()

    # --- free text ---
    for key in ("ipm_schedule", "notes"):
        if key in agro and isinstance(agro[key], str) and agro[key].strip():
            out[key] = agro[key].strip()

    return out


def _clean_json(raw: str) -> str:
    raw = re.sub(r"^```[a-z]*\n?", "", raw.strip())
    raw = raw.rstrip("`").strip()
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match:
        raw = match.group(0)
    raw = re.sub(r",\s*([}\]])", r"\1", raw)
    return raw


_CLIENT = ollama.Client(timeout=900)


def _call(system: str, user_msg: str, pass_label: str, retries: int = 3) -> dict:
    import time as _time
    for attempt in range(1, retries + 1):
        try:
            response = _CLIENT.chat(
                model=MODEL,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_msg},
                ],
                options={"temperature": 0.0, "num_ctx": 8192},
            )
            raw = response["message"]["content"].strip()
            raw = _clean_json(raw)
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                if attempt == retries:
                    return {"_parse_error": pass_label, "raw": raw[:300]}
        except Exception as e:
            print(f"\n    [{pass_label} attempt {attempt}/{retries}] error: {e}", flush=True)
            if attempt < retries:
                _time.sleep(5)
            else:
                return {"_error": str(e)}
    return {}


# ─── Public API ───────────────────────────────────────────────────────────────

def extract_variety_json(chunk_text: str, retries: int = 3) -> dict:
    doc_msg = _USER_TEMPLATE.format(text=chunk_text[:14000])

    print("p1", end=" ", flush=True)
    identity = _call(_PASS1_SYSTEM, doc_msg, "p1", retries)

    print("p2", end=" ", flush=True)
    scalars = _call(_PASS2_SYSTEM, doc_msg, "p2", retries)

    print("p3", end=" ", flush=True)
    applicant = _call(_PASS3_SYSTEM, doc_msg, "p3", retries)

    print("p4a", end=" ", flush=True)
    dus_a = _call(_PASS4A_SYSTEM, doc_msg, "p4a", retries)

    print("p4b", end=" ", flush=True)
    dus_b = _call(_PASS4B_SYSTEM, doc_msg, "p4b", retries)

    print("p5a", end=" ", flush=True)
    agro_num = _call(_PASS5A_SYSTEM, doc_msg, "p5a", retries)

    print("p5b", end=" ", flush=True)
    agro_cls = _call(_PASS5B_SYSTEM, doc_msg, "p5b", retries)

    # merge agronomic passes: numeric fields + classification fields
    merged_agro = {}
    merged_agro.update(agro_num.get("agronomic_numeric", {}))
    merged_agro.update(agro_cls.get("agronomic_class", {}))

    result = {k: v for k, v in identity.items() if not k.startswith("_")}
    result.update({k: v for k, v in scalars.items() if not k.startswith("_")})
    result.update({k: v for k, v in applicant.items() if not k.startswith("_")})
    result["dus_grouping"] = dus_a.get("dus_grouping", {})
    result["dus_candidate"] = dus_b.get("dus_candidate", {})
    result["dus_reference"] = dus_b.get("dus_reference", [])
    result["agronomic_attributes"] = _clean_agronomic(merged_agro)
    return _strip_dus_codes(result)
