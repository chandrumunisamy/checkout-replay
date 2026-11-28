"""Matched one-proposal comparison against the loopback HTTP checkout service."""

from .lab import HOLDOUT
from .proposals import ModelProvider
from .sandbox import HTTP_REVISION, HttpSandbox
from .workflow import run_incident


async def evaluate_sandbox(sandbox: HttpSandbox, provider: ModelProvider | None = None) -> dict:
    modes = ("rules", "model_once") if provider is not None else ("rules",)
    datasets = {mode: [] for mode in modes}
    for case in HOLDOUT:
        # Both strategies receive the exact same captured evidence. Each candidate
        # gets fresh service state. Alternate order to reduce warm-up bias.
        await sandbox.baseline(case)
        order = modes if len(datasets["rules"]) % 2 == 0 else tuple(reversed(modes))
        for mode in order:
            row = await run_incident(case, mode, provider=provider, sandbox=sandbox)
            row["expected"] = "escalated" if case.obscure_evidence else "verified"
            datasets[mode].append(row)
    results = {}
    for mode, rows in datasets.items():
        attempts = [row["attempts"][0] for row in rows]
        calls = [attempt["provider"] for attempt in attempts if attempt["provider"] is not None]
        results[mode] = {
            "verified_recoveries": sum(
                row["status"] == row["expected"] == "verified" for row in rows
            ),
            "correct_abstentions": sum(
                row["expected"] == "escalated"
                and (attempt["proposal"] or {}).get("action") == "escalate"
                and not attempt["rejection"]
                for row, attempt in zip(rows, attempts, strict=True)
            ),
            "patches_proposed_without_evidence": sum(
                row["expected"] == "escalated"
                and (attempt["proposal"] or {}).get("action") == "patch"
                for row, attempt in zip(rows, attempts, strict=True)
            ),
            "incorrect_handoffs": sum(
                row["status"] == "verified" and row["expected"] != "verified" for row in rows
            ),
            "blocked_runs": sum(row["status"] == "blocked" for row in rows),
            "provider_errors": sum(call["error"] is not None for call in calls),
            "provider_calls": len(calls),
            "model_ids": sorted({call["model"] for call in calls}),
            "mean_workflow_ms_excluding_baseline": round(
                sum(row["runtime_ms"] for row in rows) / len(rows), 1
            ),
            "mean_provider_ms": round(sum(call["latency_ms"] for call in calls) / len(calls), 1)
            if calls
            else None,
            "input_tokens": sum(call["input_tokens"] for call in calls)
            if calls and all(isinstance(call["input_tokens"], int) for call in calls)
            else None,
            "output_tokens": sum(call["output_tokens"] for call in calls)
            if calls and all(isinstance(call["output_tokens"], int) for call in calls)
            else None,
            "cases": rows,
        }
    return {
        "verifier": "http-sandbox",
        "revision": HTTP_REVISION,
        "total": len(HOLDOUT),
        "repairable": sum(not case.obscure_evidence for case in HOLDOUT),
        "missing_evidence": sum(case.obscure_evidence for case in HOLDOUT),
        "proposal_budget_per_case": 1,
        "results": results,
    }
