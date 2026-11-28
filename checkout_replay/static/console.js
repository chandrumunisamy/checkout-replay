const byId = (id) => document.getElementById(id);
const initialStatus = "Choose a test to see the result.";
const demo = {
  "slow-catalog": {
    title: "Slow catalog",
    description: "Checkout waits on a slow product catalog. Try giving it more time, or try using a fresh cached copy.",
    actions: [["Try a longer timeout", "lookup"], ["Try the cache fallback", "rules"]],
  },
  "pool-leak": {
    title: "Connection leak",
    description: "Checkout runs out of database connections because completed requests keep them open.",
    actions: [["Test releasing connections", "rules"]],
  },
  "missing-traces": {
    title: "Missing evidence",
    description: "Checkout is timing out, but the dependency logs are missing. Check whether the system has enough evidence to propose a fix.",
    actions: [["Check what we know", "rules"]],
  },
};
const summaryMeasures = [
  ["Timed-out requests", "timeouts"],
  ["Failed or too slow", "outside_budget"],
];
const measures = [
  ["Requests", "requests"],
  ["HTTP 504s", "timeouts"],
  ["p95 latency", "p95_ms", " ms"],
  ["Outside budget", "outside_budget"],
];
const checkLabels = {
  fault_reproduced: "Fault reproduced",
  fault_recovered: "Checkout recovered within the budget",
  healthy_checkout: "Healthy checkout still passes",
  cache_miss_preserves_origin: "Cache misses still use the origin",
  sample_receipts_preserved: "Successful requests returned the expected sample receipt",
};
let active;
let pending;
let before;
let after;
let inspected = 1;
let modelEnabled = false;
const recorded = document.documentElement.dataset.demo === "recorded";
const apiBase = document.documentElement.dataset.apiBase || "";
let demoData;
let liveSandbox;

function make(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  return node;
}

async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    const detail = typeof data?.detail === "string" ? data.detail : "The service returned HTTP " + response.status + ".";
    throw new Error(detail);
  }
  return data;
}

function showError(message) {
  byId("error").textContent = message;
  byId("error").hidden = false;
}

function setStatus(text, state = "") {
  const notice = byId("run-status");
  notice.textContent = text;
  notice.dataset.state = state;
}

function summary(report) {
  return report.timeouts + " HTTP 504 · p95 " + report.p95_ms + " ms";
}

function updateInspector(index) {
  inspected = index;
  const input = byId("request-index");
  input.value = String(index);
  const read = (report) => {
    const sample = report?.request_samples[index - 1];
    return sample ? sample.elapsed_ms + " ms (HTTP " + sample.http_status + ")" : "—";
  };
  byId("request-reading").textContent =
    "Request " + index + " · Faulty " + read(before) + " · Candidate " + read(after);
  for (const bar of document.querySelectorAll(".bar")) {
    bar.classList.toggle("selected", Number(bar.dataset.request) === index);
  }
}

function chart(label, report, emptyMessage) {
  const panel = make("div", undefined, "plot");
  const header = make("div", undefined, "plot-title");
  header.append(make("h3", label));
  if (report) header.append(make("p", summary(report)));
  panel.append(header);
  const body = make("div", undefined, "plot-body");
  if (!report) {
    body.append(make("p", emptyMessage, "waiting"));
    panel.append(body);
    return panel;
  }
  const axis = make("div", undefined, "axis");
  const graph = make("div", undefined, "graph");
  graph.style.gridTemplateColumns = "repeat(" + report.requests + ", minmax(0, 1fr))";
  graph.setAttribute("role", "img");
  graph.setAttribute("aria-label",
    label + " request timing chart. " + summary(report) + ". " +
    report.outside_budget + " of " + report.requests + " outside the budget.");
  const scale = Math.max(200, Math.ceil(
    Math.max(...before.request_samples.map((r) => r.elapsed_ms),
      ...(after?.request_samples ?? []).map((r) => r.elapsed_ms)) / 50) * 50);
  for (const value of [0, report.budget_ms, scale]) {
    const limit = value === report.budget_ms;
    const tick = make("span", String(value) + (value ? " ms" : ""), "tick" + (limit ? " budget" : ""));
    const line = make("span", undefined, "gridline" + (limit ? " budget" : ""));
    tick.style.bottom = line.style.bottom = (100 * value / scale) + "%";
    axis.append(tick);
    graph.append(line);
  }
  report.request_samples.forEach((sample, i) => {
    const outcome = sample.http_status === 504 ? "timeout" :
      sample.elapsed_ms > report.budget_ms ? "late" : "ok";
    const bar = make("span", undefined, "bar " + outcome);
    bar.style.height = (100 * sample.elapsed_ms / scale) + "%";
    bar.title = "Request " + (i + 1) + " · " + sample.elapsed_ms + " ms · HTTP " + sample.http_status;
    bar.dataset.request = String(i + 1);
    bar.addEventListener("click", () => updateInspector(i + 1));
    graph.append(bar);
  });
  const horizontal = make("div", undefined, "x-axis");
  horizontal.append(make("span", "01"), make("span", "REQUEST ORDER"), make("span", String(report.requests)));
  body.append(axis, graph, horizontal);
  panel.append(body);
  return panel;
}

function drawCharts(emptyMessage = "Run verification to see candidate timings.") {
  byId("plot-description").textContent =
    before.requests + " requests · " + before.budget_ms + " ms budget · " +
    (liveSandbox ? "measured over HTTP" : "simulated clock");

  byId("before").replaceChildren(chart("Faulty configuration", before));
  byId("after").replaceChildren(chart("Candidate", after, emptyMessage));
  const index = byId("request-index");
  index.max = String(before.requests);
  updateInspector(Math.min(inspected, before.requests));
}

function drawEvidence(data) {
  byId("revision").textContent = "REV " + data.revision.slice(0, 8);
  byId("revision").title = data.revision;
  byId("observations").textContent =
    data.alert.symptom + " · " + data.observation.outside_budget + " of " +
    data.observation.requests + " requests outside budget";
  const rows = data.spans.map((span) => {
    const row = make("div", undefined, "trace");
    for (const item of [span.id, span.service, span.event.replaceAll("_", " "), span.duration_ms + " ms"]) {
      row.append(make("span", item));
    }
    return row;
  });
  byId("traces").replaceChildren(...(rows.length ? rows : [
    make("p", "No dependency spans were captured for this fixture.", "notice"),
  ]));
  byId("runbooks").replaceChildren(...data.runbooks.map((book) => {
    const details = make("details");
    details.append(make("summary", "Runbook · " + book.id), make("p", book.text));
    return details;
  }));
}

function drawActions(item) {
  const actions = liveSandbox ? [["Run live replay", "rules"]] : demo[item.id].actions;
  const buttons = (modelEnabled ? [...actions, ["Ask the model to propose a fix", "model"]] : actions)
    .map(([label, source], index) => {
      const button = make("button", label, index === 0 ? "action primary" : "action");
      button.type = "button";
      button.addEventListener("click", () => runTest(source));
      return button;
    });
  byId("actions").replaceChildren(...buttons);
}

async function choose(item, updateUrl = true) {
  if (pending) pending.abort();
  const controller = new AbortController();
  pending = controller;
  active = item.id;
  if (updateUrl) window.history.replaceState(null, "", "#" + active);
  for (const button of byId("case-list").children) {
    button.setAttribute("aria-current", button.dataset.case === active ? "true" : "false");
  }
  byId("loading").hidden = false;
  byId("incident").hidden = true;
  byId("error").hidden = true;
  for (const section of document.querySelectorAll(".technical")) section.open = false;
  byId("details-run").hidden = true;
  setStatus(initialStatus);
  try {
    const data = liveSandbox ? null : recorded ? demoData.evidence[item.id] :
      await request(apiBase + "/api/incidents/" + item.id, {signal: controller.signal});
    if (controller.signal.aborted) return;
    const copy = demo[item.id];
    byId("case-title").textContent = copy.title;
    byId("case-description").textContent = liveSandbox && item.id === "slow-catalog" ?
      "Checkout waits on a slow product catalog. The replay tests the repair selected from the dependency evidence." :
      copy.description;
    drawActions(item);
    if (data) drawEvidence(data);
    before = data?.observation;
    after = undefined;
    inspected = 1;
    byId("evidence").hidden = !data;
    const count = liveSandbox?.request_count ?? before.requests;
    const budget = liveSandbox?.budget_ms ?? before.budget_ms;
    byId("test-rule").textContent = "The same " + count +
      " requests run each time. A fix must keep every request within " + budget + " ms.";
    drawSummary();
    byId("incident").hidden = false;
  } catch (error) {
    if (!controller.signal.aborted) showError(error.message + " Select the fixture to retry.");
  } finally {
    if (!controller.signal.aborted) byId("loading").hidden = true;
  }
}

function drawSummary(emptyMessage) {
  byId("summary-table").replaceChildren(comparison({before, after}, summaryMeasures, "result-table"));
  byId("timings").hidden = !before;
  if (before) drawCharts(emptyMessage);
}

function comparison(report, rows = measures, className = "comparison") {
  const table = make("table", undefined, className);
  const header = table.createTHead().insertRow();
  for (const label of ["Measure", "Before", "After"]) {
    const cell = make("th", label);
    cell.scope = "col";
    header.append(cell);
  }
  const body = table.createTBody();
  for (const [label, key, unit = ""] of rows) {
    const row = body.insertRow();
    const title = make("th", label);
    title.scope = "row";
    row.append(title);
    row.insertCell().textContent = report.before ? report.before[key] + unit : "—";
    row.insertCell().textContent = report.after ? report.after[key] + unit : "—";
  }
  return table;
}

function exportRun(result) {
  const file = new Blob([JSON.stringify(result, null, 2) + "\n"], {type: "application/json"});
  const url = URL.createObjectURL(file);
  const link = make("a");
  link.href = url;
  link.download = "checkout-replay-" + result.incident.id + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function drawResult(result) {
  if (liveSandbox) {
    before = result.evidence.observation;
    drawEvidence(result.evidence);
    byId("evidence").hidden = false;
    byId("verifier").textContent = "Live HTTP sandbox · Run " + result.run_id.slice(0, 8);
  }
  const measured = result.attempts.filter((attempt) => attempt.verification).at(-1);
  after = measured?.verification.after;
  let verdict = result.reason;
  if (result.status === "verified") {
    verdict = "Fix passed. All requests met the time limit and the regression checks passed.";
  } else if (result.status === "escalated" && after?.outside_budget > 0) {
    verdict = "Fix rejected. " + after.outside_budget + " of " + after.requests +
      " requests still failed or took too long.";
  } else if (result.status === "escalated" && result.reason.includes("no dependency spans")) {
    verdict = "No fix proposed. The dependency evidence is missing.";
  } else if (result.status === "blocked") {
    verdict = "Test blocked. " + result.reason;
  }
  setStatus(verdict, result.status);
  drawSummary("No candidate timings were recorded.");
  const blocks = result.attempts.map((attempt, index) => {
    const block = make("div", undefined, "result-block");
    block.append(make("h4", "Attempt " + (index + 1)));
    if (attempt.proposal) block.append(make("p", attempt.proposal.reason));
    if (attempt.rejection) block.append(make("p", attempt.rejection, "notice error"));
    if (attempt.verification) {
      block.append(comparison(attempt.verification));
      const checks = make("ul", undefined, "checks");
      for (const [key, passed] of Object.entries(attempt.verification.checks)) {
        checks.append(make("li", (passed ? "Passed · " : "Failed · ") + checkLabels[key]));
      }
      block.append(checks);
    }
    if (attempt.diff) {
      const details = make("details");
      details.open = result.status === "verified" && result.handoff.diff === attempt.diff;
      details.append(make("summary", "Configuration diff"), make("pre", attempt.diff));
      block.append(details);
    }
    if (attempt.provider) {
      const call = attempt.provider;
      const usage = call.input_tokens == null ? "usage unavailable" :
        call.input_tokens + " input / " + (call.output_tokens ?? "unknown") + " output tokens";
      block.append(make("p", call.model + " · " + call.latency_ms + " ms · " + usage, "secondary"));
    }
    return block;
  });
  const download = make("button", "Download run JSON", "export");
  download.type = "button";
  download.addEventListener("click", () => exportRun(result));
  byId("run-result").replaceChildren(...blocks, download);
  byId("details-run").hidden = false;
}

byId("request-index").addEventListener("input", (event) => updateInspector(Number(event.target.value)));

async function runTest(source) {
  if (pending) pending.abort();
  const controller = new AbortController();
  pending = controller;
  const buttons = [...byId("actions").querySelectorAll("button")];
  for (const button of buttons) button.disabled = true;
  byId("error").hidden = true;
  byId("details-run").hidden = true;
  if (liveSandbox) {
    before = undefined;
    byId("evidence").hidden = true;
  }
  after = undefined;
  drawSummary(recorded ? "Opening the recorded run…" : "Recording candidate timings…");
  setStatus(recorded ? "Opening the recorded run…" :
    liveSandbox ? "Sending test requests to the sandbox…" : "Testing the change…");
  try {
    const result = recorded ? demoData.runs[active + "/" + source] :
      await request(apiBase + "/api/incidents/" + active + "/replay?source=" + encodeURIComponent(source),
      {method: "POST", signal: controller.signal, headers: {"X-Checkout-Replay-Request": "console"}});
    if (!controller.signal.aborted) {
      drawResult(result);
      byId("result-title").focus({preventScroll: true});
    }
  } catch (error) {
    if (!controller.signal.aborted) {
      drawSummary("No candidate timings were recorded.");
      setStatus("Could not complete verification. " + error.message, "blocked");
    }
  } finally {
    if (!controller.signal.aborted) {
      for (const button of buttons) button.disabled = false;
    }
  }
}

async function start() {
  try {
    if (recorded) {
      byId("intro-copy").textContent =
        "Explore recorded checkout replays. Run the HTTP sandbox locally to generate fresh results.";
      byId("data-note").textContent = "Public demo · Recorded replays of sample data. Live HTTP replay runs locally.";
      demoData = await request("./assets/demo.json");
    }
    const available = recorded ? demoData : await request(apiBase + "/api/incidents");
    modelEnabled = !recorded && available.model_enabled;
    if (available.verifier === "http-sandbox") {
      liveSandbox = available;
      byId("intro-copy").textContent =
        "Run checkout test traffic against a sandbox. The rules choose a fix, and the replay checks whether it worked.";
      byId("data-note").textContent = "Live HTTP sandbox · Rules only · Synthetic checkout requests and receipts.";
    }
    byId("verifier").textContent = recorded ? "Recorded run from the local verifier" :
      available.verifier === "docker" ? "Isolated worker" : "Local verifier";
    const ordered = Object.keys(demo).map((id) => available.incidents.find((item) => item.id === id));
    for (const item of ordered) {
      const button = make("button", demo[item.id].title, "case");
      button.type = "button";
      button.dataset.case = item.id;
      button.addEventListener("click", () => choose(item));
      byId("case-list").append(button);
    }
    const selected = available.incidents.find((item) => "#" + item.id === location.hash);
    const first = ordered[0];
    await choose(selected || first, Boolean(selected) || !location.hash);
  } catch (error) {
    showError(error.message + " Reload to retry.");
    byId("loading").hidden = true;
  }
}

start();
