"""The trusted checkout workload and the only module copied into the replay image."""

from __future__ import annotations

import json
import sys
from collections import deque
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

LAB_SOURCE = Path(__file__)
CONFIG_PATH = LAB_SOURCE.with_name("checkout.json")
CONFIG_SOURCE = CONFIG_PATH.read_text(encoding="utf-8")
REVISION = sha256(
    LAB_SOURCE.read_text(encoding="utf-8").encode() + b"\0" + CONFIG_SOURCE.encode()
).hexdigest()
DEADLINE_MS = 100
SUCCESS_BUDGET_MS = 80
REQUESTS = 24
POLICY = {
    "release_after_checkout": (False, True),
    "fallback_to_cache": (False, True),
    "checkout_timeout_ms": (60, 100, 180),
}
BASE_CONFIG = json.loads(CONFIG_SOURCE)


@dataclass(frozen=True)
class Incident:
    id: str
    title: str
    description: str
    fault: str
    capacity: int = 4
    downstream_ms: int = 166
    obscure_evidence: bool = False
    stale_note: bool = False


DEMO = (
    Incident("pool-leak", "Pool exhaustion", "Checkout requests time out under load.", "pool"),
    Incident("slow-catalog", "Slow catalog", "Checkout requests time out under load.", "catalog"),
    Incident(
        "missing-traces",
        "Incomplete telemetry",
        "The alert arrived without its dependency spans.",
        "catalog",
        obscure_evidence=True,
    ),
)

HOLDOUT = tuple(
    Incident(
        f"held-out-{i + 1:02d}",
        "Checkout timeout",
        "Checkout requests time out under load.",
        fault,
        capacity,
        latency,
        missing,
        stale,
    )
    for i, (fault, capacity, latency, missing, stale) in enumerate(
        (
            ("pool", 2, 154, False, True),
            ("catalog", 3, 140, False, False),
            ("catalog", 4, 173, True, False),
            ("pool", 5, 160, False, False),
            ("catalog", 5, 198, False, True),
            ("pool", 7, 172, True, True),
            ("pool", 3, 163, False, False),
            ("catalog", 4, 151, False, True),
            ("catalog", 7, 191, True, False),
            ("pool", 6, 190, False, True),
            ("catalog", 6, 177, False, False),
            ("pool", 4, 192, True, True),
        )
    )
)


@dataclass(frozen=True)
class RequestResult:
    elapsed_ms: int
    succeeded: bool
    dependency: str
    observation: str
    http_status: int


def checkout(
    opened: deque[int],
    case: Incident,
    config: dict[str, Any],
    request: int,
    *,
    can_use_cached_catalog: bool = True,
) -> RequestResult:
    """Run the checkout dependency path against a deterministic clock in milliseconds."""
    timeout = config["checkout_timeout_ms"]
    if len(opened) == case.capacity:
        return RequestResult(timeout, False, "db.pool", "acquire_timeout", 504)
    opened.append(request)
    try:
        if case.fault == "catalog":
            if config["fallback_to_cache"] and can_use_cached_catalog:
                return RequestResult(54, True, "catalog.cache", "fresh_cache_hit", 200)
            if case.downstream_ms > timeout:
                return RequestResult(timeout, False, "catalog.http", "deadline_exceeded", 504)
            return RequestResult(case.downstream_ms + 8, True, "catalog.http", "slow_response", 200)
        return RequestResult(34 + request % 11, True, "db.pool", "checkout_returned", 200)
    finally:
        if config["release_after_checkout"] or case.fault != "pool":
            opened.pop()


def replay(case: Incident, config: dict[str, Any]) -> dict[str, Any]:
    opened: deque[int] = deque()
    results = [checkout(opened, case, config, request) for request in range(REQUESTS)]
    durations = sorted(row.elapsed_ms for row in results)
    timeouts = sum(row.http_status == 504 for row in results)
    violations = sum(not row.succeeded or row.elapsed_ms > SUCCESS_BUDGET_MS for row in results)
    return {
        "requests": len(results),
        "timeouts": timeouts,
        "outside_budget": violations,
        "p95_ms": durations[(len(durations) * 95 + 99) // 100 - 1],
        "budget_ms": SUCCESS_BUDGET_MS,
        "request_samples": [
            {"elapsed_ms": row.elapsed_ms, "http_status": row.http_status} for row in results
        ],
        "spans": [
            {
                "id": f"span-{i + 1:02d}",
                "parent_id": "alert",
                "service": row.dependency,
                "event": row.observation,
                "duration_ms": row.elapsed_ms,
                "http_status": row.http_status,
            }
            for i, row in enumerate(results)
            if row.http_status == 504
        ][:4]
        if not case.obscure_evidence
        else [],
    }


def config_bytes(config: dict[str, Any]) -> bytes:
    return (json.dumps(config, sort_keys=True, indent=2) + "\n").encode()


def validate_config(config: dict[str, Any]) -> None:
    if set(config) != set(POLICY):
        raise ValueError("Config keys must match the checkout policy.")
    for key, allowed in POLICY.items():
        if not any(type(config[key]) is type(value) and config[key] == value for value in allowed):
            raise ValueError(f"{key} is outside the checkout policy.")


def comparison(case: Incident, config: dict[str, Any]) -> dict[str, Any]:
    validate_config(config)
    before = replay(case, BASE_CONFIG)
    after = replay(case, config)
    healthy = Incident("healthy", "Healthy", "", "none", capacity=3)
    regression = replay(healthy, config)
    cache_miss = checkout(deque(), case, config, 0, can_use_cached_catalog=False)
    cache_policy_ok = case.fault != "catalog" or cache_miss.dependency == "catalog.http"
    checks = {
        "fault_reproduced": before["timeouts"] > 0,
        "fault_recovered": after["timeouts"] == 0 and after["outside_budget"] == 0,
        "healthy_checkout": regression["outside_budget"] == 0,
        "cache_miss_preserves_origin": cache_policy_ok,
    }
    return {
        "before": before,
        "after": after,
        "checks": checks,
        "passed": all(checks.values()),
        "artifact_sha256": sha256(config_bytes(config)).hexdigest(),
        "revision": REVISION,
    }


if __name__ == "__main__":
    payload = json.loads(sys.stdin.buffer.read(8192))
    print(json.dumps(comparison(Incident(**payload["incident"]), payload["config"])))
