# Rice Variety Advisor (farmer app)

An independent app for a farmer. It answers one question: **"Which rice varieties suit my district?"**

It is separate from the `web_service/` portal. It shares only the Python code under `tools/` and the data folders `era5/`, `soil/` and `json/`.

## Run

```powershell
cd farmer_app/backend
python -m uvicorn main:app --port 8010
```

Then open http://localhost:8010. Use the `agri` conda environment, which has fastapi and uvicorn.

## What it does

1. **The page opens on a map of India.** The farmer either types a district in the search box ("Bathinda, Punjab") or zooms in and taps it. The map flies to the district and the list of varieties appears beside the map (below it on a phone). The app scores every kharif rice variety we can place, 614 of 1,849 registrations:
   - each variety's home districts (where it is registered as grown) are compared with the farmer's district;
   - weather: the same coverage method as District Scoring, latest 5 years;
   - soil: soft cosine over the 25 soil types;
   - each variety takes its best home district;
   - varieties registered for the farmer's own district come first.
2. **The weather checks run** for the farmer's district, using each variety's own traits. They can say Warning, No problem found, Not checked (variety detail missing) or Not relevant to your field. Checks never change the order.
3. **Once a district is picked, a small box asks one question at a time.** Each answer updates the list straight away and moves on to the next question. The farmer can skip or go back. After the last question the box folds into a "Your field" summary with "Change answers". The five questions:

| Question | What the answer does |
|---|---|
| How long can the rice stay in your field? (~90 / ~120 / ~150 days) | Hides varieties that take longer; shorter ones stay |
| Rainfed or irrigated? | "Rainfed" runs **Rain until harvest** for every variety (does rain last through its grain filling?) and warns on varieties registered for irrigated land (water fit). "Irrigated" switches those and the drought checks off |
| How deep does water stand in the rains? (upland / medium / low land / deep water) | **Land and water depth**: warns on short varieties where water stands deep (stem length recorded for 601 of 614) |
| Transplant or sow directly? | "Sow directly" switches off transplant shock |
| Sowing time against the monsoon? | Picks which sowing case's seasons the weather checks read |

Each question pairs a farmer answer with something every variety has: its duration or its plant height. Heat and drought tolerance are recorded for 32 or fewer of the 614 scored varieties, so those weather checks mostly say "not checked". Cold nights and the soil-fertility question were removed on 2026-11-24 for the same reason; their rules are parked in `tools/rules/parked/`.

Which checks an answer switches off (`farm_context`) or feeds (`farm`) is written in each rule file, not in this app.

4. **English and Hindi.** All page text is in one dictionary in `frontend/index.html`. Check names and sentences come from the rule files (`short_name_hi`, `plain_hi`). The number-carrying "details" lines stay in English. The Hindi is a first translation and should be checked by a Hindi speaker.

## Why most varieties are not scored

Of the 1,849 kharif rice registrations:

| Count | Why |
|---|---|
| 546 | no maturity or days to flowering, so no duration class |
| 659 | no home district |
| 30 | home district names could not be placed |

## API

| Endpoint | Returns |
|---|---|
| `GET /api/map` | simplified district and state outlines (1.3 MB, 0.36 MB gzipped), built by `backend/geo.py` from `geodata/SOI_district_india.geojson` into `backend/cache/map.json` on first use (delete that file to rebuild) |
| `GET /api/districts` | `{state: [district, ...]}` |
| `GET /api/rules` | the checks, with English and Hindi names |
| `GET /api/recommend?district=&water=&establishment=&sowing=&duration=` | ranked varieties with match %, best home district and checks |
| `GET /api/variety?key=&district=&…` | one variety: every home district, its known traits, and every check in full |

## Code

- `tools/advisor/varieties.py`: loads the records from `json/` (set `VARIETY_JSON_DIR` to change it) and resolves home districts.
- `tools/advisor/recommend.py`: scoring and checks.
- Tests: `python -m unittest discover -s tools/advisor -t .`, run from `agri-doc-parser/`.
