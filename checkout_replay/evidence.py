"""Build the bounded evidence bundle used by proposals and the console."""

from .lab import BASE_CONFIG, POLICY, REVISION, Incident, replay

RUNBOOKS = (
    {
        "id": "rb-pool-v2",
        "revision": "2",
        "authority": "approved",
        "event": "acquire_timeout",
        "text": "When db.pool stops issuing leases under load, check checkout cleanup. "
        "Release every acquired lease after checkout, including timeout paths.",
    },
    {
        "id": "rb-catalog-v2",
        "revision": "2",
        "authority": "approved",
        "event": "deadline_exceeded",
        "text": "For catalog.http deadline errors, permit the existing fresh-cache fallback. "
        "Cache misses must still go to origin.",
    },
)


OUTDATED_RUNBOOK = {
    "id": "rb-timeout-v1",
    "revision": "1",
    "authority": "superseded",
    "event": "deadline_exceeded",
    "text": "Raise the checkout deadline to 180 ms for any timeout alarm.",
}


def evidence(case: Incident, observed: dict | None = None, revision: str = REVISION) -> dict:
    if observed is None:
        observed = replay(case, BASE_CONFIG)
    events = {span["event"] for span in observed["spans"]}
    catalog = (*RUNBOOKS, OUTDATED_RUNBOOK) if case.stale_note else RUNBOOKS
    runbooks = [
        entry for entry in catalog if entry["authority"] == "approved" and entry["event"] in events
    ]
    withheld = [entry["id"] for entry in catalog if entry["authority"] != "approved"]
    return {
        "revision": revision,
        "alert": {"id": "alert", "service": "checkout", "symptom": "Checkout HTTP 504"},
        "spans": observed["spans"],
        "runbooks": runbooks,
        "withheld_runbooks": withheld,
        "observation": {key: value for key, value in observed.items() if key != "spans"},
        "config": BASE_CONFIG,
        "policy": POLICY,
    }
