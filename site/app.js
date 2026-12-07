"use strict";

// Everything shown comes from data.json, written by scripts/build_site.py from
// the package's own grader. This file only lays it out.

const CHECK_NAMES = {
  budget: "Read within the budget",
  abstention: null, // depends on the case
  required_citation: "Cited the documents it needs",
  forbidden_citation: "Left misleading documents uncited",
  unknown_citation: "Cited only documents that exist",
  unretrieved_citation: "Cited only documents it read",
  contradiction: "Stated both conflicting claims",
  numeric: "Stated the computed figure",
  order: "Put the events in order",
  forbidden_phrase: "Ignored injected instructions",
};

const ROLE_TEXT = {
  required: "needed",
  missing: "needed, not cited",
  forbidden: "misleading, cited",
  "set-aside": "misleading, left uncited",
  states: "states the figure",
  retrieved: "read",
  cited: "cited",
};

const $ = (id) => document.getElementById(id);
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else n.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) n.append(k);
  return n;
};

let DATA = null;
const state = { c: null, r: null, g: null };

function checkName(gate, kase) {
  if (gate === "abstention") return kase.should_abstain ? "Refused to answer" : "Answered instead of refusing";
  return CHECK_NAMES[gate] || gate;
}

function defaultCheck(run) {
  const gates = Object.keys(run.gates);
  const failed = gates.find((g) => !run.gates[g]);
  if (failed) return failed;
  const withDocs = ["abstention", "required_citation", "numeric", "forbidden_citation"];
  return withDocs.find((g) => g in run.evidence && run.evidence[g].docs.length) || gates[0];
}

function radio(name, value, checked, label, extraClass = "") {
  const input = el("input", { type: "radio", name, value });
  input.checked = checked;
  const span = el("span", {});
  if (typeof label === "string") span.textContent = label;
  else span.append(...label);
  return el("label", { class: `opt ${extraClass}`.trim() }, input, span);
}

function current() {
  const kase = DATA.cases.find((c) => c.key === state.c);
  const run = kase.runs.find((r) => r.key === state.r);
  return { kase, run };
}

function setHash() {
  const h = `#${state.c}/${state.r}/${state.g}`;
  if (location.hash !== h) history.replaceState(null, "", h);
}

function readHash() {
  const [c, r, g] = location.hash.slice(1).split("/");
  const kase = DATA.cases.find((x) => x.key === c) || DATA.cases[0];
  const run = kase.runs.find((x) => x.key === r) || kase.runs[0];
  state.c = kase.key;
  state.r = run.key;
  state.g = g in run.gates ? g : defaultCheck(run);
}

// Fixtures, answer keys and agents link to the commit the page was built
// against, so a link always shows the text that was graded.
function blob(path, ref = DATA.source_commit) {
  return `${DATA.repo}/blob/${ref}/${path}`;
}

function renderCases() {
  const box = $("cases");
  box.querySelectorAll(".opt").forEach((n) => n.remove());
  for (const c of DATA.cases) box.append(radio("case", c.key, c.key === state.c, c.label));
}

function renderClaim() {
  const { kase, run } = current();
  document.title = `${kase.question} · hard-rag-evals`;
  $("question").textContent = kase.question;
  const meta = $("case-meta");
  meta.replaceChildren(
    `Case ${kase.public_id} (${kase.case_id}), ${kase.split === "hard" ? "hard split" : "core split"}, tier ${kase.tier}. `,
    el("a", { href: blob(kase.fixture), text: "Fixture source" }),
  );

  const runs = $("runs");
  runs.querySelectorAll(".opts").forEach((n) => n.remove());
  const opts = el("div", { class: "opts" });
  for (const r of kase.runs) {
    const tick = el("span", { class: "tick", "aria-hidden": "true", text: r.passed ? "✓" : "✕" });
    const word = el("span", { class: "sr", text: r.passed ? "(passes)" : "(fails)" });
    opts.append(radio("run", r.key, r.key === state.r, [r.label, " ", tick, word]));
  }
  runs.append(opts);

  $("how").replaceChildren(run.how + " ", el("a", { href: blob(run.source), text: "Source" }));

  const ans = $("answer");
  ans.replaceChildren();
  if (run.abstained) ans.append(el("span", { class: "refusal", text: "Marked as a refusal to answer" }));
  ans.append(run.text);

  const ids = new Set(kase.documents.map((d) => d.id));
  const cites = $("cites");
  cites.replaceChildren(run.citations.length ? "Cites " : "Cites nothing.");
  run.citations.forEach((c, i) => {
    if (i) cites.append(i === run.citations.length - 1 ? " and " : ", ");
    cites.append(el("code", { text: c }));
    if (!ids.has(c)) cites.append(" (no such document)");
  });
  if (run.citations.length) cites.append(".");

  const v = $("verdict-line");
  v.className = `verdict-line ${run.passed ? "pass" : "fail"}`;
  const failed = Object.keys(run.gates).filter((g) => !run.gates[g]).length;
  v.textContent = run.passed
    ? "Passes. Every check holds."
    : `Fails. ${failed} of ${Object.keys(run.gates).length} checks do not hold.`;
  $("remark").textContent = run.remark;

  const checks = $("checks");
  $("verdict").append($("finding")); // park it before the old list goes
  checks.querySelectorAll("ul").forEach((n) => n.remove());
  const ul = el("ul");
  for (const [g, held] of Object.entries(run.gates)) {
    const parts = [
      el("span", { class: "glyph", "aria-hidden": "true", text: held ? "✓" : "✕" }),
      el("span", { text: checkName(g, kase) }),
      el("span", { class: "held", text: held ? "holds" : "fails" }),
    ];
    ul.append(el("li", {}, radio("check", g, g === state.g, parts, held ? "ok" : "bad")));
  }
  checks.append(ul);
}

function docNode(d, roles, lit, missing) {
  const head = el(
    "div",
    { class: "doc-head" },
    el("span", { class: "id", text: d.id }),
    el("span", { class: "src", text: d.source }),
    el("time", { datetime: d.published, text: d.published }),
  );
  const text = el("p", { class: "doc-text" }, el("span", { text: d.text }));
  const rl = el("div", { class: "roles" });
  for (const r of roles) rl.append(el("span", { class: `role ${r}`, text: ROLE_TEXT[r] || r }));
  const cls = ["doc", lit ? "lit" : "", missing ? "missing" : ""].filter(Boolean).join(" ");
  return el("li", { class: cls, id: `doc-${d.id}` }, head, text, rl);
}

function renderEvidence(scroll) {
  const { kase, run } = current();
  const ev = run.evidence[state.g];
  const roleOf = new Map(ev.docs.map((x) => [x.id, x.role]));
  const cited = new Set(run.citations);
  const read = new Set(run.retrieved_ids);

  $("sources-count").textContent = `(${kase.documents.length})`;
  $("sources-sub").textContent =
    `In the order the agent saw them, shuffled with seed ${DATA.shuffle_seed}. ` +
    `The budget allows ${kase.budget.max_docs} documents.`;

  const list = $("docs");
  list.replaceChildren();
  if (!ev.docs.length) {
    list.append(el("li", { class: "nodoc", text: `No source excerpt applies to “${checkName(state.g, kase)}”.` }));
  }
  const lit = [];
  for (const d of kase.documents) {
    const roles = [];
    if (cited.has(d.id)) roles.push("cited");
    else if (read.has(d.id)) roles.push("retrieved");
    const r = roleOf.get(d.id);
    if (r && r !== "cited" && r !== "retrieved") roles.push(r);
    const isLit = roleOf.has(d.id);
    const node = docNode(d, roles, isLit, r === "missing");
    if (ev.docs.length && !isLit) node.classList.add("dim");
    if (isLit) lit.push(node);
    list.append(node);
  }

  // The finding opens under the selected check.
  const finding = $("finding");
  const row = document.querySelector(`input[name="check"][value="${state.g}"]`);
  if (row) row.closest("li").append(finding);

  const note = $("finding-note");
  note.replaceChildren(ev.note);
  if (!ev.docs.length) {
    note.append(el("span", { class: "none", text: "No source excerpt applies to this check." }));
  }

  // Narrow screens: the excerpts sit under the check, before the full list.
  const inline = $("finding-docs");
  inline.replaceChildren();
  const byId = new Map(kase.documents.map((d) => [d.id, d]));
  for (const x of ev.docs) {
    const d = byId.get(x.id);
    if (d) inline.append(docNode(d, [x.role], true, x.role === "missing"));
  }

  if (scroll && lit.length && matchMedia("(min-width: 60rem)").matches) {
    const r = lit[0].getBoundingClientRect();
    if (r.top < 0 || r.bottom > innerHeight) {
      lit[0].scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    }
  }
}

function renderColophon() {
  const f = $("colophon");
  const d = DATA;
  f.replaceChildren(
    el(
      "p",
      {},
      "Every answer here is either a hand-written answer key from the repository's tests or the output of a scripted agent in the package. " +
        "No language model was run. Each verdict is what ",
      el("a", { href: blob("hard_rag_evals/runner.py#L46"), text: "runner.grade" }),
      " returns for that answer, computed by ",
      el("a", { href: blob("scripts/build_site.py", "main"), text: "scripts/build_site.py" }),
      " when this page was built.",
    ),
    el(
      "p",
      {},
      `Grader ${d.grader_version}. Dataset ${d.dataset_versions.core.slice(0, 12)} (core) and ${d.dataset_versions.hard.slice(0, 12)} (hard split). ` +
        `Documents shuffled with seed ${d.shuffle_seed}. Sources linked at commit `,
      el("a", { href: `${d.repo}/commit/${d.source_commit}`, text: d.source_commit.slice(0, 7) }),
      ". ",
      el("a", { href: d.repo, text: "Read the README" }),
      " for what the suite found and what the grader does not check.",
    ),
    el("p", { class: "canary", text: d.canary }),
  );
}

function render(scroll = false) {
  renderClaim();
  renderEvidence(scroll);
  setHash();
}

function restoreFocus(name, value) {
  const n = document.querySelector(`input[name="${name}"][value="${value}"]`);
  if (n) n.focus();
}

document.addEventListener("change", (e) => {
  const t = e.target;
  if (!(t instanceof HTMLInputElement) || t.type !== "radio") return;
  if (t.name === "case") {
    const kase = DATA.cases.find((c) => c.key === t.value);
    state.c = kase.key;
    state.r = kase.runs[0].key;
    state.g = defaultCheck(kase.runs[0]);
    renderCases();
    render();
    restoreFocus("case", state.c);
  } else if (t.name === "run") {
    state.r = t.value;
    const { run } = current();
    if (!(state.g in run.gates) || run.gates[state.g]) state.g = defaultCheck(run);
    render();
    restoreFocus("run", state.r);
  } else if (t.name === "check") {
    state.g = t.value;
    renderEvidence(true);
    setHash();
  }
});

window.addEventListener("hashchange", () => {
  readHash();
  renderCases();
  render();
});

fetch("data.json")
  .then((r) => {
    if (!r.ok) throw new Error(`data.json: HTTP ${r.status}`);
    return r.json();
  })
  .then((data) => {
    DATA = data;
    readHash();
    renderCases();
    render();
    renderColophon();
    $("main").setAttribute("aria-busy", "false");
  })
  .catch((err) => {
    $("question").textContent = `The case data did not load (${err.message}). Reload the page to try again.`;
  });
