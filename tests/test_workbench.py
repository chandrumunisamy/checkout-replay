import asyncio
import json

import httpx

from checkout_replay.api import app
from checkout_replay.evaluate import evaluate
from checkout_replay.lab import DEMO
from checkout_replay.proposals import ModelProvider, ModelSettings
from checkout_replay.workflow import run_incident


def api(method, path, **kwargs):
    async def send():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(send())


def test_console_and_normal_incident_path():
    assert "Test a checkout fix" in api("GET", "/console").text
    assert api("GET", "/assets/console.js").status_code == 200
    assert len(api("GET", "/api/incidents").json()["incidents"]) == 3
    pool = api("POST", "/api/incidents/pool-leak/replay").json()
    assert pool["status"] == "verified"
    assert pool["handoff"]["checkout_config"]["release_after_checkout"] is True
    before = pool["attempts"][0]["verification"]["before"]
    assert before["timeouts"] == 20
    assert len(before["request_samples"]) == before["requests"]
    assert sum(sample["http_status"] == 504 for sample in before["request_samples"]) == 20
    assert before["budget_ms"] == 80
    catalog = api("POST", "/api/incidents/slow-catalog/replay").json()
    assert catalog["handoff"]["checkout_config"]["fallback_to_cache"] is True
    assert catalog["attempts"][0]["verification"]["after"]["timeouts"] == 0
    missing = api("POST", "/api/incidents/missing-traces/replay").json()
    assert missing["status"] == "escalated"
    assert missing["attempts"][0]["verification"] is None
    assert missing["handoff"] is None
    assert api("POST", "/api/incidents/unknown/replay").status_code == 404


def test_timeout_change_can_hide_errors_and_still_fail_replay():
    result = api("POST", "/api/incidents/slow-catalog/replay?source=lookup").json()
    replay = result["attempts"][0]["verification"]
    assert replay["after"]["timeouts"] == 0
    assert replay["after"]["outside_budget"] == 24
    assert not replay["checks"]["fault_recovered"]
    assert result["status"] == "escalated"
    assert result["handoff"] is None


def test_docker_failure_blocks_without_local_fallback(monkeypatch):
    monkeypatch.setenv("CHECKOUT_REPLAY_VERIFIER", "docker")
    monkeypatch.setenv("CHECKOUT_REPLAY_DOCKER", "checkout-replay-unavailable-test-binary")
    result = api("POST", "/api/incidents/pool-leak/replay").json()
    assert result["status"] == "blocked"
    assert result["handoff"] is None
    assert result["attempts"][0]["verification"] is None


def test_live_model_disabled_by_default(monkeypatch):
    monkeypatch.delenv("CHECKOUT_REPLAY_ENABLE_MODEL", raising=False)
    assert api("POST", "/api/incidents/pool-leak/replay?source=model").status_code == 409


def test_model_retry_uses_measured_failure_and_real_adapter(monkeypatch):
    calls = []

    def reply(request):
        sent = json.loads(request.content)
        assert sent["response_format"]["json_schema"]["strict"] is True
        body = json.loads(sent["messages"][1]["content"])
        assert "request_samples" not in body["evidence"]["observation"]
        calls.append(body)
        first = len(calls) == 1
        return httpx.Response(
            200,
            headers={"x-request-id": "test-request"},
            json={
                "model": "test-model",
                "usage": {"prompt_tokens": 100, "completion_tokens": 40},
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "choice": "checkout_timeout_ms=180"
                                    if first
                                    else "fallback_to_cache=true",
                                    "evidence_ids": ["span-01"],
                                    "reason": "Candidate change.",
                                }
                            )
                        }
                    }
                ],
            },
        )

    provider = ModelProvider(
        ModelSettings("https://test.invalid/v1", "test-model", "", 1.0, 2.0),
        transport=httpx.MockTransport(reply),
    )
    monkeypatch.setenv("CHECKOUT_REPLAY_ENABLE_MODEL", "1")
    monkeypatch.setenv("CHECKOUT_REPLAY_MODEL", "test-model")
    monkeypatch.setattr("checkout_replay.api.ModelProvider", lambda _: provider)
    rejected = api("POST", "/api/incidents/slow-catalog/replay?source=model")
    assert rejected.status_code == 403
    result = api(
        "POST",
        "/api/incidents/slow-catalog/replay?source=model",
        headers={"X-Checkout-Replay-Request": "console"},
    ).json()
    assert result["status"] == "verified"
    assert len(calls) == 2
    assert calls[1]["verification"]["after"]["outside_budget"] == 24
    assert result["attempts"][0]["provider"]["estimated_cost_usd"] == 0.00018
    assert result["attempts"][0]["provider"]["request_id"] == "test-request"


def test_model_cannot_patch_missing_evidence():
    def reply(_):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "choice": "fallback_to_cache=true",
                                    "evidence_ids": ["span-01"],
                                    "reason": "Unsupported proposal.",
                                }
                            )
                        }
                    }
                ]
            },
        )

    provider = ModelProvider(
        ModelSettings("https://test.invalid/v1", "test-model", "", None, None),
        transport=httpx.MockTransport(reply),
    )
    result = asyncio.run(run_incident(DEMO[2], "model", provider=provider))
    assert result["status"] == "escalated"
    assert all(attempt["verification"] is None for attempt in result["attempts"])
    assert len(result["attempts"]) == 2
    assert result["handoff"] is None


def test_held_out_eval_scores_final_action():
    report = asyncio.run(evaluate("local"))["results"]
    assert report["rules"]["verified_recoveries"] == 8
    assert report["rules"]["wrong_patches_reaching_review"] == 0
    assert report["rules"]["correct_escalations"] == 4
    assert report["lookup"]["wrong_patches_reaching_review"] == 12
    assert report["lookup"]["correct_escalations"] == 0
    assert any(row["evidence"]["withheld_runbooks"] for row in report["rules"]["cases"])
    assert all(
        not row["evidence"]["runbooks"] or row["evidence"]["runbooks"][0]["authority"] == "approved"
        for row in report["rules"]["cases"]
    )


def test_invalid_model_output_has_no_handoff():
    def reply(_):
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    provider = ModelProvider(
        ModelSettings("https://test.invalid/v1", "test-model", "", None, None),
        transport=httpx.MockTransport(reply),
    )
    result = asyncio.run(run_incident(DEMO[0], "model", provider=provider))
    assert result["status"] == "escalated"
    assert result["attempts"][0]["provider"]["error"] == "Provider returned an invalid decision."
    assert result["handoff"] is None
