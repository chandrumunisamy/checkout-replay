import asyncio

from checkout_replay.lab import DEMO
from checkout_replay.sandbox import HTTP_REVISION, RECEIPT, REQUESTS, serve_sandbox
from checkout_replay.workflow import run_incident


def test_replay_against_an_actual_loopback_service():
    async def exercise():
        async with serve_sandbox() as sandbox:
            assert sandbox.client.base_url.host == "127.0.0.1"

            pool = await run_incident(DEMO[0], sandbox=sandbox)
            verified = pool["attempts"][0]["verification"]
            assert pool["handoff"]["revision"] == HTTP_REVISION
            assert pool["status"] == "verified"
            assert verified["before"]["timeouts"] == REQUESTS - DEMO[0].capacity
            assert verified["after"]["timeouts"] == 0
            assert all(row["body"] == RECEIPT for row in verified["after"]["request_samples"])

            bad_fix = await run_incident(DEMO[1], "lookup", sandbox=sandbox)
            assert bad_fix["status"] == "escalated"
            assert bad_fix["handoff"] is None
            assert not bad_fix["attempts"][0]["verification"]["checks"]["fault_recovered"]
            recovered = await run_incident(DEMO[1], sandbox=sandbox)
            assert recovered["status"] == "verified"
            assert recovered["attempts"][0]["verification"]["checks"]["cache_miss_preserves_origin"]

            missing = await run_incident(DEMO[2], sandbox=sandbox)
            assert missing["evidence"]["spans"] == []
            samples = missing["evidence"]["observation"]["request_samples"]
            assert all(
                row["body"] == {"error": "checkout_timeout"}
                for row in samples
                if row["http_status"] == 504
            )
            assert missing["status"] == "escalated"
            assert missing["handoff"] is None
            assert sandbox.trials == {}

    asyncio.run(exercise())
