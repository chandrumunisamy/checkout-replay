"""Run the same incident path from the terminal or evaluate all held-out fixtures."""

import argparse
import asyncio
import json
from pathlib import Path

from .evaluate import evaluate
from .lab import DEMO
from .proposals import ModelProvider, ModelSettings
from .workflow import run_incident


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("replay", help="Replay a demonstration incident")
    demo.add_argument("incident", choices=[case.id for case in DEMO])
    demo.add_argument("--source", choices=["rules", "model", "lookup"], default="rules")
    benchmark = commands.add_parser("eval", help="Evaluate the held-out workload variants")
    benchmark.add_argument("--live", action="store_true", help="Include both live model modes")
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

    if args.command == "replay":
        case = next(case for case in DEMO if case.id == args.incident)
        result = asyncio.run(run_incident(case, args.source, args.verifier, provider))
        summary = result
        failed = result["status"] == "blocked"
    else:
        result = asyncio.run(evaluate(args.verifier, provider))
        summary = {
            **result,
            "results": {
                mode: {key: value for key, value in row.items() if key != "cases"}
                for mode, row in result["results"].items()
            },
        }
        failed = any(row["blocked"] for row in result["results"].values())
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
