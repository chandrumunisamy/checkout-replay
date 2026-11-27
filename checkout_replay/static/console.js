const byId = (id) => document.getElementById(id);
const initialStatus = "Choose a proposal source and run verification.";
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
};
let active;
let pending;
let before;
let after;
let inspected = 1;

function make(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  return node;
}

async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Request failed.");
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
    before.requests + " requests · " + before.budget_ms + " ms budget · simulated clock";
  const count = (report) => report ? report.outside_budget + " / " + report.requests : "—";
  byId("budget-before").textContent = count(before);
  byId("budget-after").textContent = count(after);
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
  byId("run-result").hidden = true;
  byId("run-empty").hidden = false;
  byId("run").disabled = false;
  byId("source").disabled = false;
  setStatus(initialStatus);
  try {
    const data = await request("/api/incidents/" + item.id, {signal: controller.signal});
    if (controller.signal.aborted) return;
    byId("case-id").textContent = item.id.toUpperCase();
    byId("case-title").textContent = item.title;
    byId("case-description").textContent = item.description;
    drawEvidence(data);
    before = data.observation;
    after = undefined;
    inspected = 1;
    drawCharts();
    byId("incident").hidden = false;
  } catch (error) {
    if (!controller.signal.aborted) showError(error.message + " Select the fixture to retry.");
  } finally {
    if (!controller.signal.aborted) byId("loading").hidden = true;
  }
}

function comparison(report) {
  const table = make("table", undefined, "comparison");
  const header = table.createTHead().insertRow();
  for (const label of ["Metric", "Faulty", "Candidate"]) {
    const cell = make("th", label);
    cell.scope = "col";
    header.append(cell);
  }
  const body = table.createTBody();
  for (const [label, key, unit = ""] of measures) {
    const row = body.insertRow();
    const title = make("th", label);
    title.scope = "row";
    row.append(title);
    row.insertCell().textContent = report.before[key] + unit;
    row.insertCell().textContent = report.after[key] + unit;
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
  const labels = {verified: "Verified for review", escalated: "Escalated", blocked: "Blocked"};
  setStatus(labels[result.status] + " · " + result.reason, result.status);
  const measured = result.attempts.filter((attempt) => attempt.verification).at(-1);
  after = measured?.verification.after;
  drawCharts("No candidate timings were recorded.");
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
  byId("run-empty").hidden = true;
  byId("run-result").hidden = false;
}

byId("request-index").addEventListener("input", (event) => updateInspector(Number(event.target.value)));

byId("run").addEventListener("click", async () => {
  if (pending) pending.abort();
  const controller = new AbortController();
  pending = controller;
  byId("run").disabled = true;
  byId("source").disabled = true;
  byId("error").hidden = true;
  byId("run-result").hidden = true;
  byId("run-empty").hidden = false;
  after = undefined;
  drawCharts("Recording candidate timings…");
  setStatus("Running verification…");
  try {
    const source = encodeURIComponent(byId("source").value);
    const result = await request("/api/incidents/" + active + "/replay?source=" + source,
      {method: "POST", signal: controller.signal, headers: {"X-Checkout-Replay-Request": "console"}});
    if (!controller.signal.aborted) {
      drawResult(result);
      byId("result-title").focus({preventScroll: true});
    }
  } catch (error) {
    if (!controller.signal.aborted) {
      drawCharts("No candidate timings were recorded.");
      setStatus("Could not complete verification. " + error.message, "blocked");
    }
  } finally {
    if (!controller.signal.aborted) {
      byId("run").disabled = false;
      byId("source").disabled = false;
    }
  }
});

async function start() {
  try {
    const available = await request("/api/incidents");
    if (available.model_enabled) {
      const option = make("option", "Live model");
      option.value = "model";
      byId("source").append(option);
    }
    byId("verifier").textContent = available.verifier === "docker" ? "Isolated worker" : "Local verifier";
    for (const item of available.incidents) {
      const button = make("button", item.title, "case");
      button.type = "button";
      button.dataset.case = item.id;
      button.addEventListener("click", () => choose(item));
      byId("case-list").append(button);
    }
    const selected = available.incidents.find((item) => "#" + item.id === location.hash);
    const first = available.incidents[0];
    await choose(selected || first, Boolean(selected) || !location.hash);
  } catch (error) {
    showError(error.message + " Reload to retry.");
    byId("loading").hidden = true;
  }
}

start();
