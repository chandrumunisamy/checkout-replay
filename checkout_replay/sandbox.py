"""Wire-level checkout rehearsal on ephemeral loopback HTTP endpoints."""

import asyncio
import socket
import sqlite3
from contextlib import asynccontextmanager, nullcontext
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from .lab import BASE_CONFIG, REVISION, Incident, config_bytes, validate_config

BUDGET_MS = 110
REQUESTS = 12
SKU = "sample-item"
RECEIPT = {"sku": SKU, "quantity": 1, "total_cents": 1250, "currency": "USD", "sandbox": True}
HTTP_REVISION = sha256(
    REVISION.encode() + Path(__file__).read_text(encoding="utf-8").encode()
).hexdigest()


class SandboxError(RuntimeError):
    """An invalid or unavailable run, which cannot earn a verification verdict."""


class Trial:
    def __init__(self, case: Incident, config: dict):
        self.case = case
        self.config = config
        self.pool = asyncio.Queue[sqlite3.Connection](maxsize=case.capacity)
        self.connections = []
        for _ in range(case.capacity):
            db = sqlite3.connect(":memory:")
            db.execute("CREATE TABLE products (sku TEXT PRIMARY KEY, price INTEGER)")
            db.execute("INSERT INTO products VALUES (?, ?)", (SKU, RECEIPT["total_cents"]))
            self.connections.append(db)
            self.pool.put_nowait(db)
        self.origin_reads = 0

    def close(self):
        for db in self.connections:
            db.close()


class LoopbackServer(uvicorn.Server):
    def capture_signals(self):
        return nullcontext()


class HttpSandbox:
    """The workflow provisions isolated trials. All checkout probes use real HTTP."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.trials: dict[str, Trial] = {}
        self.observed: dict[Incident, dict] = {}
        self.app = FastAPI(openapi_url=None)
        self.app.post("/trial/{token}/checkout")(self.checkout)
        self.app.get("/trial/{token}/catalog")(self.catalog)

    def trial_for(self, token: str) -> Trial:
        trial = self.trials.get(token)
        if trial is None:
            raise HTTPException(404, "Unknown sandbox trial")
        return trial

    async def catalog(self, token: str):
        trial = self.trial_for(token)
        trial.origin_reads += 1
        delay = trial.case.downstream_ms if trial.case.fault == "catalog" else 0
        if delay:
            await asyncio.sleep(delay / 1000)
        return {"sku": SKU, "price": RECEIPT["total_cents"]}

    async def checkout(self, token: str, cache: bool = True):
        trial = self.trial_for(token)
        timeout = trial.config["checkout_timeout_ms"] / 1000
        try:
            db = await asyncio.wait_for(trial.pool.get(), timeout)
        except TimeoutError:
            return JSONResponse({"service": "db.pool", "event": "acquire_timeout"}, status_code=504)
        try:
            price = db.execute("SELECT price FROM products WHERE sku = ?", (SKU,)).fetchone()[0]
            if trial.config["fallback_to_cache"] and cache:
                item = {"sku": SKU, "price": price}
            else:
                try:
                    origin = await asyncio.wait_for(
                        self.client.get(f"/trial/{token}/catalog"), timeout
                    )
                    origin.raise_for_status()
                    item = origin.json()
                except TimeoutError:
                    return JSONResponse(
                        {"service": "catalog.http", "event": "deadline_exceeded"}, status_code=504
                    )
            return {**RECEIPT, "sku": item["sku"], "total_cents": item["price"]}
        finally:
            if trial.case.fault != "pool" or trial.config["release_after_checkout"]:
                trial.pool.put_nowait(db)

    @asynccontextmanager
    async def trial(self, case: Incident, config: dict):
        validate_config(config)
        token = uuid4().hex
        trial = Trial(case, config)
        self.trials[token] = trial
        try:
            yield token, trial
        finally:
            self.trials.pop(token)
            trial.close()

    async def probe(self, token: str, *, cache: bool = True) -> dict:
        started = perf_counter()
        try:
            response = await self.client.post(f"/trial/{token}/checkout", params={"cache": cache})
            body = response.json()
            if response.status_code not in (200, 504) or not isinstance(body, dict):
                raise SandboxError(f"Unexpected sandbox response, HTTP {response.status_code}.")
        except (httpx.RequestError, ValueError) as exc:
            raise SandboxError("The sandbox could not complete an HTTP request.") from exc
        return {
            "elapsed_ms": round((perf_counter() - started) * 1000, 3),
            "http_status": response.status_code,
            "body": body,
        }

    async def replay(self, case: Incident, config: dict) -> dict:
        async with self.trial(case, config) as (token, _trial):
            rows = [await self.probe(token) for _ in range(REQUESTS)]
        spans = [
            {
                "id": f"span-{i:02d}",
                "parent_id": "alert",
                **row["body"],
                "http_status": 504,
                "duration_ms": row["elapsed_ms"],
            }
            for i, row in enumerate(rows, 1)
            if row["http_status"] == 504
        ]
        durations = sorted(row["elapsed_ms"] for row in rows)
        if case.obscure_evidence:
            for row in rows:
                if row["http_status"] == 504:
                    row["body"] = {"error": "checkout_timeout"}
        return {
            "requests": len(rows),
            "timeouts": len(spans),
            "outside_budget": sum(
                row["http_status"] != 200 or row["elapsed_ms"] > BUDGET_MS for row in rows
            ),
            "p95_ms": durations[(len(rows) * 95 + 99) // 100 - 1],
            "budget_ms": BUDGET_MS,
            "request_samples": rows,
            "spans": [] if case.obscure_evidence else spans[:4],
        }

    async def baseline(self, case: Incident) -> dict:
        if case not in self.observed:
            self.observed[case] = await self.replay(case, BASE_CONFIG)
        return self.observed[case]

    async def verify(self, case: Incident, config: dict) -> dict:
        before = await self.baseline(case)
        after = await self.replay(case, config)
        healthy = Incident("healthy-http", "Normal checkout", "", "none", capacity=3)
        regression = await self.replay(healthy, config)
        async with self.trial(healthy, config) as (token, trial):
            miss = await self.probe(token, cache=False)
            used_origin = trial.origin_reads == 1
        checks = {
            "fault_reproduced": before["timeouts"] > 0,
            "fault_recovered": after["timeouts"] == 0 and after["outside_budget"] == 0,
            "healthy_checkout": regression["outside_budget"] == 0,
            "cache_miss_preserves_origin": used_origin and miss["body"] == RECEIPT,
            "sample_receipts_preserved": all(
                row["body"] == RECEIPT for row in after["request_samples"]
            ),
        }
        return {
            "before": before,
            "after": after,
            "checks": checks,
            "passed": all(checks.values()),
            "artifact_sha256": sha256(config_bytes(config)).hexdigest(),
            "revision": HTTP_REVISION,
        }


@asynccontextmanager
async def serve_sandbox():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", timeout=3, trust_env=False
        ) as client:
            sandbox = HttpSandbox(client)
            server = LoopbackServer(
                uvicorn.Config(sandbox.app, access_log=False, log_level="warning", lifespan="off")
            )
            task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(5):
                    while not server.started:
                        if task.done():
                            await task
                            raise SandboxError("Could not start the loopback checkout service.")
                        await asyncio.sleep(0.01)
                yield sandbox
            finally:
                server.should_exit = True
                await task
