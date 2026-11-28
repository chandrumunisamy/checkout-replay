"""Run the same incident path from the terminal or evaluate all held-out fixtures."""

import argparse
import asyncio
import json
from pathlib import Path

from .evaluate import evaluate
from .lab import DEMO
from .proposals import ModelProvider, ModelSettings
from .sandbox import SandboxError, serve_sandbox
from .sandbox_eval import evaluate_sandbox
from .workflow import run_incident


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("replay", help="Replay a demonstration incident")
    demo.add_argument("incident", choices=[case.id for case in DEMO])
    demo.add_argument("--source", choices=["rules", "model", "lookup"], default="rules")
    benchmark = commands.add_parser("eval", help="Evaluate the held-out workload variants")
    benchmark.add_argument("--live", action="store_true", help="Include both live model modes")
    service = commands.add_parser(
        "sandbox-replay", help="Replay against a real loopback HTTP service"
    )
    service.add_argument("incident", choices=[case.id for case in DEMO])
    service.add_argument("--source", choices=["rules", "model", "lookup"], default="rules")
    http_eval = commands.add_parser("sandbox-eval", help="Compare proposals on the HTTP sandbox")
    http_eval.add_argument(
        "--live", action="store_true", help="Compare rules with one real model call per case"
    )
    for command in (service, http_eval):
        command.add_argument("--output", type=Path, help="Write a complete JSON report")
    for command in (demo, benchmark):
        command.add_argument("--verifier", choices=["local", "docker"], default="local")
        command.add_argument("--output", type=Path, help="Write a complete JSON report")
    args = parser.parse_args()
    try:
        provider = (
            ModelProvider(ModelSettings.from_env())
            if (getattr(args, "source", None) == "model" or getattr(args, "live", False))
            else None
        )
    except ValueError as exc:
        parser.error(str(exc))

    if args.command in ("sandbox-replay", "sandbox-eval"):
        try:
            result = asyncio.run(run_sandbox(args, provider))
        except (SandboxError, OSError, TimeoutError) as exc:
            parser.exit(1, f"Sandbox could not complete the run: {exc}\n")
        if args.command == "sandbox-eval":
            summary = summarize(result)
            failed = any(
                row["blocked_runs"] or row["provider_errors"] for row in result["results"].values()
            )
        else:
            summary = result
            failed = result["status"] == "blocked" or any(
                (attempt["provider"] or {}).get("error") for attempt in result["attempts"]
            )
    elif args.command == "replay":
        case = next(case for case in DEMO if case.id == args.incident)
        result = asyncio.run(run_incident(case, args.source, args.verifier, provider))
        summary = result
        failed = result["status"] == "blocked"
    else:
        result = asyncio.run(evaluate(args.verifier, provider))
        summary = summarize(result)
        failed = any(row["blocked"] for row in result["results"].values())
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    if failed:
        raise SystemExit(1)


def summarize(result: dict) -> dict:
    return {
        **result,
        "results": {
            mode: {key: value for key, value in row.items() if key != "cases"}
            for mode, row in result["results"].items()
        },
    }


async def run_sandbox(args, provider: ModelProvider | None) -> dict:
    async with serve_sandbox() as sandbox:
        if args.command == "sandbox-eval":
            return await evaluate_sandbox(sandbox, provider)
        case = next(case for case in DEMO if case.id == args.incident)
        return await run_incident(case, args.source, provider=provider, sandbox=sandbox)


if __name__ == "__main__":
    main()
