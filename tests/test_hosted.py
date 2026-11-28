import asyncio

import httpx

from checkout_replay.hosted import app
from checkout_replay.sandbox import REQUESTS


def test_public_replay_executes_on_each_click_and_only_accepts_samples():
    async def exercise():
        transport = httpx.ASGITransport(app=app)
        headers = {"X-Checkout-Replay-Request": "console"}
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            route = "/api/incidents/slow-catalog/replay"
            assert (await client.post(route)).status_code == 403
            assert (await client.post(route + "?source=model", headers=headers)).status_code == 400
            assert (
                await client.post(route, headers=headers, json={"sku": "other"})
            ).status_code == 400
            assert (
                await client.post("/api/incidents/unknown/replay", headers=headers)
            ).status_code == 404

            first_response = await client.post(route, headers=headers)
            second_response = await client.post(route, headers=headers)
            assert first_response.status_code == second_response.status_code == 200
            first, second = first_response.json(), second_response.json()
            assert first["run_id"] != second["run_id"]
            assert first["started_at"] < second["started_at"]
            for result in (first, second):
                assert result["status"] == "verified"
                assert result["source"] == "rules"
                assert result["evidence"]["observation"]["timeouts"] == REQUESTS
                comparison = result["attempts"][0]["verification"]
                assert comparison["after"]["timeouts"] == 0
                assert result["attempts"][0]["provider"] is None

            missing = await client.post("/api/incidents/missing-traces/replay", headers=headers)
            assert missing.status_code == 200
            result = missing.json()
            assert result["status"] == "escalated"
            assert result["handoff"] is None

    asyncio.run(exercise())
