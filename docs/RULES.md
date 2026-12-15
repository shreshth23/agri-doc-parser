# Rule filters — signals, rules and the data behind them

Filters over the `/score` district ranking are **JSON files**, not Python. A
rule does not read data itself: it combines named **signals**, each signal
measures one thing on a district's data, and the data comes from declared
**sources**. One engine (`tools/rules/engine.py`) interprets all of it.

```
 SOURCES ──► FRAME ──────────────┐
 (datasets)  (per district:      ├──► SIGNALS ──► RULES ──► status per district
             15 vector rows)     │    (one value   (combine    excluded / flagged /
 VARIETY ATTRIBUTES ─────────────┘     each)       signals)    penalized / passed /
 (traits of the variety)                                       not_applicable
```

| Layer | What it is | Where (`tools/rules/…`) |
|---|---|---|
| Source | One dataset and the variables it provides | `sources/*.json` (+ a named Python loader in `loaders/`) |
| Frame | One district's rows (year × onset offset) with the needed variables joined on | `frame.py` (generic, no per-dataset code) |
| Variety attribute | One trait of the variety: where to read it, allowed values | `attributes/*.json` |
| Signal | One named, reusable measurement that returns one value | `signals/*.json` |
| Rule | Binds signals (with arguments) and decides an effect | `definitions/*.json` |
| Evidence card | Why a rule exists: signal strengths, confounders, questions, sources. Explains a decision, never changes it | `evidence/*.json` |

Each of the JSON folders exists per **scope**: once under `common/` and
once under each `crops/<crop>/` (next section).

Everything is discovered by the API (`/score/api/rules`, `/score/api/signals`,
`/score/api/variables`), so the `/score` form and the Variety Browser's
"Suggest Districts" link pick up a new file with no HTML edit.

**Restart the scoring server after adding or editing any of these files** — each
crop's catalogue is loaded and cross-checked once.

## Rules and signals are per crop

Everything built so far is for **rice**. Other crops will need different rules
and different signals, and not only different thresholds: a signal that reads
`s5_temp_max_C` means "flowering" only because rice's crop config
(`tools/era5/crops/rice_*.json`) calls stage 5 Flowering. A wheat config has
its own stages. So the JSON is kept in two scopes:

```
tools/rules/
  engine.py  catalog.py  frame.py  audit.py      the interpreter (crop-agnostic)
  loaders/                                       Python that reads a dataset (crop-agnostic)
  common/                                        applies to EVERY crop
    sources/      era5_stage.json                the base rows: district x year x sowing case
    attributes/   heat_class.json  drought_class.json  irrigation_class.json
    signals/      drought_not_tolerant.json
  crops/
    rice/                                        applies to rice only
      sources/      era5_anthesis.json  era5_establishment.json  derived.json
      attributes/   stem_class.json
      signals/      anthesis_tmax_exceed_share  anthesis_tmax_peak  flowering_tmax_exceed_share
                    pre_flowering_dry_share  pre_flowering_soil_dry_share  pre_flowering_rain_mean
                    flowering_heat_dry_share  flowering_daymax_dry_share
                    establishment_hot_dry_share  establishment_tmax_peak  stem_is_tall
                    grain_fill_deficit_share  grain_fill_rain_mean
      definitions/  heat_at_anthesis  dry_before_flowering  heat_and_drought_together  transplant_shock
                    rain_until_harvest  land_water_depth  water_fit
      evidence/     one card per filter that reads weather data
      variables.json                             the agreed variable list; see docs/variable_schema.html
  parked/                                        NOT loaded; same layout (see "Parked rules")
```

Only files the seven filters use are loaded. Everything else is in `parked/`.

- `<crop>` is the crop config's `"crop"` value, lowercase (`rice`), so every
  duration class and season of a crop shares one set of rules. A rule that
  depends on duration reads `context.duration_class` or a per-duration table in
  its `params`.
- **A crop's catalogue = `common/` + `crops/<crop>/`.** A scoring request for
  `rice_short_kharif` sees exactly that; nothing from another crop.
- **The same id can exist under two crops.** `crops/rice/…/heat_at_flowering.json`
  and `crops/wheat/…/heat_at_flowering.json` are separate rules in separate
  catalogues.
- **A crop cannot redefine something from `common/`.** The same id in both is a
  load error, not a silent override. If a crop needs its own version, it keeps
  its own file and the common one is moved into the crops that still use it.
- A rule under `crops/<crop>/` applies to that crop without saying so
  (`applies_to` is filled in from the folder; one that names a different crop
  is rejected). A rule under `common/` may still limit itself with `applies_to`.
- A crop with no folder yet gets only what is in `common/`: no rules, and the
  rules panel on the `/score` page hides itself.

**What belongs where.** Put a definition in `common/` only if it does not
depend on the crop's growth stages or its DUS trait names: the ERA5 and solar
loaders, traits read from `agronomic_attributes.*`, signals over those traits.
Anything that names a stage variable (`s3_…`, `s5_…`) or a crop-specific DUS
characteristic (`dus_grouping.stem_length_excluding_panicles`) belongs to the crop.

### Adding a crop

1. Stage features first: a crop config in `tools/era5/crops/` and its stage
   CSVs (see `tools/era5/CLIMATE_DATA_HELP.md`). Without them the crop has no
   stage variables for signals to read.
2. `mkdir tools/rules/crops/<crop>/` with whichever of `sources/`,
   `attributes/`, `signals/`, `definitions/` it needs.
3. Write its signals against **its own** stage slugs, then its rules.
4. `python -m tools.rules.audit --crop <crop config id>` to see the signals on
   real data; restart the scoring server.

No Python changes, and nothing in `crops/rice/` is touched.

## What to add for what

| You want to add | Do this |
|---|---|
| A new trait from the PPV&FRA record (morphology, phenology, tolerance) | One file in `attributes/` |
| A trait from an outside dataset (e.g. flower opening time) | One file in `attributes/`; it can be typed into the form straight away |
| A dataset keyed by district + year + onset offset, as CSV | One file in `sources/` with loader `csv_vector` |
| A static per-district dataset (soil, elevation), CSV or JSON | One file in `sources/` with loader `csv_district` |
| A variable computed from other variables | One entry in a `sources/` file with loader `expr` |
| A new measurement on variables that already exist | One file in `signals/` |
| A new rule | One file in `definitions/`, and one in `evidence/` for its card |
| A dataset in an unusual shape, or computed on the fly | One Python loader in `tools/rules/loaders/` + its JSON |
| Rules for another crop | A new `crops/<crop>/` folder (see above) |

Each file goes under `crops/<crop>/` unless it is true for every crop, in which
case `common/`. Only the loader row is code.

## Statuses

A rule yields one status per district:

| status | meaning |
|---|---|
| `excluded` | rule says this district is unsuitable for this variety |
| `flagged` | warning only |
| `penalized` | headline score × `factor` (`adjusted_score_pct`) |
| `passed` | evaluated, no problem found |
| `not_applicable` | could not be evaluated — a required variety attribute is missing, or a signal has no usable data. The reason says which. **Never reported as "passed".** |

Ranking order is never changed by rules; they annotate (or, with
`rule_action=hide`, drop excluded rows).

**Nothing is ever defaulted.** A missing value is *unknown*, unknown propagates
through every comparison, and a rule that depends on an unknown says so.

## Shipped rules (under `crops/rice/`)

Seven filters ship, all flags (never excludes). The five that read weather data have an evidence card and use a cut-off of 40% of the district's recent year × onset-offset cases. Three of them need a farmer's answer (`farm`), so only the farmer app runs them; the District Scoring page leaves them out.

| id | needs | fires when | own dataset |
|---|---|---|---|
| `heat_at_anthesis` | `heat_class` | temperature in the flowering hours (09:30-11:30 IST) exceeds the class limit (33 / 36 / 39 °C) | `era5/anthesis_soi` |
| `dry_before_flowering` | `drought_class` (moderate or sensitive); `stem_class` is card context only | rain over s3 + s4 is below 210 / 225 / 210 mm, **or** mean soil moisture over s3 + s4 is below 0.327 / 0.351 / 0.343 (short / medium / long) | — |
| `heat_and_drought_together` | `heat_class`; `drought_class` is card context only | in the same case, flowering-hours temperature exceeds the class limit **and** `s5_soil_moisture` is below 0.359 / 0.347 / 0.282 | `era5/anthesis_soi` |
| `transplant_shock` | no trait | establishment-stage weekly maximum above 36 °C **and** mean humidity below 45% | `era5/establishment_soi` |
| `rain_until_harvest` | farm `water_regime` = rainfed (irrigated: not relevant); no variety trait beyond duration | grain-filling (s6) water balance, rain minus potential evaporation, below 0 mm | — |
| `land_water_depth` | `stem_class` + farm `land_type` (upland / medium: not relevant) | very short or short on low land; below long on deep water | — |
| `water_fit` | `irrigation_class` + farm `water_regime` | field rainfed, variety registered for irrigated land | — |

Districts flagged on real data (2021–2025, of 729 with data; short / medium / long):

| filter | variety | flagged |
|---|---|---|
| `heat_at_anthesis` | heat sensitive | 148 / 160 / 122 (moderate 0–1, tolerant 0) |
| `dry_before_flowering` | drought sensitive or moderate | 187 / 168 / 164 (tolerant 0) |
| `heat_and_drought_together` | heat sensitive | 42 / 64 / 46 (moderate 0–1, tolerant 0) |
| `transplant_shock` | any | 5 / 3 / 3 |

The farm-answer filters, over the 614 varieties the farmer app scores:

| filter | answers | flagged |
|---|---|---|
| `rain_until_harvest` | rainfed, Cuttack | all 314 long varieties, none of the 300 short or medium |
| `rain_until_harvest` | rainfed, Bathinda or Thanjavur | all 614 |
| `land_water_depth` | low land / deep water | 365 / 486 (13 have no stem length) |
| `water_fit` | rainfed | 67 (105 record irrigation) |

**Read the caveats before quoting results — the numbers are calibration, not established fact:**
- Heat limits (33 / 36 / 39 °C) are mid-bands of Satake & Yoshida 1978, known to us only secondhand via Deb et al. 2024. **PPV&FRA defines no temperature meaning** for sensitive/moderate/tolerant (the labels are applicant-reported).
- Every soil-moisture and rain cut-off is the 20th percentile of India's cases for that duration class: a relative "driest fifth", not a crop requirement. About a fifth of all cases are dry by construction.
- `transplant_shock` uses weekly values (weekly maximum, weekly mean humidity) and the limits come from the filters document without a traced primary source. It applies to transplanted rice only, and the engine cannot yet be told how the crop is established.
- `heat_class` falls back to the generic `tolerance_temperature`, which can mean *cold* — the result's `inputs.heat_class.from` records which field was used.
- Trait coverage is the main limit: 302 of 2,071 rice records carry a heat class and 35 a drought class. Without the trait the filter is `not_applicable`.

`tools/era5/build_establishment.py --years …` rebuilds `era5/establishment_soi` from `era5/weekly_soi`; no Earth Engine is needed. (`build_flowering_nights.py` still rebuilds `era5/flowering_nights_soi` for the parked cold-nights filter.)

- `rain_until_harvest`: the 0 mm cut-off is ours, and soil water left from the monsoon is not counted. The stage calendar follows the south-west monsoon, so north-east-monsoon districts (Tamil Nadu) look drier than they are.
- `land_water_depth`: the height limits are our reading of qualitative sources (Amudha et al. 2023; Basudha Data Paper No. 1) on the DUS cm classes.
- **Parked on 2026-11-24, as nearly always "not checked":** `cold_nights_at_flowering` (cold tolerance recorded for 4 of the 614 scored varieties) and `fertility_fit` (94). Both stay tested in `parked/`.

## Parked rules (`tools/rules/parked/`)

Built before the evidence-card design, and not used by the shipped filters. The engine and the UI never load this folder. The tests load it on top of the shipped files, so everything in it keeps working.

| parked file | what it was for |
|---|---|
| `crops/rice/definitions/heat_at_flowering.json` | heat rule on the daily maximum (exclude) |
| `crops/rice/definitions/pre_flowering_dryness.json` | the first dry-spell rule (needs a tall stem too); replaced by `dry_before_flowering` |
| `crops/rice/definitions/photoperiod_day_length_shift.json` | day-length demonstration, placeholder threshold |
| `crops/rice/signals/flowering_tmax_peak.json` | used by `heat_at_flowering` |
| `crops/rice/signals/panicle_init_day_length_h.json`, `common/attributes/photoperiod_sensitivity.json` | used by the photoperiod rule |
| `crops/rice/signals/flowering_sunrise_ist_h.json`, `common/sources/solar.json` | sunrise and day length, used by the photoperiod rule |

To bring one back, move its files to the same path without `parked/`, then restart the scoring server. A rule also needs an evidence card.

## 1. Sources (`sources/*.json`)

A source declares one dataset. Every variable has a **grain**:

- `vector` — one value per (district, year, onset offset). ERA5 stage features are this; so is anything tied to a growth-stage window.
- `district` — one static value per district.

```json
{
  "id": "era5_anthesis",
  "loader": "csv_vector",
  "grain": "vector", "kind": "anthesis temperature",
  "path": "era5/anthesis_soi/anthesis_{year}_{duration}_{crop}_on{offset}.csv",
  "key": "ADM2_CODE",
  "provides": { "s5_anthesis_tmax_C": { "unit": "C", "stage": "s5", "description": "…" } }
}
```

| loader | use it for | declaration keys |
|---|---|---|
| `era5_stage` | the base rows (`era5/stage_features/*.csv`). Variables come from the crop config's stage features, so a feature added to a crop JSON is usable at once | — |
| `csv_vector` | any CSV with one row per district per year per offset | `path` (template over `{year} {offset} {crop} {duration} {season}`), `key` (default `ADM2_CODE`), `provides`. One file for everything: drop `{year}`/`{offset}` from the path and set `year_column` / `offset_column` |
| `csv_district` | any CSV, or JSON list, with one row per district | `path`, `key`, `provides`; for a JSON object set `records` to the key holding the list |
| `expr` | a column computed from other columns | `provides.<name>.expr` |
| `solar` | sunrise and day length per stage window, computed | — |

- `provides.<name>.column` names the file column when it differs from the variable name.
- `kind` (`climate`, `soil`, `daylight`, …) is what a `not_applicable` reason names: "no usable climate data for this district".
- A source whose file does not exist is **not an error**. Its variables are unknown on every row and the signal's reason says `no data from source <id>`. A rule can be written before its dataset is built.
- Districts are matched by `ADM2_CODE`, never by name (several names exist in two states).
- Two sources may not provide the same variable name; that is a load error.

Shipped: `era5_stage` in `common/` (it takes its stages from whichever crop config is being scored); `era5_anthesis`, `era5_establishment`, `era5_flowering_nights` and `derived` (`pre_flowering_rainfall_mm`, `pre_flowering_soil_moisture`) in `crops/rice/`. Parked: `solar` (`sN_day_length_h`, `sN_sunrise_ist_h`).

`GET /score/api/variables?crop=rice_short_kharif` lists every variable with its source, grain and unit.

## 2. Variety attributes (`attributes/*.json`)

```json
{
  "id": "heat_class", "kind": "tolerance", "type": "category",
  "sources": ["agronomic_attributes.tolerance_heat", "agronomic_attributes.tolerance_temperature"],
  "allowed": ["tolerant", "moderate", "sensitive"]
}
```

- `sources` are dotted paths **into the variety record**; the first usable one wins and the result records which.
- `type: "category"` (default): a value outside `allowed` counts as missing, not guessed.
- `type: "number"`: parsed as a number; `min` / `max` reject extraction errors.
- A path that does not exist in the record yet is fine: the form shows an input for it, and it starts filling in by itself if extraction later adds the field.

Shipped: `heat_class`, `drought_class` and `irrigation_class` in `common/`; `stem_class` in `crops/rice/` (it reads a rice DUS characteristic). Parked: `photoperiod_sensitivity`.

## 3. Signals (`signals/*.json`)

A signal turns data into **one value**. A location signal reads the district's rows:

```json
{
  "id": "flowering_tmax_exceed_share",
  "name": "Share of seasons where flowering-window Tmax exceeds a threshold",
  "stage": "s5", "kind": "heat", "unit": "share",
  "needs": ["s5_temp_max_C"],
  "args": { "threshold_c": { "type": "number", "unit": "C" } },
  "per_vector": [ { "name": "exceeds", "expr": { "gt": [{"var": "s5_temp_max_C"}, {"var": "threshold_c"}] } } ],
  "aggregate": { "op": "share_true", "of": "exceeds" },
  "min_vectors": 3,
  "audit": [ { "threshold_c": 33 }, { "threshold_c": 36 } ],
  "evidence": ["…"], "caveats": ["…"]
}
```

- `needs` — variables it reads (must be provided by some source).
- `args` — what the rule passes in. This is what makes a signal reusable: the heat rule passes a threshold chosen from the variety's heat class; another rule can pass a fixed 37. An argument may carry a `default`.
- `per_vector` — expressions run on each row; later ones may use earlier names.
- `aggregate` — `op` is `share_true`, `count_true`, `count`, `mean`, `min` or `max`; `of` is a `per_vector` name or a variable in `needs`.
- `min_vectors` — fewer usable rows than this and the signal is **unknown**, not zero. Rows with a null value are skipped, not counted as passing.
- `audit` — argument sets the audit command runs the signal with (see below).

A variety signal reads attributes instead:

```json
{ "id": "stem_is_tall", "side": "variety", "attributes": ["stem_class"],
  "expr": { "in": [{"var": "stem_class"}, ["long", "very long"]] } }
```

`GET /score/api/signals?crop=rice_short_kharif` lists that crop's signals, what each reads and which rules use it.

Shipped: thirteen in `crops/rice/` and one in `common/`, each used by at least one filter. Three are parked.

## 4. Rules (`definitions/*.json`)

```json
{
  "id": "heat_at_flowering", "version": 2, "enabled": true,
  "name": "…", "description": "…", "confidence": "high",
  "applies_to": { "crop": ["rice"] },

  "variety": ["heat_class"],                     // attribute ids this rule reads
  "requires": ["heat_class"],                    // missing → not_applicable
  "params": { "tmax_by_class": {"sensitive": 33, "moderate": 36, "tolerant": 39},
              "max_share_of_vectors": 0.4 },     // tunables live here
  "derived": [ { "name": "threshold_c",
      "expr": { "lookup": [{"var": "params.tmax_by_class"}, {"var": "heat_class"}] } } ],

  "uses": [
    { "signal": "flowering_tmax_exceed_share", "as": "overheat_share",
      "with": { "threshold_c": {"var": "threshold_c"} } },
    { "signal": "flowering_tmax_peak", "as": "peak_tmax" }
  ],

  "decision": { "when": { "ge": [{"var": "overheat_share"}, {"var": "params.max_share_of_vectors"}] },
                "effect": { "type": "exclude", "reason": "… {overheat_share:.0%} … (peak {peak_tmax:.1f}C)" } },

  "evidence": ["…"], "caveats": ["…"]            // shown in the UI tooltip
}
```

- `enabled` — ticked by default in the UI.
- `uses[].as` — the name the signal's value gets in this rule (default: the signal id). `when`, `reason` and later `with` expressions read it with `var`.
- `uses[].with` — the signal's arguments, as expressions over `params`, `derived`, attributes and `context` (`context.crop`, `context.duration_class`, `context.season`).
- `uses[].on` — `"target"` (default) or `"source"`: measure the signal on the source district's history instead, so a rule can compare the two.
- `uses[].optional` — by default a location signal with no usable data makes the whole rule `not_applicable`. With `"optional": true` it is just an unknown value, and the decision's three-valued logic takes over.
- **Effect types**: `exclude`, `flag`, `penalize` (needs `"factor"` in (0, 1]).
- **Reason templates** use `{name}` / `{name:.0%}` / `{name:.1f}` over attributes, derived values and signal aliases.

A result carries `signals`: for each bound signal its value, status, rows used, the district it was measured on and the sources it read.

**Plain text and farm answers (optional keys).** These are used by the District Scoring page and by the farmer app (`farmer_app/`):

- `short_name`, `plain`: the check's title and one plain sentence in English.
- `short_name_hi`, `plain_hi`: the same in Hindi. An attribute may also carry `label`, `question` and `label_hi`.
- `farm_context`: `{"skip_when": {"<farmer variable>": [values]}, "reason": "...", "reason_hi": "..."}`.
  - When the farmer's answer matches, the rule is `not_applicable` with `farm_skip` set and that reason, and nothing is measured.
  - An unanswered question never skips a rule.
  - The variable must be a farmer answer (group C) in `variables.json`, and the values must be from its `allowed` list. Both are checked at load.
  - Shipped: `dry_before_flowering` and `heat_and_drought_together` skip on `water_regime: irrigated`; `transplant_shock` skips on `establishment_method: direct_seeded`.
  - Pass the answers as `apply_rules(..., farm={...})`.
- `farm`: a list of farmer answers (group-C ids in `variables.json`) the rule reads like variety attributes.
  - The answer goes into the scope under its own name, lower-cased; an answer outside the variable's `allowed` list counts as unanswered.
  - Listed in `requires`, a missing answer gives `not_applicable` with "farmer has not answered: …".
  - `rule_metadata` reports these as `farm_inputs`. The District Scoring page leaves such rules out, because it never asks the farmer.
- An attribute may carry `map` from a record value (any case) to an allowed value. For example, the parked `fertility_need` maps "Medium to High" to medium, the lower end of the range.

**Two shipped checks compare a farmer answer with a variety trait.** They use no weather data and have no evidence card.

| Rule | Reads | Flags when |
|---|---|---|
| `water_fit` | `irrigation_class` (record `irrigation`) + farm `water_regime` | field rainfed, variety registered for irrigated land |
| `land_water_depth` | `stem_class` (DUS stem length) + farm `land_type` | water stands deep (low land, deep water) and the plant is too short |

Among the 614 varieties the farmer app scores, 105 record irrigation and 601 a stem length. `fertility_fit` (94 record soil fertility) is parked.

### Expressions

JSON nodes, interpreted by `engine.evaluate` — no `eval()`. A literal, a list, or a single-key operator:

| op | args | notes |
|---|---|---|
| `var` | `"path"` | looks up a name; dotted for nested (`params.tmax_by_class`); missing → unknown |
| `gt ge lt le` | `[a, b]` | numeric only; unknown if either side is unknown |
| `eq ne` | `[a, b]` | strings compare case-insensitively |
| `all`/`and`, `any`/`or`, `not` | `[…]` | three-valued: `all([false, unknown])` = false, `all([true, unknown])` = unknown |
| `at_least` | `[n, […]]` | "n of these are true": true once enough are, false once the unknowns cannot make up the gap, otherwise unknown |
| `add mul` | `[…]` | `sub div`: exactly 2; divide by zero = unknown |
| `abs` | `[x]` | |
| `in` | `[x, [list]]` | case-insensitive for strings |
| `lookup` | `[table, key]` | `table` is usually `{"var": "params.something"}`; key lowercased |
| `if` | `[cond, a, b]` | |
| `coalesce` | `[…]` | first non-unknown |

### Load-time checks

Every link is checked when the catalogue loads, and the error names the file:
unknown operator or wrong arity, a rule naming a signal that does not exist, an
unbound or unknown signal argument, a signal needing a variable no source
provides, an attribute that is not declared, a name read before it is defined,
the same variable provided by two sources. The API returns HTTP 500 with that
message rather than misbehaving quietly.

## 5. Evidence cards (`evidence/*.json`)

Adapted from the evidence cards in `SimilarProject/landscape-problem-diagnosis`. A rule names its card with `"card": "<id>"`.

```json
{
  "id": "rice__heat__anthesis_sterility__001",
  "stress": "heat",
  "pathway": "Heat while flowers are open causes spikelet sterility",
  "context": { "crop_systems": ["kharif rice"] },
  "diagnostic_signals": [ {
      "signal_id": "sig_01",
      "binding": "hot_morning_share",
      "active_when": { "ge": [{"var": "hot_morning_share"}, {"var": "params.min_share_of_vectors"}] },
      "severity": "high",
      "direction": "confirms",
      "threshold_confidence": "medium",
      "context_sensitivity": "regional",
      "explanation": "…",
      "interaction_with": ["sig_02"]
  } ],
  "overall_reasoning_note": "…",
  "confounders": [ { "confounder": "…", "how_to_distinguish": "…" } ],
  "missing_variable_questions": [ { "missing_variable": "heat_class", "question_to_user": "…", "how_answer_updates_decision": "…" } ],
  "sources": [ { "citation": "…", "relevance_note": "…" } ],
  "metadata": { "reviewed_by_expert": false }
}
```

- `binding` is the alias of a signal in the rule's `uses`. `active_when` is a normal JSON expression over the rule's names.
- `direction`: `confirms`, `suggests`, `rules_out` or `amplifies`. `severity`: `low`, `moderate`, `high` or `critical`. `threshold_confidence`: `high`, `medium`, `low` or `none`. `context_sensitivity`: `global`, `regional` or `local`.
- `missing_variable` must be an id in the crop's `variables.json`.
- **The card never changes a status.** Only the rule's `decision.when` decides. A test checks that removing the card leaves the result the same.

A rule with a card adds an `evidence` block to each result:

```json
"evidence": {
  "card": "rice__heat__anthesis_sterility__001",
  "signals": [ { "signal_id": "sig_01", "direction": "confirms", "severity": "high", "threshold_confidence": "medium", "binding": "hot_morning_share", "value": 0.47, "active": true } ],
  "summary": { "confirms": 1, "suggests": 0, "rules_out": 0, "amplifies": 0, "unknown": 0 },
  "confounders": ["…"],
  "questions": []
}
```

`active` is `true`, `false` or `null` (unknown). `questions` holds the card's questions for variables that are missing on this row. `/api/rules` returns the whole card as `card`, and fills `evidence` and `caveats` from it, so the `/score` rule panel shows it with no HTML change.

**What we did not copy from the similar project:** expressions as Python strings run through `eval`, and an LLM reasoning over the results. Ours are JSON expressions and a fixed decision, so the same input always gives the same answer.

## A filter with its own dataset: `heat_at_anthesis`

Daily and weekly ERA5 hold only the day's maximum, which comes around 13:00. Flowers open at about 10:10 and close at about 11:25 IST (medians, Deb's data), so this filter reads a separate dataset of the temperature in those hours.

1. **Export** per district and day, seven readings from 07:30 to 13:30 IST (ERA5-Land hourly is instantaneous at the UTC hour, so :30 in IST):
   `python -m tools.era5.export_morning --year 2024`, then `--check`, then `--year 2024 --download`. Output: `era5/morning_soi/ERA5_morning_{year}.csv`.
2. **Build** the highest reading in the window across the flowering dates:
   `python -m tools.era5.build_anthesis --years 2021 2022 2023 2024 2025`. Output: `era5/anthesis_soi/anthesis_{year}_{duration}_{crop}_on{offset}.csv`, plus `manifest.json` recording the window. Pass `--window t_0830 t_0930 t_1030` for a different one; no new export is needed.
3. **JSON only from here:** `sources/era5_anthesis.json` (loader `csv_vector`), two signals, `definitions/heat_at_anthesis.json` and the evidence card.

No morning data gives `not_applicable`; the filter does not fall back to the daily maximum, so a result never silently changes meaning. The daily value appears only as card signal `sig_02`, for context.

## Checking a signal on real data

```
python -m tools.rules.audit --crop rice_short_kharif
python -m tools.rules.audit --crop rice_medium_kharif --signal pre_flowering_dry_share --out era5/rule_audit/medium.json
```

Runs every location signal over every district for the target window and prints:

- per variable: coverage (share of rows with a value) and row-level percentiles —
  the "driest fifth" cut-off of the dryness rule is the p20 line of
  `pre_flowering_rainfall_mm`;
- per signal: districts measured / unknown and the spread of its value. A signal
  that gives the same value everywhere is marked — it cannot separate districts.

Run it before trusting a threshold. No MongoDB or Earth Engine needed.

## API

`crop` is a crop config id (`rice_short_kharif`). With it, each listing is that crop's catalogue; without it, every crop's, with what is in `common/` listed once. Every item carries `scope`: `"common"` or its crop.

- `GET /score/api/rules[?crop=…]` — rules: id, scope, name, effect, confidence, `variety_inputs` (`sources`, `allowed`), `signals`, `requires`, evidence, caveats.
- `GET /score/api/signals[?crop=…]` — signals: what each needs, its arguments, which rules use it.
- `GET /score/api/variables[?crop=…]` — variables and the source that provides each.
- `GET /score/api/run?…&rules=id1,id2&trait=<path>:<value>&trait=…&rule_action=annotate|hide`
  - Without `rules`, the request and response are identical to plain scoring.
  - With `rules`: each row gains `rule_results` (`rule_id`, `status`, `reason`, `values`, `missing`, `inputs` with provenance, `signals`) and `rules_summary` (`excluded`, `flagged`, `score_factor`); the response gains a `rules` block (`applied`, `traits`, `status_counts`, `hidden`).
  - Only the rules of the request's crop can be applied; a rule id from another crop is unknown.
  - `trait` splits on the first `:`; unknown rule ids and malformed traits return 400.

## Tests

```
python -m unittest discover -s tools/rules -t . -v
```

- `test_engine.py` — operators, null propagation, `at_least`, rule validation, the shipped rules, fallback provenance, monotonicity (the set excluded for a *tolerant* variety ⊆ *moderate* ⊆ *sensitive*).
- `test_evidence.py` — evidence card validation and load-time links, `active` true/false/unknown, the card not changing a status, `heat_at_anthesis` on a synthetic dataset (no fallback to daily data, flags narrowing with tolerance), and `build_anthesis` choosing the right hours and dates.
- `test_filters.py` — the dry-spell, heat-and-drought, transplant-shock, rain-until-harvest, land-and-water-depth and fit filters, and the parked cold-nights filter, on synthetic data (flag, pass, not applicable, card context), and `build_establishment` choosing the right weeks.
- `test_signals.py` — attributes, signals, frames, catalogue cross-checks, crop scopes (two crops using the same ids independently, no silent override of `common/`), the table loaders (the morning-heat example), the solar source, source-vs-target rules, `optional` signals with `at_least`.

The move from inline rules to signals was checked against a snapshot of the
old engine: 24 scoring runs, 22,312 rule results, identical status, reason,
values and inputs.

## Known gaps

- **Only rice has rules.** The layout is ready for other crops, but none has a crop config, stage features or a `crops/<crop>/` folder yet.
- No real land-type/flood flag → the dryness rule has no flood term.
- The flowering-hours window comes from landrace observations, mostly at one Odisha farm.
- Only the flowering stage has `temp_max_C`; a rule about another stage's max temperature needs the column added to that stage in `tools/era5/crops/*.json` and the stage CSVs regenerated.
- Variety attributes arrive as `trait=` parameters from the browse page or the form. A dataset of traits keyed by variety name (e.g. flower opening times of landraces) has no loader yet.
- Thresholds/shares are judgement calls recorded in each rule's and signal's `caveats`; none has been reviewed by an agronomist.
- Rules apply to whichever climate the target-year window covers (default the last 5 available years, 2021–2025), not a forecast.
- The class-based design in `docs/rule_filter_class_design.html` was not adopted; rules stay JSON, and Python is written only for source loaders.
