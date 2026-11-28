"""Public rules-only interface to the loopback checkout sandbox."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .lab import DEMO
from .sandbox import BUDGET_MS, REQUESTS, SandboxError, serve_sandbox
from .workflow import run_incident

app = FastAPI(title="Checkout Replay Sandbox", openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://chandrumunisamy.github.io"],
    allow_methods=["GET", "POST"],
    allow_headers=["X-Checkout-Replay-Request"],
)
static = Path(__file__).with_name("static")
app.mount("/assets", StaticFiles(directory=static), name="assets")
incidents = {case.id: case for case in DEMO}
capacity = asyncio.Semaphore(2)


@app.get("/")
@app.get("/console")
async def console():
    return FileResponse(static / "index.html")


@app.get("/api/incidents")
async def list_incidents():
    return {
        "incidents": [{"id": case.id} for case in DEMO],
        "verifier": "http-sandbox",
        "request_count": REQUESTS,
        "budget_ms": BUDGET_MS,
        "model_enabled": False,
    }


@app.post("/api/incidents/{incident_id}/replay")
async def replay(
    incident_id: str,
    request: Request,
    response: Response,
    source: str = "rules",
    x_checkout_replay_request: str | None = Header(default=None),
):
    case = incidents.get(incident_id)
    if case is None:
        raise HTTPException(404, "Unknown sample incident.")
    if source != "rules":
        raise HTTPException(400, "The public sandbox uses evidence rules.")
    if x_checkout_replay_request != "console":
        raise HTTPException(403, "Replay requests require the console header.")
    async for chunk in request.stream():
        if chunk:
            raise HTTPException(400, "The sandbox accepts bundled sample incidents only.")
    if capacity.locked():
        raise HTTPException(
            429, "The test sandbox is busy. Try again shortly.", headers={"Retry-After": "3"}
        )
    run_id = uuid4().hex
    started_at = datetime.now(UTC).isoformat()
    async with capacity:
        try:
            async with asyncio.timeout(8), serve_sandbox() as sandbox:
                result = await run_incident(case, sandbox=sandbox)
        except (SandboxError, OSError, TimeoutError) as exc:
            raise HTTPException(503, "The sandbox could not complete this run. Try again.") from exc
    response.headers["Cache-Control"] = "no-store"
    return {**result, "run_id": run_id, "started_at": started_at}
