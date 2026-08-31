# VARTA-Seeds Portal

Single entry point that mounts the three standalone services in this
`web_service/` directory under one FastAPI app / one port, with a shared
nav bar for moving between them.

- `/browse/`  → browseData (PPVFRA Variety Browser)
- `/analyse/` → analyseData (VARTA-Seeds Data Analyser)
- `/score/`   → districtScoring (District Suitability Scoring)

Run:

```powershell
uvicorn main:app --reload --port 8003
```

Then open http://localhost:8003/

## How it works

`main.py` loads each sibling service's `main.py` via `importlib` (they're
all literally named `main.py`, so a normal `import main` would clobber the
previous one — each is loaded under its own module name instead) and pulls
out its `app` object. It then mounts all three as sub-applications, and
manually drives each sub-app's `lifespan` (Mongo connect/disconnect for
browseData/analyseData) inside its own lifespan, since `app.mount()` alone
does not propagate startup/shutdown events to mounted sub-apps.

`browseData` and `analyseData` read `MONGO_URI` from the environment same
as before — set it before starting the portal if you're not using the
local-Mongo default.

## Editing the underlying services

Each service's `index.html` now calls its API with relative paths
(`api/meta`, not `/api/meta`) so it works correctly both standalone
(`uvicorn main:app --port 800x` from its own folder) and mounted under the
portal at `/browse`, `/analyse`, `/score`. Keep new fetch calls relative if
you add more.
