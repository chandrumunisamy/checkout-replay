"""The local workbench and its read-only incident fixtures."""

import os
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .evidence import evidence
from .lab import DEMO
from .proposals import ModelProvider, ModelSettings
from .workflow import run_incident

app = FastAPI(title="Checkout Replay", version="0.3.0", docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
static = Path(__file__).with_name("static")
app.mount("/assets", StaticFiles(directory=static), name="assets")
incidents = {case.id: case for case in DEMO}


def get_incident(incident_id: str):
    case = incidents.get(incident_id)
    if case is None:
        raise HTTPException(404, "Incident fixture was not found.")
    return case


def backend() -> str:
    return os.getenv("CHECKOUT_REPLAY_VERIFIER", "local")


def live_enabled() -> bool:
    return os.getenv("CHECKOUT_REPLAY_ENABLE_MODEL") == "1"


@app.get("/", include_in_schema=False)
@app.get("/console", include_in_schema=False)
async def console():
    return FileResponse(static / "index.html")


@app.get("/api/incidents")
async def list_incidents():
    return {
        "incidents": [{"id": c.id, "title": c.title, "description": c.description} for c in DEMO],
        "model_enabled": live_enabled(),
        "verifier": backend(),
    }


@app.get("/api/incidents/{incident_id}")
async def incident(incident_id: str):
    return evidence(get_incident(incident_id))


@app.post("/api/incidents/{incident_id}/replay")
async def replay_incident(
    incident_id: str,
    source: Literal["rules", "model", "lookup"] = "rules",
    x_checkout_replay_request: str | None = Header(default=None),
):
    case = get_incident(incident_id)
    provider = None
    if source == "model":
        if not live_enabled():
            raise HTTPException(409, "Live proposals are disabled on this server.")
        if x_checkout_replay_request != "console":
            raise HTTPException(403, "Live replay requires the console request header.")
        try:
            provider = ModelProvider(ModelSettings.from_env())
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from exc
    return await run_incident(case, source, backend(), provider)
