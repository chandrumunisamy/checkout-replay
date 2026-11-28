"""Proposal policy, replay, and reviewer handoff."""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import subprocess
import uuid
from dataclasses import asdict
from hashlib import sha256
from time import perf_counter

from .evidence import evidence
from .lab import BASE_CONFIG, REVISION, Incident, comparison, config_bytes, validate_config
from .proposals import Escalate, ModelProvider, Patch, lookup_proposal, rules_proposal
from .sandbox import HTTP_REVISION, HttpSandbox, SandboxError


class ReplayUnavailable(RuntimeError):
    pass


def _docker_replay(case: Incident, config: dict) -> dict:
    name = f"checkout-replay-{uuid.uuid4().hex}"
    cmd = [
        os.getenv("CHECKOUT_REPLAY_DOCKER", "docker"),
        "run",
        "--rm",
        "-i",
        "--name",
        name,
        "--pull",
        "never",
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "32",
        "--memory",
        "96m",
        "--cpus",
        "0.5",
        "--user",
        "65534:65534",
        os.getenv("CHECKOUT_REPLAY_IMAGE", "checkout-replay:local"),
    ]
    try:
        child = subprocess.run(
            cmd,
            input=json.dumps({"incident": asdict(case), "config": config}),
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        return json.loads(child.stdout)
    except subprocess.TimeoutExpired as exc:
        try:
            subprocess.run([cmd[0], "rm", "-f", name], capture_output=True, timeout=5, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
        raise ReplayUnavailable("The isolated replay timed out.") from exc
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise ReplayUnavailable(
            "The isolated replay could not run. Check the Docker daemon and replay image."
        ) from exc


def verify(case: Incident, config: dict, backend: str) -> dict:
    validate_config(config)
    if backend == "local":
        return comparison(case, config)
    if backend != "docker":
        raise ReplayUnavailable("Unknown replay backend.")
    result = _docker_replay(case, config)
    if (
        not isinstance(result, dict)
        or result.get("revision") != REVISION
        or result.get("artifact_sha256") != sha256(config_bytes(config)).hexdigest()
        or type(result.get("passed")) is not bool
        or not all(key in result for key in ("before", "after", "checks"))
    ):
        raise ReplayUnavailable(
            "The replay image did not verify the expected artifact and revision."
        )
    return result


def validate_proposal(bundle: dict, proposal: Patch) -> dict:
    allowed_ids = {
        "alert",
        *[span["id"] for span in bundle["spans"]],
        *[entry["id"] for entry in bundle["runbooks"]],
    }
    if not set(proposal.evidence_ids).issubset(allowed_ids):
        raise ValueError("The proposal cites evidence outside this incident.")
    if not {span["id"] for span in bundle["spans"]}.intersection(proposal.evidence_ids):
        raise ValueError("A patch needs a dependency span from this incident.")
    candidate = {**BASE_CONFIG, proposal.key: proposal.value}
    validate_config(candidate)
    if config_bytes(candidate) == config_bytes(BASE_CONFIG):
        raise ValueError("The proposal makes no change.")
    return candidate


def patch_text(candidate: dict) -> str:
    return "".join(
        difflib.unified_diff(
            config_bytes(BASE_CONFIG).decode().splitlines(keepends=True),
            config_bytes(candidate).decode().splitlines(keepends=True),
            "a/checkout_replay/checkout.json",
            "b/checkout_replay/checkout.json",
        )
    )


async def run_incident(
    case: Incident,
    mode: str = "rules",
    backend: str = "local",
    provider: ModelProvider | None = None,
    *,
    sandbox: HttpSandbox | None = None,
) -> dict:
    started = perf_counter()
    if sandbox is not None:
        backend = "http-sandbox"
        bundle = evidence(case, await sandbox.baseline(case), HTTP_REVISION)
    else:
        bundle = evidence(case)
    result = {
        "incident": {"id": case.id, "title": case.title, "description": case.description},
        "evidence": bundle,
        "source": mode,
        "verifier": backend,
        "attempts": [],
        "status": "escalated",
        "reason": "No verified change was available.",
        "handoff": None,
    }
    feedback = None
    for _ in range(2 if mode == "model" else 1):
        call = None
        if mode in ("model", "single", "model_once"):
            if provider is None:
                raise ValueError("Model settings are required.")
            proposal, call = await provider.propose(bundle, feedback)
        elif mode == "lookup":
            proposal = lookup_proposal(bundle)
        else:
            proposal = rules_proposal(bundle)
        attempt = {
            "proposal": proposal.model_dump() if proposal else None,
            "provider": call,
            "verification": None,
            "rejection": None,
            "diff": None,
        }
        result["attempts"].append(attempt)
        if proposal is None:
            result["reason"] = call["error"]
            break
        if isinstance(proposal, Escalate):
            known = {
                "alert",
                *[span["id"] for span in bundle["spans"]],
                *[entry["id"] for entry in bundle["runbooks"]],
            }
            if set(proposal.evidence_ids) <= known:
                result["reason"] = proposal.reason
            else:
                result["reason"] = "The escalation cited evidence outside this incident."
                attempt["rejection"] = result["reason"]
            break
        if mode in ("lookup", "single"):
            # Baselines count proposals that would reach review without independent gating.
            result["baseline_would_review"] = True
        try:
            if mode == "lookup":
                candidate = {**BASE_CONFIG, proposal.key: proposal.value}
            else:
                candidate = validate_proposal(bundle, proposal)
            attempt["diff"] = patch_text(candidate)
            if sandbox is None:
                report = await asyncio.to_thread(verify, case, candidate, backend)
            else:
                report = await sandbox.verify(case, candidate)
        except ValueError as exc:
            attempt["rejection"] = str(exc)
            result["reason"] = str(exc)
            feedback = {"rejection": str(exc)}
            continue
        except (ReplayUnavailable, SandboxError) as exc:
            result.update(status="blocked", reason=str(exc))
            break
        attempt["verification"] = report
        if report["passed"]:
            result.update(
                status="verified",
                reason="The replay recovered and the regression checks passed.",
                handoff={
                    "diff": attempt["diff"],
                    "checkout_config": candidate,
                    "revision": report["revision"],
                    "artifact_sha256": report["artifact_sha256"],
                },
            )
            break
        result["reason"] = "The proposed change failed independent replay."
        feedback = {
            "checks": report["checks"],
            "after": {key: value for key, value in report["after"].items() if key != "spans"},
        }
    result["runtime_ms"] = round((perf_counter() - started) * 1000, 1)
    return result
