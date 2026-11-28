"""Export the browser demo from runs of the Python verifier on bundled samples."""

import argparse
import asyncio
import json
import shutil
from pathlib import Path

from .evidence import evidence
from .lab import DEMO
from .workflow import run_incident


async def build(destination: Path) -> None:
    static = Path(__file__).with_name("static")
    assets = destination / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(static / "index.html", destination / "index.html")
    for asset in ("console.css", "console.js", "mark.svg"):
        shutil.copyfile(static / asset, assets / asset)

    inputs = {case.id: evidence(case) for case in DEMO}
    runs = {}
    for case in DEMO:
        sources = ("lookup", "rules") if case.id == "slow-catalog" else ("rules",)
        for source in sources:
            run = await run_incident(case, source, backend="local")
            # Host runtime is irrelevant to a recorded sample served from a static site.
            del run["runtime_ms"]
            runs[f"{case.id}/{source}"] = run

    demo = {
        "incidents": [{"id": case.id} for case in DEMO],
        "evidence": inputs,
        "runs": runs,
    }
    (assets / "demo.json").write_text(json.dumps(demo, separators=(",", ":")), encoding="utf-8")

    # Declared by the exported document, so a failed data request is a visible error.
    html = (destination / "index.html").read_text(encoding="utf-8")
    html = html.replace('<html lang="en">', '<html lang="en" data-demo="recorded">')
    html = html.replace(
        "</footer>",
        ' <a href="https://github.com/chandrumunisamy/checkout-replay'
        '#run-the-live-browser-demo-locally">Run the live sandbox locally</a></footer>',
    )
    capture = static.parents[1] / "benchmarks" / "http-sandbox.json"
    if capture.is_file():
        shutil.copyfile(capture, assets / "http-sandbox.json")
        html = html.replace(
            "</footer>",
            ' <a href="./assets/http-sandbox.json" download>'
            "Download the recorded HTTP sandbox benchmark</a></footer>",
        )
    (destination / "index.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    asyncio.run(build(parser.parse_args().destination))
