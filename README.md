# Checkout Replay

A local incident-repair workbench for one instrumented checkout workload. Two faults present as HTTP 504s. A third fixture withholds dependency observations and requires escalation. The workbench shows what the workload observed, what change was proposed, and whether the same workload recovered after the change.

![Checkout Replay showing a timeout change rejected because every request missed the latency budget](assets/incident-replay.png)

## Public demo

[Open Checkout Replay](https://chandrumunisamy.github.io/checkout-replay/) in a browser. The public demo needs no login or installation. **Run live replay** sends a request to the Python backend on Vercel. Each click starts a fresh HTTP sandbox, uses evidence rules to choose a fix or abstain, and returns measured timings and verification checks. The demo uses three bundled test incidents and synthetic receipts. The benchmark download is a separate recorded report.

## Run the live browser demo locally

```sh
uv sync --locked
uv run uvicorn app:app --host 127.0.0.1 --port 8770
```

Open http://127.0.0.1:8770 and click **Run live replay**. The browser asks the hosted API to run one of three bundled incidents. Each click generates a new run ID and starts a fresh loopback HTTP sandbox. The backend sends 12 sequential checkout POSTs for the fixed sample SKU, evaluates the observed dependency evidence with rules, and repeats that request batch after applying a candidate to a fresh sandbox. The verifier records HTTP status, elapsed time and synthetic receipts. It also tests healthy checkout and sends a cache-miss probe. The missing-evidence case stops after the baseline.

The hosted API selects all inputs server-side. It accepts a known fixture ID and rejects request bodies and other proposal sources. There are no payment integrations, customer records or visitor-supplied test traffic.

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

## Replay against a running checkout sandbox

The HTTP sandbox is a separate local execution path. It sends real HTTP requests over loopback, exercises a SQLite connection pool, and calls a sandbox catalog over HTTP. The checkout returns a synthetic receipt for a fixed SKU. It has no payment integration, customer data, production credentials, or production endpoint. Each baseline and candidate starts with a fresh pool and configuration.

```sh
uv sync --locked
uv run python -m checkout_replay sandbox-replay slow-catalog --source lookup --output rejected.json
uv run python -m checkout_replay sandbox-replay slow-catalog --source rules --output recovered.json
uv run python -m checkout_replay sandbox-eval --output http-rules.json
```

The HTTP suite measures wall time against a 110 ms per-request budget and runs 12 requests per candidate. It also checks the receipt, healthy checkout, and whether a cache miss still calls origin. The local simulation workbench uses a separate deterministic 24-request workload with an 80 ms simulated budget.

To compare the rules with a live model, set `CHECKOUT_REPLAY_MODEL`, `OPENAI_BASE_URL` and, for an authenticated server, `OPENAI_API_KEY`. Then run:

```sh
uv run python -m checkout_replay sandbox-eval --live --output http-comparison.json
```

Both strategies receive the same captured evidence and get one proposal per incident. The verifier applies the same checks to both and tests each candidate in fresh sandbox state. The report separates abstention, a proposed patch that lacks evidence, provider errors, and successful handoffs. The 12 cases cover variations of two known faults, including four with missing dependency evidence. This tests the model on a bounded incident family.

### Captured HTTP benchmark

This run used [Qwen2.5-1.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) with [llama.cpp b12823](https://github.com/ggml-org/llama.cpp/releases/tag/b12823) on a local CPU. Each row covers the same 12 incidents, including 8 repairable cases and 4 missing-evidence cases.

| Proposal source | Verified repairs (of 8) | Correct abstentions (of 4) | Patches proposed without evidence | Incorrect handoffs | Provider errors |
| --- | ---: | ---: | ---: | ---: | ---: |
| Evidence rules | 8 | 4 | 0 | 0 | 0 |
| Live Qwen2.5-1.5B-Instruct | 1 | 4 | 0 | 0 | 0 |

Model calls averaged 5.97 seconds on this machine. These timings reflect this runtime and hardware.
The rules already cover both fault families in the suite. This comparison cannot establish how either approach would handle an unfamiliar fault.

[Inspect the captured report](https://chandrumunisamy.github.io/checkout-replay/assets/http-sandbox.json) for per-incident evidence, decisions, measured HTTP results, and runtime metadata.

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

Set `CHECKOUT_REPLAY_MODEL` and, as needed, `OPENAI_API_KEY` and `OPENAI_BASE_URL` (the base path ending in `/v1` or your provider's equivalent). The adapter uses OpenAI-compatible chat completions with schema-constrained JSON output. Enable the live option in the console with `CHECKOUT_REPLAY_ENABLE_MODEL=1`. The CLI opts in explicitly.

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
