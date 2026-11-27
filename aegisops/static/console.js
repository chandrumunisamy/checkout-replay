const byId = (id) => document.getElementById(id);
const initialStatus = "Run verification to compare the candidate with the faulty revision.";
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
let available;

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

function drawEvidence(data) {
  byId("revision").textContent = "REV " + data.revision.slice(0, 10);
  byId("revision").title = data.revision;
  const facts = measures.slice(0, 3).map(([label, key, unit = ""]) => {
    const fact = make("dl", undefined, "fact");
    fact.append(make("dt", label), make("dd", data.observation[key] + unit));
    return fact;
  });
  byId("observations").replaceChildren(...facts);
  const rows = data.spans.map((span) => {
    const row = make("div", undefined, "trace");
    for (const text of [span.id, span.service, span.event.replaceAll("_", " "), span.duration_ms + " ms"]) {
      row.append(make("span", text));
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

function setStatus(text, state = "") {
  const notice = byId("run-status");
  notice.textContent = text;
  notice.dataset.state = state;
}

async function choose(item) {
  if (pending) pending.abort();
  const controller = new AbortController();
  pending = controller;
  active = item.id;
  window.history.replaceState(null, "", "#" + active);
  for (const button of byId("case-list").children) {
    button.setAttribute("aria-current", String(button.dataset.case === active));
  }
  byId("loading").hidden = false;
  byId("incident").hidden = true;
  byId("error").hidden = true;
  byId("run-result").hidden = true;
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
  link.download = "aegisops-" + result.incident.id + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function drawResult(result) {
  const labels = {verified: "Verified for review", escalated: "Escalated", blocked: "Blocked"};
  setStatus(labels[result.status] + " · " + result.reason, result.status);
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
      block.append(make("p", call.model + " · " + call.latency_ms + " ms · " + usage, "minor"));
    }
    return block;
  });
  const download = make("button", "Download run JSON", "export");
  download.type = "button";
  download.addEventListener("click", () => exportRun(result));
  byId("run-result").replaceChildren(...blocks, download);
  byId("run-result").hidden = false;
}

byId("run").addEventListener("click", async () => {
  if (pending) pending.abort();
  const controller = new AbortController();
  pending = controller;
  byId("run").disabled = true;
  byId("source").disabled = true;
  byId("error").hidden = true;
  byId("run-result").hidden = true;
  setStatus("Running verification…");
  try {
    const source = encodeURIComponent(byId("source").value);
    const result = await request("/api/incidents/" + active + "/replay?source=" + source,
      {method: "POST", signal: controller.signal, headers: {"X-AegisOps-Request": "console"}});
    if (!controller.signal.aborted) {
      drawResult(result);
      const heading = byId("result-title");
      heading.focus({preventScroll: true});
      heading.scrollIntoView({block: "nearest"});
    }
  } catch (error) {
    if (!controller.signal.aborted) setStatus("Could not complete verification. " + error.message, "blocked");
  } finally {
    if (!controller.signal.aborted) {
      byId("run").disabled = false;
      byId("source").disabled = false;
    }
  }
});

async function start() {
  try {
    available = await request("/api/incidents");
    if (available.model_enabled) {
      const option = make("option", "Live model");
      option.value = "model";
      byId("source").append(option);
    }
    byId("verifier").textContent = available.verifier === "docker" ? "ISOLATED WORKER" : "TRUSTED LOCAL REPLAY";
    byId("case-count").textContent = String(available.incidents.length).padStart(2, "0");
    for (const item of available.incidents) {
      const button = make("button", undefined, "case");
      button.type = "button";
      button.dataset.case = item.id;
      button.append(make("strong", item.title), make("span", item.id));
      button.addEventListener("click", () => choose(item));
      byId("case-list").append(button);
    }
    const selected = available.incidents.find((item) => "#" + item.id === location.hash);
    await choose(selected || available.incidents[0]);
  } catch (error) {
    showError(error.message + " Reload to retry.");
    byId("loading").hidden = true;
  }
}

start();
