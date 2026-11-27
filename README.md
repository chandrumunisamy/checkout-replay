# Checkout Replay

A local incident-repair workbench for one instrumented checkout workload. Two faults present as HTTP 504s. A third fixture withholds dependency observations and requires escalation. The workbench shows what the workload observed, what change was proposed, and whether the same workload recovered after the change.

![Checkout Replay showing a timeout change rejected because every request missed the latency budget](assets/incident-replay.png)

## Run the workbench

Requires Python 3.12 and uv.

```sh
uv sync --locked
uv run uvicorn checkout_replay.api:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Start with **Slow catalog**.

1. Click **Try a longer timeout**. The 504 count drops to zero, but all 24 requests still miss the 80 ms limit. The verifier rejects the change.
2. Click **Try the cache fallback**. The same requests complete within the limit, and the regression checks pass.
3. Open **Missing evidence** and click **Check what we know**. The workflow has insufficient evidence to propose a fix.

The default view shows before-and-after counts and the verdict. Expand **Inspect individual requests** for the timing plots. Expand **See verification checks and export** for the diff and run JSON.

## Evaluate from the terminal

```sh
uv run python -m checkout_replay replay pool-leak --output run.json
uv run python -m checkout_replay eval --output evaluation.json
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

The offline eval runs 12 synthetic variants outside the demo set. It compares a service-and-alert lookup against rules that use the dependency spans. Variants include missing spans and an obsolete timeout recommendation kept outside the model context. The lookup and single-call baselines count the candidates that would reach review without the verification gate. The same replay scores their candidate quality. Provider failures and unavailable workers have their own counts.

| Offline strategy | Verified recoveries | Wrong candidates submitted for review | Correct escalations |
| --- | ---: | ---: | ---: |
| Alert lookup without verification | 0 | 12 | 0 |
| Evidence rules with verification | 8 | 0 | 4 |

These counts come from the bundled workload with the local verifier. For the lookup baseline, review is counterfactual. The workbench itself withholds failed candidates.

## Live proposals

Set `CHECKOUT_REPLAY_MODEL` and, as needed, `OPENAI_API_KEY` and `OPENAI_BASE_URL` (the base path ending in `/v1` or your provider's equivalent). The adapter uses OpenAI-compatible chat completions with JSON mode. Enable the live option in the console with `CHECKOUT_REPLAY_ENABLE_MODEL=1`. The CLI opts in explicitly.

```sh
uv run python -m checkout_replay replay slow-catalog --source model
uv run python -m checkout_replay eval --live --output live-evaluation.json
```

The full live evaluation uses one pass with a single-call baseline and one pass with at most two calls per incident in the verified workflow. Model requests contain only the built-in laboratory evidence. Token counts come from provider usage when available. Set both `CHECKOUT_REPLAY_INPUT_USD_PER_MTOK` and `CHECKOUT_REPLAY_OUTPUT_USD_PER_MTOK` to compute a cost estimate from those counts. Missing usage or rates stays unknown.

## Isolated verifier

```sh
docker build -t checkout-replay:local .
uv run python -m checkout_replay eval --verifier docker
```

Set `CHECKOUT_REPLAY_VERIFIER=docker` to use the worker from the console. The worker runs trusted workload code with no network, mounts, or passed credentials. It runs as a non-root user with a read-only filesystem, dropped capabilities and limits on CPU, memory, processes, and duration. If Docker or the image is unavailable, the run is blocked. The built-in local verifier executes the same trusted replay directly.

## How verification works

1. The deterministic clock executes 24 checkout requests. A fixed pool or catalog delay produces evidence with dependency span IDs.
2. A proposal chooses one allowlisted field in `checkout_replay/checkout.json` or escalates. The workflow validates its references, requires dependency evidence before patching, and generates a unified diff against the baseline.
3. The verifier measures the faulty and candidate configurations, checks the latency budget, reruns healthy checkout, and checks that cache misses still go to origin. The result binds the workload revision and canonical configuration digest.
4. The run hands off an artifact only after verification. The console is a loopback lab with no deploy integration or online approvals. The workbench accepts declarative configuration changes within the built-in fixture rather than arbitrary code execution.

Workload milliseconds are simulated. Provider and end-to-end runtime fields use the host clock. Results measure behavior on the bundled workload. They offer no estimate of production incident resolution rates.
