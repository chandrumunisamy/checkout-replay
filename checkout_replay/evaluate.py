"""Score end-to-end actions on pinned, generated incident variants."""

from .lab import HOLDOUT, REVISION
from .workflow import run_incident


async def evaluate(backend: str, provider=None) -> dict:
    modes = ("lookup", "rules", "single", "model") if provider else ("lookup", "rules")
    results = {}
    for mode in modes:
        cases = []
        for case in HOLDOUT:
            result = await run_incident(case, mode, backend, provider)
            result["expected"] = "escalated" if case.obscure_evidence else "verified"
            cases.append(result)
        attempts = [attempt for row in cases for attempt in row["attempts"]]
        calls = [attempt["provider"] for attempt in attempts if attempt["provider"] is not None]
        cost = (
            sum(call["estimated_cost_usd"] for call in calls)
            if calls and all(call["estimated_cost_usd"] is not None for call in calls)
            else None
        )
        recoveries = sum(row["status"] == row["expected"] == "verified" for row in cases)
        wrong = sum(
            (row["status"] == "verified" and row["expected"] == "escalated")
            or (
                mode in ("lookup", "single")
                and row.get("baseline_would_review", False)
                and (row["status"] not in ("verified", "blocked") or row["expected"] == "escalated")
            )
            for row in cases
        )
        results[mode] = {
            "cases": cases,
            "total": len(cases),
            "verified_recoveries": recoveries,
            "wrong_patches_reaching_review": wrong,
            "correct_escalations": sum(
                row["status"] == row["expected"] == "escalated"
                and not row.get("baseline_would_review", False)
                and all(
                    attempt["provider"] is None or not attempt["provider"]["error"]
                    for attempt in row["attempts"]
                )
                for row in cases
            ),
            "blocked": sum(row["status"] == "blocked" for row in cases),
            "case_errors": sum(
                any(a["provider"] and a["provider"]["error"] for a in row["attempts"])
                for row in cases
            ),
            "review_coverage": sum(
                row["status"] == "verified" or row.get("baseline_would_review", False)
                for row in cases
            )
            / len(cases),
            "provider_calls": len(calls),
            "average_run_ms": round(sum(row["runtime_ms"] for row in cases) / len(cases), 3),
            "estimated_cost_per_verified_recovery_usd": cost / recoveries
            if cost is not None and recoveries
            else None,
        }
    return {"revision": REVISION, "verifier": backend, "results": results}
