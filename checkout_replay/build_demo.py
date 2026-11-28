"""Export the browser demo from runs of the Python verifier on bundled samples."""

import argparse
import asyncio
import json
import os
import shutil
from hashlib import sha256
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from .evidence import evidence
from .lab import DEMO
from .workflow import run_incident


async def write_recorded_replays(assets: Path) -> None:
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


async def build(destination: Path, public_api: str = "") -> None:
    static = Path(__file__).with_name("static")
    assets = destination / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for asset in ("console.css", "console.js", "mark.svg"):
        shutil.copyfile(static / asset, assets / asset)

    html = (static / "index.html").read_text(encoding="utf-8")
    public_api = public_api.strip().rstrip("/")
    if public_api:
        origin = urlsplit(public_api)
        if (
            origin.scheme != "https"
            or not origin.hostname
            or origin.username
            or origin.path
            or origin.query
            or origin.fragment
        ):
            raise ValueError("CHECKOUT_REPLAY_PUBLIC_API must be an HTTPS origin.")
        html = html.replace(
            '<html lang="en">', f'<html lang="en" data-api-base="{escape(public_api)}">'
        )
        # A previously generated recording is not part of the live deliverable.
        (assets / "demo.json").unlink(missing_ok=True)
    else:
        await write_recorded_replays(assets)
        html = html.replace('<html lang="en">', '<html lang="en" data-demo="recorded">')
    version = sha256((static / "console.js").read_bytes()).hexdigest()[:12]
    html = html.replace("./assets/console.js", f"./assets/console.js?v={version}")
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
    asyncio.run(build(parser.parse_args().destination, os.getenv("CHECKOUT_REPLAY_PUBLIC_API", "")))
