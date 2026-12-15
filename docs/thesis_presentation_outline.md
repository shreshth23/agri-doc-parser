# Thesis Presentation — Outline (15 slides)

Focus: the scoring work (climate, soil, combined, filters). Document parsing kept to one slide.
Source for every number and figure: `docs/presentation.html` (slide titles given as "from:").

---

## 1. Title
- Thesis title, name, supervisor, IIT Delhi, semester.
- One line: *"Finding where a rice variety will grow well, from climate, soil and variety traits."*

## 2. The Problem
- Thousands of rice varieties are registered, but there is no easy way to say where else a variety will do well.
- Two questions the thesis answers:
  1. A variety does well in district X — which other districts are similar? (district → districts)
  2. A farmer is in district Y — which varieties suit it? (district → varieties)
- Visual: two arrows, one per question.

## 3. System Overview
- One pipeline picture: **Data → Similarity scoring → Filters → Apps**.
  - Data: variety records, ERA5-Land climate, SoilGrids soil, Survey of India district boundaries (731 districts).
  - Scoring: climate score, soil score, combined score.
  - Filters: rule engine checks (heat, drought, rain, water depth …).
  - Apps: District Scoring page, Farmer App.
- This slide doubles as the agenda.

## 4. Variety Data (the only document-parsing slide)
- PPVFRA gazette PDFs → LLM extraction → structured records (duration, stem length, heat/drought tolerance, home districts).
- Duration classes: short 90 d / medium 120 d / long 150 d.
- Key numbers only: records extracted, 614 varieties scored.
- from: "PPVFRA Document Parser", "Rice Variety Classification & Similarity Vectors"

## 5. Climate Data — Crop-Stage Features
- ERA5-Land daily data, processed in Google Earth Engine: daily → weekly → stage features per district per year.
- Season anchored to the district's monsoon onset week (offsets 0/1/2 weeks → 3 vectors per year).
- Rice season split into 7 growth stages; features per stage (heat-stress days, rain, soil moisture …).
- Visual: stage-week timeline + Karnal 2025 example.
- from: "ERA5 Climate Data Pipeline", "Stage Feature Asset"

## 6. Climate Similarity — Comparing Two Seasons
- For each feature: match if |source − target| ≤ crop-specific tolerance.
- Score = matched features / compared features.
- Why threshold matching and not cosine: a per-feature hard limit, no single feature can dominate.
- Visual: the match/no-match step chart.
- from: "Climate-Analog Similarity Scoring — Current Methodology"

## 7. District-to-District Climate Score
- Source window (5 past years where the variety is proven) × target window (last 5 years) → up to 15 × 15 = 225 season pairs.
- Three ways to aggregate:
  - Count: share of all pairs that match.
  - Target Coverage: share of target seasons that have at least one matching source season.
  - Symmetric Coverage: coverage checked in both directions.
- Visual: the 6 × 6 worked heatmap, read three ways.
- from: "District-to-District Suitability Scoring", "Target Coverage", "Symmetric Coverage"

## 8. Soil — National Soil Types
- SoilGrids 250 m: 20 features per pixel (clay, silt, sand, pH, SOC, N, CEC, bulk density at 2–3 depths), median/IQR normalisation.
- K-means on all ~50 M pixels of India → 25 soil types; each district = shares of these types.
- Why K = 25: elbow at 20 (84 % variance), saturation at 30; 25 keeps districts sharing types.
- Visual: K-sweep chart + India soil-type map.
- from: "Soil Feature Vector", "National Clustering — Method / Run & Analytics"

## 9. Soil Similarity — Soft Cosine
- Plain cosine only rewards identical soil types → near-zero for similar soils.
- Soft cosine gives partial credit for soil types with close properties (Gaussian similarity between cluster centres, σ = 2.04).
- Example, Karnal vs Kota: cosine 2.1 % → soft cosine 72.6 %; Jaisalmer (desert) stays low at 12.5 %.
- from: "Soil Similarity — Cosine", "Soil Similarity — Soft Cosine"

## 10. Combined Score — Climate × Soil
- Weighted geometric mean: Combined = (1+C)^(w1/(w1+w2)) · (1+S)^(w2/(w1+w2)) − 1.
- Pulled towards the weaker score — a district needs both; soil alone can never lift a district (≤ 9.1 % if C = 0).
- Example, Karimnagar as source: Rajanna Sircilla #1 (73 / 94 → 83 %); Warangal 100 % climate but 31.5 % soil → #13.
- from: "Combined Score — Climate × Soil"

## 11. Filters — The Rule Engine
- Scores say "similar"; filters say "watch out for this".
- Flow: data sources → per-district season values → signals → rules → result (Flagged / Passed / Not applicable).
- Four kinds of input: base data, variety traits, auto-filled site values, farmer answers.
- Evidence card: every flag shows the values measured and why it could be wrong.
- from: "Rule Engine — The Whole Flow", "The Evidence Card"

## 12. Filters — Results
- Heat at flowering (flowering-hour temperatures, not the day's maximum): 160 districts flagged vs 334 on daily max — half of the "too hot" districts are fine.
- Dry spell before flowering, heat + drought together, transplant shock.
- Farmer-answer filters that run for almost every variety: rain until harvest, land and water depth.
  - Cuttack, rainfed + low land: 0 → 543 of 614 varieties carry a warning, each with its reason.
- Visual: flagged-district map + one result table.
- from: "Heat at Flowering: Results", "Dry Spell …", "Built on What the Farmer Tells Us"

## 13. Applications
- District Scoring page: pick a source district/variety → ranked districts, choropleth map, rule badges.
- Farmer App: tap your district → ranked rice varieties → 5 one-at-a-time questions → checks per variety (English / Hindi).
- Visual: two screenshots side by side.
- from: "District Scoring — Choropleth Suitability Map", "Farmer App"

## 14. Limitations
- Few varieties record heat/drought tolerance (≈ 32 of 614) → weather filters often "not checked".
- Thresholds (33 / 36 / 39 °C, 40 % of seasons) taken from literature, not yet expert-reviewed.
- District averages (~9 km weather grid) hide field-level variation.
- No field validation of the rankings yet.

## 15. Future Work & Conclusion
- Proposed scoring extensions: weighted features, graded (sigmoid) matching, critical-stage veto.
- More crops (feature sets are per-crop config), more traits, validation with trial data.
- Closing line: what the thesis delivers — a reproducible district-similarity + filter pipeline with two working apps.

---

### Open points before building the deck
- Talk length and audience (committee vs lab) — decides whether slides 5 and 11 stay.
- Whether to show the 731-district SOI boundary switch (currently folded into slide 3).
- Screenshots to capture fresh for slide 13.
