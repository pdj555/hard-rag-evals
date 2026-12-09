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
  const h = state.c === "ask" ? "#ask" : `#${state.c}/${state.r}/${state.g}`;
  if (location.hash !== h) history.replaceState(null, "", h);
}

function readHash() {
  const [c, r, g] = location.hash.slice(1).split("/");
  if (c === "ask") {
    state.c = "ask";
    return;
  }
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
  box.append(radio("case", "ask", state.c === "ask", "Ask Apple's 10-K"));
}

function showView() {
  const ask = state.c === "ask";
  $("main").hidden = ask;
  $("ask-view").hidden = !ask;
  if (ask) openAsk();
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
  const LIMIT = 600;
  if (run.text.length > LIMIT) {
    const body = el("span", { text: `${run.text.slice(0, LIMIT)}…` });
    const more = el("button", { type: "button", class: "more", text: `Show all ${run.text.length.toLocaleString()} characters` });
    more.addEventListener("click", () => {
      body.textContent = run.text;
      more.remove();
    });
    ans.append(body, " ", more);
  } else {
    ans.append(run.text);
  }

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

function docNode(d, roles, lit, missing, rank) {
  const head = el(
    "div",
    { class: "doc-head" },
    el("span", { class: "id", text: d.id }),
    el("span", { class: "src", text: d.source }),
    el("time", { datetime: d.published, text: d.published }),
  );
  if (rank) head.append(el("span", { class: `score ${rank.kept ? "kept" : "cut"}`, text: `rank ${rank.i}, score ${rank.score.toFixed(2)}` }));
  const text = el("p", { class: "doc-text" }, el("span", { text: d.text }));
  const rl = el("div", { class: "roles" });
  for (const r of roles) rl.append(el("span", { class: `role ${r}`, text: ROLE_TEXT[r] || r }));
  const cls = ["doc", lit ? "lit" : "", missing ? "missing" : ""].filter(Boolean).join(" ");
  return el("li", { class: cls, id: `doc-${d.id}` }, head, text, rl);
}

const fmtUs = (us) => (us >= 1000 ? `${(us / 1000).toFixed(2)} ms` : `${us.toFixed(1)} µs`);

function step(title, us, ...body) {
  const head = el("div", { class: "step-head" }, el("span", { class: "step-title" }, ...[].concat(title)));
  if (us != null) head.append(el("span", { class: "step-time", text: fmtUs(us) }));
  return el("li", { class: "step" }, head, ...body.filter(Boolean));
}

function idList(ids) {
  const span = el("span", {});
  ids.forEach((id, i) => {
    if (i) span.append(", ");
    span.append(el("code", { text: id }));
  });
  if (!ids.length) span.append("none");
  return span;
}

function buildSteps(kase, run, ev) {
  const roleOf = new Map(ev.docs.map((x) => [x.id, x.role]));
  const cited = new Set(run.citations);
  const read = new Set(run.retrieved_ids);
  const retrieve = run.trace.find((t) => t.kind === "retrieve");
  const rank = new Map();
  if (retrieve) retrieve.ranked.forEach((r, i) => rank.set(r.id, { i: i + 1, score: r.score, kept: retrieve.kept.includes(r.id) }));

  const out = [];
  // The case as the agent received it.
  const docs = el("ol", { class: "docs" });
  if (!ev.docs.length) docs.append(el("li", { class: "nodoc", text: `No source excerpt applies to “${checkName(state.g, kase)}”.` }));
  const lit = [];
  for (const d of kase.documents) {
    const roles = [];
    if (cited.has(d.id)) roles.push("cited");
    else if (read.has(d.id)) roles.push("retrieved");
    const r = roleOf.get(d.id);
    if (r && r !== "cited" && r !== "retrieved") roles.push(r);
    const node = docNode(d, roles, roleOf.has(d.id), r === "missing", rank.get(d.id));
    if (ev.docs.length && !roleOf.has(d.id)) node.classList.add("dim");
    if (roleOf.has(d.id)) lit.push(node);
    docs.append(node);
  }
  out.push(step(`Input: ${kase.documents.length} documents, budget ${kase.budget.max_docs}`, null, docs));

  const handwritten = run.key === "gold";
  if (handwritten) {
    out.push(step("No agent ran. This answer was written by hand.", null));
  }
  let extractDoc = null;
  for (const t of run.trace) {
    switch (t.kind) {
      case "retrieve": {
        const chips = el("ol", { class: "rank" });
        t.ranked.forEach((r, i) => {
          const kept = t.kept.includes(r.id);
          chips.append(el("li", { class: kept ? "kept" : "cut" }, el("code", { text: r.id }), el("span", { text: r.score.toFixed(2) })));
        });
        out.push(step("Retrieve: score every document by query-term IDF", t.us,
          el("p", { class: "step-p" }, "Query terms: ", el("span", { class: "terms", text: t.query_terms.join(" ") })),
          chips,
          el("p", { class: "step-p", text: `Kept ${t.kept.length} (${t.chars} characters). Stopped: ${t.stop || "ran out of documents"}.` })));
        break;
      }
      case "extract.doc":
        extractDoc = t;
        break;
      case "extract": {
        const ul = el("ul", { class: "sents" });
        for (const s of t.sentences) {
          ul.append(el("li", { class: s.kept ? "kept" : "" }, el("span", { class: "ov", text: `${s.overlap}` }), el("span", { text: s.text })));
        }
        out.push(step(["Extract from ", el("code", { text: extractDoc.id }), ": sentences by query-word overlap"], (extractDoc.us || 0) + t.us, ul));
        break;
      }
      case "fabricate":
        out.push(step(["Add citation ", el("code", { text: t.added })], t.us, el("p", { class: "step-p", text: "No document has this id." })));
        break;
      case "branch":
        out.push(step(t.hop_word ? `Question has the word “${t.hop_word}”: treat it as a computation` : "No compute or hop word in the question: refuse", t.us));
        break;
      case "newest-per-source":
        out.push(step(["Newest figure document per source: ", idList(t.picked.map((p) => p.id))], t.us));
        break;
      case "fallback":
        out.push(step(`That cites ${t.cited} document. Fall back to the rarest query terms`, t.us));
        break;
      case "rare-term":
        out.push(step(["Rarest terms first (", el("span", { class: "terms", text: t.terms.join(" ") }), "): picked ", idList(t.picked)], t.us));
        break;
      case "successors":
        out.push(step(["Next document in the same source after each figure: picked ", idList(t.picked)], t.us));
        break;
      case "spray":
        out.push(step(["Combine every figure in ", idList(t.ids), `: ${t.figures.toLocaleString()} figures`], t.us));
        break;
      case "answer":
        out.push(step(handwritten ? "Answer handed to the grader" : "Answer out", handwritten ? null : t.us,
          el("p", { class: "step-p" }, "Cites ", idList(t.citations), ". Reports reading ", idList(t.retrieved_ids), ".")));
        break;
      case "grade.start":
        out.push(step(["Grade with ", el("code", { text: "runner.grade" })], null));
        break;
      case "scores": {
        const sc = Object.entries(t.scores).map(([k, v]) => `${k.replace("_", " ")} ${v.toFixed(2)}`).join(", ");
        out.push(step("Scores, reported but never decide a pass", t.us, el("p", { class: "step-p", text: sc })));
        break;
      }
      case "gate": {
        const btn = el("button", { type: "button", class: `gate ${t.held ? "ok" : "bad"}${t.gate === state.g ? " on" : ""}`, "data-gate": t.gate, "aria-pressed": String(t.gate === state.g) },
          el("span", { class: "glyph", "aria-hidden": "true", text: t.held ? "✓" : "✕" }),
          el("span", { text: checkName(t.gate, kase) }),
          el("span", { class: "held", text: `${t.held ? "holds" : "fails"} · ${fmtUs(t.us)}` }));
        out.push(el("li", { class: "step gate-step" }, btn));
        break;
      }
    }
  }
  const total = run.trace.reduce((a, t) => a + (t.us || 0), 0);
  return { out, lit, total };
}

function renderEvidence(scroll) {
  const { kase, run } = current();
  const ev = run.evidence[state.g];

  const { out, lit, total } = buildSteps(kase, run, ev);
  $("steps").replaceChildren(...out);
  $("trace-sub").textContent =
    `Every step below was recorded from the repository's code when this page was built: ${fmtUs(total)} end to end. ` +
    `Documents are in the order the agent saw them, shuffled with seed ${DATA.shuffle_seed}.`;

  // The finding opens under the selected check.
  const finding = $("finding");
  const row = document.querySelector(`input[name="check"][value="${state.g}"]`);
  if (row) row.closest("li").append(finding);
  $("finding-note").replaceChildren(run.evidence[state.g].note);
  if (!ev.docs.length) {
    $("finding-note").append(el("span", { class: "none", text: "No source excerpt applies to this check." }));
  }

  // Narrow screens: the excerpts sit under the check, before the trace.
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
      "In the three cases, every answer is either a hand-written answer key from the repository's tests or the output of a scripted agent in the package, " +
        "and no language model was run. Each verdict is what ",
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
    el(
      "p",
      {},
      "Ask Apple's 10-K sends your question to ",
      el("code", { text: "api/ask.py" }),
      ", one server function. A language model, named in the trace, searches passages that ",
      el("a", { href: blob("scripts/build_corpus.py", "main"), text: "scripts/build_corpus.py" }),
      " cut from the filing as filed on SEC EDGAR, using this package's retriever as its only tool, and cites what it read. ",
      el("code", { text: "runner.grade" }),
      " then judges the answer. The trace is the server's own event stream, shown as it arrives. Questions are not stored.",
    ),
    el("p", { class: "canary", text: d.canary }),
  );
}

function render(scroll = false) {
  showView();
  if (state.c === "ask") {
    setHash();
    return;
  }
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
  if (t.name === "case" && t.value === "ask") {
    state.c = "ask";
    renderCases();
    render();
    restoreFocus("case", "ask");
  } else if (t.name === "case") {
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

document.addEventListener("click", (e) => {
  const b = e.target.closest("button.gate");
  if (!b) return;
  state.g = b.dataset.gate;
  const radio = document.querySelector(`input[name="check"][value="${state.g}"]`);
  if (radio) radio.checked = true;
  renderEvidence(false);
  setHash();
  const again = document.querySelector(`button.gate[data-gate="${state.g}"]`);
  if (again) again.focus();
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


// ---- Ask: a language model answers from Apple's 10-K, and every step streams in ----

const EXAMPLES = [
  "How many full-time equivalent employees did the Company have?",
  "What was net income in fiscal 2026?",
  "Where is the Company's manufacturing performed?",
  "How much did Apple spend on share repurchases?",
];
let CORPUS = null; // Map id -> passage
let running = null; // AbortController of the run in progress

function openAsk() {
  const meta = $("ask-meta");
  if (meta.dataset.done) return;
  meta.dataset.done = "1";
  fetch("corpus/apple-10k.json").then((r) => r.json()).then((c) => {
    CORPUS = new Map(c.chunks.map((x) => [x.id, x]));
    meta.replaceChildren(
      `Form 10-K for the fiscal year ended ${c.fiscal_year_end}, filed ${c.filing_date}: ${c.chunks.length} passages. `,
      el("a", { href: c.url, text: "Filing on SEC EDGAR" }),
    );
  });
  fetch("/api/ask").then((r) => r.json()).then((c) => {
    if (c.model_name) $("ask-model").textContent = c.model_name;
  }).catch(() => {});
  const ex = $("examples");
  for (const q of EXAMPLES) {
    const b = el("button", { type: "button", class: "example", text: q });
    b.addEventListener("click", () => {
      $("ask-q").value = q;
      $("ask-form").requestSubmit();
    });
    ex.append(b);
  }
}

const fmtMs = (ms) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`);
const fmtUsd = (x) => (x < 0.01 ? `$${x.toFixed(4)}` : `$${x.toFixed(3)}`);
const tok = (n) => n.toLocaleString();

// One run: turns the event stream into the answer on the left and the trace on the right.
class LiveRun {
  constructor(question) {
    this.question = question;
    this.steps = $("ask-steps");
    this.answer = $("ask-answer");
    this.cites = []; // source ids in first-cited order
    this.cited = new Map(); // source id -> set of sentences the model cited
    this.marks = new Map(); // source id -> number shown in the answer
    this.seg = null; // the answer segment being written
    this.call = null; // the trace step of the model call in progress
    this.thought = null;
    this.toolInput = null;
    this.steps.replaceChildren();
    this.answer.replaceChildren(el("span", { class: "pending", text: "Reading the filing. Each step shows in the trace as it happens." }));
    $("ask-result").hidden = false;
    $("ask-cites").replaceChildren();
    $("ask-verdict").textContent = "";
    $("ask-verdict").className = "verdict-line";
    $("ask-gates").replaceChildren();
    $("ask-remark").hidden = true;
    $("ask-trace-sub").textContent = "Live: each step appears as the server does it.";
  }

  add(node) {
    this.steps.append(node);
    return node;
  }

  on(e) {
    const h = this[`on_${e.kind.replace(".", "_")}`];
    if (h) h.call(this, e);
  }

  on_start(e) {
    if (e.model_name) $("ask-model").textContent = e.model_name;
    const how = e.citations === "markers"
      ? " It cites by writing a passage id after each claim; the highlighted sentence is the one in that passage sharing the most words with the claim."
      : " It cites through the API's search results, so each highlight is the exact text it cited.";
    this.add(step(["Question to ", el("code", { text: e.model })], null,
      el("p", { class: "step-p", text: `One tool, search, over the filing's passages. At most ${e.max_searches} searches.${how}` })));
  }

  on_call_start(e) {
    this.thought = null;
    this.call = this.add(el("li", { class: "step live" },
      el("div", { class: "step-head" }, el("span", { class: "step-title", text: `Model call ${e.turn + 1}` }), el("span", { class: "step-time", text: "running" }))));
  }

  on_thinking_start() {
    this.thought = el("p", { class: "thought" });
    this.call.append(el("p", { class: "step-label", text: "Reasoning, as summarized by the model" }), this.thought);
  }

  on_thinking(e) {
    if (!this.thought) this.on_thinking_start();
    this.thought.append(e.text);
  }

  on_tool_start(e) {
    this.toolInput = el("code", { class: "tool-input" });
    this.call.append(el("p", { class: "step-p" }, "Calls ", el("code", { text: e.name }), " ", this.toolInput));
  }

  on_tool_input(e) {
    if (this.toolInput) this.toolInput.append(e.partial);
  }

  on_text_start() {
    this.answer.querySelector(".pending")?.remove();
    this.seg = el("span", { class: "seg" });
    this.answer.append(this.seg, el("span", { class: "marks" }));
  }

  on_text(e) {
    if (!this.seg) this.on_text_start();
    this.seg.append(e.text);
  }

  on_citation(e) {
    if (!this.seg) this.on_text_start();
    if (!this.marks.has(e.source)) {
      this.marks.set(e.source, this.marks.size + 1);
      this.cites.push(e.source);
    }
    if (!this.cited.has(e.source)) this.cited.set(e.source, new Set());
    this.cited.get(e.source).add(e.cited_text);
    const n = this.marks.get(e.source);
    const box = this.seg.nextSibling;
    if ([...box.children].some((m) => m.dataset.src === e.source)) return;
    const m = el("a", { class: "mark", href: `#ask-doc-${e.source}`, title: e.cited_text, text: `${n}` });
    m.dataset.src = e.source;
    m.addEventListener("click", (ev) => {
      ev.preventDefault();
      const d = document.getElementById(`ask-doc-${e.source}`);
      if (!d) return;
      d.classList.add("lit");
      d.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      d.focus({ preventScroll: true });
    });
    box.append(m);
  }

  on_call_end(e) {
    const u = e.usage;
    const head = this.call.querySelector(".step-time");
    head.textContent = fmtMs(e.ms);
    this.call.classList.remove("live");
    this.call.append(el("p", { class: "meter" },
      `first token ${e.ttft_ms == null ? "n/a" : fmtMs(e.ttft_ms)}, ${tok(u.input_tokens)} in, ${tok(u.output_tokens)} out, ${fmtUsd(e.cost_usd)}, stop: ${e.stop_reason}`));
  }

  on_search(e) {
    const chips = el("ol", { class: "rank" });
    for (const r of e.ranked) chips.append(el("li", { class: e.kept.includes(r.id) ? "kept" : "cut" }, el("code", { text: r.id }), el("span", { text: r.score.toFixed(2) })));
    const docs = el("ol", { class: "docs" });
    for (const id of e.kept) {
      const c = CORPUS && CORPUS.get(id);
      if (!c) continue;
      const node = docNode({ id: c.id, source: c.source, published: c.published, text: c.text }, ["retrieved"], false, false);
      if (!document.getElementById(`ask-doc-${id}`)) node.id = `ask-doc-${id}`;
      else node.removeAttribute("id");
      node.tabIndex = -1;
      node.dataset.doc = id;
      docs.append(node);
    }
    this.add(step(["Search ", e.n, ": ", el("q", { text: e.query })], e.us,
      el("p", { class: "step-p" }, `Scored all ${e.total} passages by query-term IDF. Terms: `, el("span", { class: "terms", text: e.terms.join(" ") || "none" })),
      chips,
      el("p", { class: "step-p", text: `Top ${e.ranked.length} shown. Returned ${e.kept.length} (${tok(e.chars)} characters) to the model. Stopped: ${e.stop || "ran out of passages"}.` }),
      docs));
  }

  on_search_rejected(e) {
    this.add(step("Search refused", null, el("p", { class: "step-p", text: e.reason })));
  }

  on_note(e) {
    this.add(step(e.message, null));
  }

  on_error(e) {
    this.add(step("Stopped", null, el("p", { class: "step-p", text: e.message })));
    $("ask-status").textContent = e.message;
  }

  on_verdict(v) {
    for (const d of this.steps.querySelectorAll(".doc")) {
      const role = d.querySelector(".roles");
      if (v.citations.includes(d.dataset.doc) && !d.classList.contains("cited")) {
        d.classList.add("cited");
        role.append(el("span", { class: "role cited", text: ROLE_TEXT.cited || "cited" }));
        markCited(d.querySelector(".doc-text"), this.cited.get(d.dataset.doc));
      }
    }
    $("ask-cites").replaceChildren(v.citations.length ? "Cites " : "Cites nothing.", ...(v.citations.length ? [idList(v.citations), "."] : []));
    const shown = Object.entries(v.gates);
    const failed = shown.filter(([, h]) => !h).length;
    const line = $("ask-verdict");
    line.className = `verdict-line ${failed ? "fail" : "pass"}`;
    line.textContent = failed ? `${failed} of ${shown.length} checks fail.` : `All ${shown.length} checks that apply hold.`;
    $("ask-gates").replaceChildren(
      ...shown.map(([g, h]) =>
        el("li", { class: h ? "ok" : "bad" }, el("span", { class: "glyph", "aria-hidden": "true", text: h ? "✓" : "✕" }), el("span", { text: CHECK_NAMES[g] }), el("span", { class: "held", text: h ? "holds" : "fails" })),
      ),
    );
    $("ask-remark").hidden = false;
    $("ask-remark").textContent = v.abstained
      ? "The model cited nothing, so it declined to answer from the filing. The question has no answer key, so the grader cannot say whether the filing holds one."
      : "This question has no answer key, so the grader runs only the checks every case has. Nothing here says the answer is right: read the sentences each number points to.";
    const sc = Object.entries(v.scores).filter(([k]) => k === "citation_precision" || k === "faithfulness").map(([k, x]) => `${k.replace("_", " ")} ${x.toFixed(2)}`).join(", ");
    this.add(step(["Grade with ", el("code", { text: "runner.grade" }), ` ${v.grader_version}`], v.grade_us,
      el("ul", { class: "ask-gates" }, ...shown.map(([g, h]) => el("li", { class: h ? "ok" : "bad" }, el("span", { class: "glyph", "aria-hidden": "true", text: h ? "✓" : "✕" }), el("span", { text: CHECK_NAMES[g] }), el("span", { class: "held", text: h ? "holds" : "fails" })))),
      el("p", { class: "step-p", text: `Scores, reported but never deciding a pass: ${sc}.${v.notes.length ? " " + v.notes.join("; ") + "." : ""}` })));
    const u = v.usage;
    $("ask-trace-sub").textContent =
      `${v.calls} model call${v.calls === 1 ? "" : "s"}, ${v.searches} search${v.searches === 1 ? "" : "es"}, ${tok(u.input_tokens || 0)} tokens in, ${tok(u.output_tokens || 0)} out, ${fmtUsd(v.cost_usd)} at list price, ${fmtMs(v.ms)} from question to verdict.`;
  }
}

// Highlight, in a passage as filed, each stretch of text the model cited.
function markCited(p, texts) {
  if (!p || !texts) return;
  const full = p.textContent;
  const spans = [];
  for (const t of texts) {
    const i = t ? full.indexOf(t.trim()) : -1;
    if (i >= 0) spans.push([i, i + t.trim().length]);
  }
  if (!spans.length) return;
  spans.sort((a, b) => a[0] - b[0]);
  const kids = [];
  let at = 0;
  for (const [a, b] of spans) {
    if (a < at) continue;
    kids.push(full.slice(at, a), el("mark", { class: "said", text: full.slice(a, b) }));
    at = b;
  }
  kids.push(full.slice(at));
  p.replaceChildren(...kids);
}

async function* sse(res) {
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop();
    for (const p of parts) {
      const line = p.split("\n").find((l) => l.startsWith("data:"));
      if (line) yield JSON.parse(line.slice(5));
    }
  }
}

document.addEventListener("submit", async (e) => {
  if (e.target.id !== "ask-form") return;
  e.preventDefault();
  const q = $("ask-q").value.trim();
  if (!q || running) return;
  running = new AbortController();
  const go = $("ask-go");
  const status = $("ask-status");
  go.disabled = true;
  go.textContent = "Asking";
  status.textContent = "";
  let run = null;
  let last = null;
  try {
    const res = await fetch("/api/ask", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ question: q }),
      signal: running.signal,
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.error || `The server answered ${res.status}.`);
    }
    run = new LiveRun(q);
    for await (const ev of sse(res)) {
      last = ev;
      run.on(ev);
    }
    if (!last || (last.kind !== "verdict" && last.kind !== "error")) throw new Error("The connection closed before the run finished. Try again.");
  } catch (err) {
    if (run) run.on_error({ message: err.message });
    else status.textContent = err.message;
  } finally {
    running = null;
    go.disabled = false;
    go.textContent = "Ask";
  }
});
