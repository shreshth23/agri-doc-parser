"""
VARTA-Seeds Portal — single entry point that mounts the three standalone
services (browseData, analyseData, districtScoring) under one FastAPI app.
Run:  uvicorn main:app --reload --port 8003
"""

import contextlib
import importlib.util
import os
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

HERE = Path(__file__).parent
WEB_SERVICE_DIR = HERE.parent
PORT = int(os.environ.get("PORT", 8003))


def _load_service_app(module_name: str, service_dir_name: str):
    """Each sibling service's entry point is literally named main.py, so a
    normal `import main` would clobber sys.modules['main'] the second time
    it runs. Loading each under its own module name keeps their globals
    (Mongo client, caches, etc.) isolated and lets all three coexist in one
    process."""
    path = WEB_SERVICE_DIR / service_dir_name / "main.py"
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module.app


browse_app  = _load_service_app("_svc_browse",  "browseData")
analyse_app = _load_service_app("_svc_analyse", "analyseData")
score_app   = _load_service_app("_svc_score",   "districtScoring")


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    # Mounting a sub-app does NOT automatically run its own lifespan (Mongo
    # connect/disconnect for browse_app/analyse_app) — drive each sub-app's
    # lifespan context manually so their startup/shutdown hooks still fire.
    async with contextlib.AsyncExitStack() as stack:
        for sub_app in (browse_app, analyse_app, score_app):
            await stack.enter_async_context(sub_app.router.lifespan_context(sub_app))
        yield


app = FastAPI(title="VARTA-Seeds Portal", version="1.0.0", lifespan=lifespan)

app.mount("/browse",  browse_app)
app.mount("/analyse", analyse_app)
app.mount("/score",   score_app)


@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(HERE / "index.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="localhost", port=PORT, reload=True)
