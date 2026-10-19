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

Each of the four JSON folders exists per **scope**: once under `common/` and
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
    sources/      era5_stage.json  solar.json
    attributes/   heat_class.json  drought_class.json  photoperiod_sensitivity.json
    signals/      drought_not_tolerant.json
    definitions/  (none yet)
  crops/
    rice/                                        applies to rice only
      sources/      derived.json
      attributes/   stem_class.json
      signals/      flowering_tmax_exceed_share.json  flowering_tmax_peak.json
                    pre_flowering_dry_share.json  pre_flowering_rain_mean.json
                    panicle_init_day_length_h.json  flowering_sunrise_ist_h.json
                    stem_is_tall.json
      definitions/  heat_at_flowering.json  pre_flowering_dryness.json
                    photoperiod_day_length_shift.json
```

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
| A new rule | One file in `definitions/` |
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

## Shipped rules (all under `crops/rice/`)

| id | effect | needs | fires when |
|---|---|---|---|
| `heat_at_flowering` | exclude | `heat_class` | flowering-window max temperature exceeds the class threshold in ≥ 40% of the district's recent year × onset-offset cases |
| `pre_flowering_dryness` | flag | `stem_class` Long/Very long **and** `drought_class` moderate/sensitive | pre-flowering rainfall (s3+s4) is in the driest fifth of India in ≥ 40% of cases |
| `photoperiod_day_length_shift` | flag, **off by default** | `photoperiod_sensitivity` = sensitive (typed in) | day length at panicle initiation differs between the source and the target district by more than 0.5 h |

**Read the caveats in each JSON before quoting results — the numbers are calibration, not established fact:**
- Class → Tmax (33 / 36 / 39 °C for sensitive / moderate / tolerant) are mid-bands of Satake & Yoshida 1978 (32–34 / 35–37 / 38–40 °C), known to us only secondhand via Deb et al. 2024. **PPV&FRA defines no temperature meaning** for sensitive/moderate/tolerant (its rice DUS guideline has no heat-tolerance characteristic; the labels in our data are applicant-reported).
- `heat_class` falls back to the generic `tolerance_temperature`, which can mean *cold* — the result's `inputs.heat_class.from` records which field was used.
- Data coverage (2,071 rice records): `tolerance_heat` 43 (2.1%), `tolerance_temperature` 287 (14%), `tolerance_drought` 35 (1.7%), DUS stem length ~1,940 (94%). So most varieties will show the heat rule as `not_applicable`, and the dryness rule almost always.
- The heat rule is strict: with Karimnagar/2022 as source, a heat-*sensitive* variety excludes 284 of 572 districts, *moderate* 24, *tolerant* 2.
- The dryness rule omits the paper's "flip for flood-prone targets" (we store no land-type flag), so it only runs in the conservative dry direction and only flags.
- `photoperiod_day_length_shift` is a **demonstration** of a second data source and a source-vs-target comparison. Its 0.5 h threshold is a placeholder, not a published value, and the trait is not extracted from the passport.

## 1. Sources (`sources/*.json`)

A source declares one dataset. Every variable has a **grain**:

- `vector` — one value per (district, year, onset offset). ERA5 stage features are this; so is anything tied to a growth-stage window.
- `district` — one static value per district.

```json
{
  "id": "era5_hourly_morning",
  "loader": "csv_vector",
  "grain": "vector", "kind": "climate",
  "path": "era5/hourly_stage/morning_{year}_{duration}_{crop}_on{offset}.csv",
  "key": "ADM2_CODE",
  "provides": { "s5_morning_temp_max_C": { "unit": "C", "description": "…" } }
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

Shipped: `era5_stage` and `solar` (`sN_day_length_h`, `sN_sunrise_ist_h` for every stage) in `common/`, because both take their stages from whichever crop config is being scored; `derived` (`pre_flowering_rainfall_mm` = s3 + s4 rainfall) in `crops/rice/`, because "s3 + s4 is the pre-flowering window" is a statement about rice.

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

Shipped: `heat_class`, `drought_class`, `photoperiod_sensitivity` in `common/`; `stem_class` in `crops/rice/` (it reads a rice DUS characteristic).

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

Shipped: seven in `crops/rice/` (the six that read stage variables, and `stem_is_tall`), one in `common/` (`drought_not_tolerant`).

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

## Worked example: "above 37 °C in the morning at anthesis"

ERA5 daily aggregates hold only the daily maximum, so this needs a second dataset.

1. **Build the data** (pipeline work, not done yet): export `ECMWF/ERA5_LAND/HOURLY`
   `temperature_2m` for 06:00–11:00 IST over each flowering window, reduced per
   district, to `era5/hourly_stage/morning_{year}_{duration}_{crop}_on{offset}.csv`
   with columns `ADM2_CODE`, `s5_morning_temp_max_C`. The window dates come from
   `monsoon_onset_week` and the crop config's stage days, exactly as the climate
   features and the `solar` source date them.
2. `crops/rice/sources/era5_hourly_morning.json` — the declaration shown in section 1.
3. `crops/rice/signals/flowering_morning_exceed_share.json` — the signal in section 3 with
   `s5_morning_temp_max_C` in place of `s5_temp_max_C`.
4. `crops/rice/definitions/morning_heat_at_anthesis.json`:

```json
{ "id": "morning_heat_at_anthesis", "name": "Warn: hot mornings at anthesis",
  "uses": [ { "signal": "flowering_morning_exceed_share", "as": "hot_share", "with": { "threshold_c": 37 } } ],
  "decision": { "when": { "ge": [{"var": "hot_share"}, 0.4] },
                "effect": { "type": "flag", "reason": "above 37C on {hot_share:.0%} of flowering mornings" } } }
```

Steps 2–4 are JSON only. Until step 1 exists the rule reports `not_applicable`.
`tools/rules/test_signals.py` (`TableSourceTests`) runs exactly this on a
synthetic CSV, so the path is proven without shipping a rule that cannot fire.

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
- `test_signals.py` — attributes, signals, frames, catalogue cross-checks, crop scopes (two crops using the same ids independently, no silent override of `common/`), the table loaders (the morning-heat example), the solar source, source-vs-target rules, `optional` signals with `at_least`.

The move from inline rules to signals was checked against a snapshot of the
old engine: 24 scoring runs, 22,312 rule results, identical status, reason,
values and inputs.

## Known gaps

- **Only rice has rules.** The layout is ready for other crops, but none has a crop config, stage features or a `crops/<crop>/` folder yet.
- Scoring still reads the GAUL-era stage features. District positions for the `solar` source come from one function (`loaders/solar.py: district_latlon`) so they can move to the SOI shapes when scoring does.
- No real land-type/flood flag → the dryness rule has no flood term.
- Only the flowering stage has `temp_max_C`; a rule about another stage's max temperature needs the column added to that stage in `tools/era5/crops/*.json` and the stage CSVs regenerated.
- Variety attributes arrive as `trait=` parameters from the browse page or the form. A dataset of traits keyed by variety name (e.g. flower opening times of landraces) has no loader yet.
- Thresholds/shares are judgement calls recorded in each rule's and signal's `caveats`; none has been reviewed by an agronomist.
- Rules apply to whichever climate the target-year window covers (default the last 5 available years, 2021–2025), not a forecast.
- The class-based design in `docs/rule_filter_class_design.html` was not adopted; rules stay JSON, and Python is written only for source loaders.
