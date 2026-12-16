"use strict";
const $ = (id) => document.getElementById(id);
const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const state = { workspace: null, study: null, step: "evidence" };
const button = (label, act, symbol, cls = "button", data = "") =>
  `<button type="button" class="${cls}" data-act="${act}" ${data}>${symbol ? icon(symbol) : ""}${esc(label)}</button>`;
function agent(id) {
  const w = state.workspace;
  return [...w.agents, ...w.tools, ...w.historical_agents].find(
    (a) => a.id === id,
  );
}
const stamp = (at) =>
  new Date(at).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
const apiRoot = () => "/api/studies/" + state.study.id;
let sessionId = new URLSearchParams(location.hash.slice(1)).get("session");
const validSessionId = /^[a-f0-9]{32}$/;
async function apiFetch(path, data, session = sessionId) {
  const headers = {};
  if (session && path !== "/api/sessions") headers["X-CQ-Session"] = session;
  const options = { headers };
  if (data !== undefined) {
    options.method = "POST";
    if (data instanceof File) {
      headers["Content-Type"] =
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
      options.body = data;
    } else {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(data);
    }
  }
  const response = await fetch(path, options).catch(() => {
    throw new Error(
      "Cannot reach ContempQual. Check your connection and try again.",
    );
  });
  if (!response.ok) {
    const result = await response.json().catch(() => null);
    const error = new Error(
      result?.error ||
        "ContempQual is temporarily unavailable. Please try again.",
    );
    error.status = response.status;
    throw error;
  }
  return response;
}
async function request(path, data, session) {
  const response = await apiFetch(path, data, session);
  return response.json().catch(() => {
    throw new Error(
      "ContempQual could not confirm the request. Please try again.",
    );
  });
}
function openSession(id) {
  if (!validSessionId.test(id)) throw Error("Enter a valid session ID.");
  const hash = "#session=" + id;
  if (location.hash === hash) location.reload();
  else location.hash = hash;
}
window.addEventListener("hashchange", () => location.reload());
window.addEventListener("pageshow", (event) => {
  if (event.persisted) location.reload();
});
let toastTimer;
function toast(text) {
  $("toast").textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("toast").textContent = ""), 5500);
}
function dialog(title, html) {
  $("modal").classList.toggle(
    "framework",
    title === "ContempQual: Research Framework",
  );
  $("dialog-body").innerHTML =
    `<div class="dialog-head"><h2 id="dialog-title">${esc(title)}</h2>${button("", "close", "close", "iconbtn", 'aria-label="Close dialog"')}</div>${html}`;
  if (!$("modal").open) $("modal").showModal();
  $("modal").scrollTop = 0;
}
function form(title, fields, submit, id, attrs = "") {
  dialog(
    title,
    `<form data-form="${id}" ${attrs}>${fields}<p class="form-error" role="alert"></p><div class="form-end">${button("Cancel", "close", null, "smallbtn")}<button class="button primary" type="submit">${esc(submit)}</button></div></form>`,
  );
}
const input = (label, name, max, value = "") =>
  `<label class="formfield">${label}<input name="${name}" required maxlength="${max}" value="${esc(value)}"></label>`;
const area = (label, name, max, value = "", required = true) =>
  `<label class="formfield">${label}<textarea name="${name}" maxlength="${max}" ${required ? "required" : ""}>${esc(value)}</textarea></label>`;
function sessionPicker(sessions) {
  const rows = sessions.map(
    ({ id, name }) =>
      `<a class="session-row" href="#session=${esc(id)}"><strong>${esc(name)}</strong><span>${id === sessionId ? "Current" : "Open"} ${icon("chev")}</span></a>`,
  );
  return `<form class="create-session" id="create-session"><label class="formfield">Session name<input name="name" placeholder="Name your session" maxlength="80"></label><button type="submit" class="button primary">Create session</button></form>
    <p class="micro muted">Your studies are accessible only during this browser session.</p>
    ${rows.join("")}`;
}
function fieldSelect(label, name, options, selected = "", required = true) {
  return `<label class="formfield">${label}<select name="${name}" ${required ? "required" : ""}>${options
    .map((option) => {
      const [value, text] = Array.isArray(option) ? option : [option, option];
      return `<option value="${esc(value)}" ${value === selected ? "selected" : ""}>${esc(text)}</option>`;
    })
    .join("")}</select></label>`;
}
const ongoing = () => state.study?.runs.find((r) => r.status === "running");
let menuOpener;
function openMenu(opener) {
  menuOpener = opener;
  $("sidebar").classList.add("open");
  document.querySelector("main").inert = true;
  $("sidebar").querySelector("[data-act=menu]").focus();
}
function closeMenu() {
  if (!menuOpener) return;
  $("sidebar").classList.remove("open");
  document.querySelector("main").inert = false;
  const opener = menuOpener.isConnected
    ? menuOpener
    : $("topbar").querySelector("[data-act=menu]");
  menuOpener = null;
  opener.focus();
}
window.matchMedia("(max-width: 810px)").addEventListener("change", closeMenu);
function navigation() {
  const { workspace: w, study: s } = state;
  let html =
    button("Guided example", "guide", "journal", "nav-item guide-link") +
    "<h3>Research agents</h3><p class='nav-note'>Start anywhere. Return to any agent.</p>";
  for (const a of w.agents) {
    const active = ongoing()?.active.includes(a.id);
    const latest = s?.runs.findLast((r) => belongsToAgent(r, a.id));
    const review = latest?.status === "complete" && needsReview(latest.rounds);
    html += `<button type="button" class="nav-item step ${active ? "active-box" : ""}" data-act="select" data-id="${a.id}" ${state.step === a.id ? 'aria-current="true"' : ""}>
      ${icon(a.id)}<span><strong>${esc(a.name)}</strong><small>${esc(a.stage)}</small>
      ${review ? '<span class="review-label">Review needed</span>' : ""}</span>
      ${active ? icon("clock") : ""}</button>`;
  }
  $("sidebar").innerHTML =
    `<div class="brandrow"><a href="/" class="brand">ContempQual</a>${button("", "menu", "close", "iconbtn mobile", 'aria-label="Close menu"')}</div><nav aria-label="Research agents">${html}</nav>`;
  if (menuOpener) $("sidebar").querySelector("[data-act=menu]").focus();
  $("topbar").innerHTML =
    `${button("", "menu", "menu", "iconbtn mobile", 'aria-label="Research agents"')}${button(w.session_name && w.session_name !== s?.title ? w.session_name : "Sessions", "session", "folder", "plain session")}
     ${sessionId ? `<span class="separator">/</span>${button(s?.title || "Studies", "studies", "chev", "plain study")}` : ""}
     <div class="spacer"></div>${!sessionId ? button("Guided example", "guide", "", "plain mobile") : ""}${button("Framework", "framework", "framework", "plain")}${s ? button("Journal", "journal", "journal", "plain") : ""}`;
}
function header(stage, title, description) {
  const label = stage ? `<div class="eyebrow">${esc(stage)}</div>` : "";
  return `${label}<h1>${esc(title)}</h1>${description ? `<p class="lede">${esc(description)}</p>` : ""}`;
}
function setupHeader() {
  const selected = agent(state.step);
  return header(selected.name, selected.stage, selected.task);
}
function evidenceIntro() {
  return `<div class="intro"><div>${setupHeader()}</div><img src="/fieldwork.webp" alt=""></div>`;
}
function phenomenonFields(phenomenon = "", question = "") {
  const study = state.study;
  const topic = study?.phenomenon
    ? `<div><strong>Phenomenon</strong><br>${esc(study.phenomenon)}</div>`
    : `<label class="formfield">Phenomenon<input name="phenomenon" required maxlength="2000" pattern=".*\\S.*" value="${esc(phenomenon)}" placeholder="Describe the phenomenon you would like to investigate"></label>`;
  const interest = study?.question
    ? `<div><strong>Research interest or question</strong><br>${esc(study.question)}</div>`
    : researchArea(
        "Research interest or question (optional)",
        "question",
        "Specify any particular aspects, questions, or issues you would like to explore.",
        question,
      );
  return `<div class="phenomenon-fields">${topic}${interest}</div>`;
}

function evidenceForm(entry = false) {
  const { workspace: w, study: s } = state;
  const limit =
    18000 - (s?.sources || []).reduce((n, x) => n + x.text.length, 0);
  const settings = s
    ? ""
    : `
    <label class="formfield">Study title<input name="study_title" maxlength="140"></label>
    ${entry ? "" : area("Research question", "question", 2000, "", false)}
    ${fieldSelect("Researcher role", "researcher_role", w.roles)}`;
  return `<form class="sheet ${entry ? "entry" : ""}" data-form="${s ? "sources" : "new"}">
    ${entry ? phenomenonFields() : ""}
    <div class="file-picker">
      <div class="research-actions">
        ${button("Upload files", "upload", "upload")}
        ${entry ? button("Select existing evidence", "existing", "curator") + button("Explore potential sources", "explore", "analysis") : ""}
      </div>
      <input type="file" hidden multiple accept=".docx,.txt,.md,.csv" aria-label="Evidence file">
      <span class="muted" role="status">DOCX, TXT, MD or CSV</span>
    </div>
    <label class="formfield">Evidence<textarea name="text" required data-limit="${limit}" placeholder="Paste interviews, observations, reviews, or other empirical material"></textarea></label>
    <div class="more-files"></div>
    <details><summary>${settings && !entry ? "Source details and research question" : "Source details"} (optional)</summary>
      <div class="source-options">
        <div class="pair">${fieldSelect("Source type", "kind", w.kinds, "Document")}${fieldSelect("Provenance", "provenance", w.provenance)}</div>
        <label class="formfield">Source title<input name="title" maxlength="140"></label>
        <label class="formfield">Context or origin<input name="context" maxlength="600"></label>
        ${settings}
      </div>
    </details>
    <div class="form-error" role="alert"></div>
    <div class="end"><span class="muted">${s && !entry ? limit + " characters available" : ""}</span><button class="button primary" type="submit">${s && !entry ? "Add source" : "Add evidence"} ${icon("arrow")}</button></div>
  </form>`;
}
function sourceRow(src) {
  return `<button type="button" class="row" data-act="source" data-id="${src.id}"><span class="tag">${src.id}</span><span><strong>${esc(src.title)}</strong><small>${esc(src.kind)}, ${esc(src.provenance)}</small></span>${icon("chev")}</button>`;
}
function material() {
  const s = state.study;
  return `${header("", s.title, s.question)}
  <div class="actions">${button(s.question ? "Edit question" : "Add question", "question", "journal")}${button("Edit title", "title")}${button(s.researcher_role, "role", "team")}</div>
  ${
    s.parent
      ? `<details><summary>Previous study (${esc(s.parent.title)})</summary>
    <p>${esc(s.parent.interpretation)}</p><p>${esc(s.parent.plan?.design)}</p>
    ${button("Open previous study", "study", "link", "plain", `data-id="${s.parent.id}"`)}</details>`
      : ""
  }
  <div class="section"><h2>Source material</h2><span class="muted">${s.sources.length} / 24 sources</span></div>
  ${s.sources.map(sourceRow).join("")}
  <details class="source-form" ${s.sources.length ? "" : "open"}><summary>Add a source</summary>${evidenceForm()}</details>
  ${s.sources.length ? `<div class="end"><span class="muted">Choose any agent to start.</span>${button("Select agent", "menu", "menu", "button mobile")}</div>` : ""}`;
}
function runLabel(r) {
  const title = agent(r.target)?.name || "Research team";
  return [title, r.direction, stamp(r.at), r.id.slice(-5)]
    .filter(Boolean)
    .join(", ");
}
function evidenceBrief(s) {
  const hasFields =
    state.step === "evidence" && (!s.sources.length || !s.phenomenon);
  const details = hasFields
    ? []
    : [s.phenomenon, s.question].filter(Boolean).map(esc);
  if (!s.question && !hasFields)
    details.push(button("Add question", "question", "journal", "plain"));
  return `<div class="brief evidence-brief"><span>${details.join("<br>")}</span>
    ${button("Sources (" + s.sources.length + ")", "select", "sources", "plain", 'data-id="material"')}
    ${button("Add evidence", "add-evidence", "plus", "plain")}</div>`;
}
function needsReview(rounds) {
  return Object.values(rounds?.at(-1)?.checks ?? {}).some(
    (check) => check.decision === "revise",
  );
}
function runStatus(r) {
  return r.status === "complete" && needsReview(r.rounds)
    ? "Review needed"
    : r.status;
}
function selfChecks(rounds) {
  if (!rounds?.length) return "";
  const summary = needsReview(rounds)
    ? "Review open concerns"
    : "Agent self-check";
  const checks = rounds
    .map(
      (round) => `<h4>Round ${round.number}</h4>
    ${Object.entries(round.checks)
      .map(
        ([skill, check]) =>
          `<p><strong>${esc(skill)} (${esc(check.decision)})</strong><br>${esc(check.reason)}</p>`,
      )
      .join("")}`,
    )
    .join("");
  return `<details class="checks">
    <summary>${summary} (${rounds.length === 1 ? "1 round" : "2 rounds"})</summary>${checks}</details>`;
}
function findingActions(r, id, index) {
  const data = `data-id="${r.id}" data-index="${index}"`;
  if (id === "designer")
    return button("Open follow-up study", "follow", "plus", "button", data);
  if (ongoing() || r.explore || r.target !== id) return "";
  const links = [];
  if (id === "evidence")
    links.push(
      button(
        "Use in Analysis",
        "handoff",
        "analysis",
        "button",
        data + ' data-target="analysis"',
      ),
    );
  if (["evidence", "analysis", "induction"].includes(id))
    links.push(
      button(
        "Use in Abduction",
        "handoff",
        "theorist",
        "button",
        data + ' data-target="theorist"',
      ),
    );
  if (id === "theorist")
    links.push(
      button(
        "Use in Study Design",
        "handoff",
        "designer",
        "button",
        data + ' data-target="designer"',
      ),
    );
  return links.length ? `<div class="actions">${links.join("")}</div>` : "";
}
function runOutput(r) {
  const outputs = Object.entries(r.outputs)
    .map(([id, out]) => {
      const a = agent(id);
      return (
        `<h3>${r.explore ? "Potential sources" : esc(a.artifact)}</h3>` +
        out.result.items
          .map(
            (item, index) => `<article><h4>${esc(item[a.heading])}</h4>
    ${item.perspective ? `<p><strong>Suggested theoretical perspective</strong><br>${esc(item.perspective)}</p>` : ""}
    <p class="preserve">${esc(item[a.body])}</p>
    ${item.evidence.map((c) => `<button type="button" class="citation" data-act="source" data-id="${esc(c.source_id)}" data-quote="${esc(c.quote)}">“${esc(c.quote)}” <strong>${esc(c.source_id)}</strong></button>`).join("")}
    ${item.open_question ? `<p><strong>Open question</strong><br>${esc(item.open_question)}</p>` : ""}
    ${findingActions(r, id, index)}</article>`,
          )
          .join("")
      );
    })
    .join("");
  return `<div class="result"><div class="muted">${esc(runLabel(r))} (${esc(runStatus(r))})</div><p>${esc(r.question)}</p>
    ${r.approach ? `<p><strong>Analytical approach</strong><br>${esc(r.approach)}</p>` : ""}
    ${r.word_counts ? `<details><summary>Word counts</summary><p>Top 20 tokens, case-folded letter sequences across the selected sources.</p>${r.word_counts.map(([word, count]) => `<div>${esc(word)} (${count})</div>`).join("")}</details>` : ""}
    ${r.context ? `<p><strong>Researcher context</strong><br>${esc(r.context)}</p>` : ""}
    ${r.progression?.length ? `<p>${esc(r.progression.join(", "))}</p>` : ""}
    ${r.method?.lens && !["analysis", "induction", "evidence", "designer"].includes(r.target) ? `<p><strong>Lens</strong><br>${esc(r.method.lens)}</p>` : ""}
    ${r.focus ? `<p><strong>Researcher input</strong><br>${esc(r.focus)}</p>` : ""}
    ${r.session ? button("Inspect input result", "run", "link", "plain", `data-id="${r.session}"`) : ""}
    ${r.target === "twin" ? "<p><strong>Simulated response (pilot only)</strong></p>" : ""}
    ${r.review ? `<p><strong>Researcher interpretation</strong><br>${esc(r.review.interpretation)}</p>` : ""}
    ${r.error ? `<p role="alert">${esc(r.error)}</p>${r.manual && !ongoing() ? button("Retry this agent", "retry", "arrow", "button", `data-id="${r.id}"`) : ""}` : ""}
    ${selfChecks(r.rounds)}
    ${outputs}
    <div class="actions">
    ${r.status === "complete" && outputs ? button("What should I do next?", "guidance", "bubble", "button primary", `data-id="${r.id}"`) : ""}
    ${r.status === "complete" && !r.explore && state.workspace.agents.some((a) => a.id === r.target) && !ongoing() ? button("Refine with feedback", "refine", "journal", "button", `data-id="${r.id}"`) : ""}
    ${r.outputs.writer ? button("Download draft", "download", "down", "button", `data-id="runs/${r.id}/draft"`) : ""}
    </div>
  </div>`;
}
function belongsToAgent(r, id) {
  return (
    r.target === id ||
    r.outputs[id] ||
    (id === "analysis" && r.target === "induction")
  );
}
function agentPanel(a) {
  const results = (state.study?.runs || [])
    .filter((r) => belongsToAgent(r, a.id))
    .reverse();
  const busy = ongoing();
  const skills = Object.entries(a.skills);
  const info = skills.length
    ? `<details class="skills"><summary>Skills &amp; self-check</summary>
    ${skills.map(([skill, instruction]) => `<p><strong>${esc(skill)}</strong><br>${esc(instruction)}</p>`).join("")}
    <small>This agent checks its draft against each skill. It can revise once and flags any remaining concerns for you.</small></details>`
    : "";
  let panel;
  if (busy) {
    panel = `${setupHeader()}<p class="working" role="status">${icon("clock")} <strong>${esc(agent(busy.target)?.name)}</strong> ${esc(busy.phase || "Working")}…</p>`;
  } else if (a.id === "evidence") {
    panel =
      evidenceIntro() +
      (state.study?.sources.length ? researchForm(a) : evidenceForm(true));
  } else {
    panel = researchForm(a);
  }
  return `${panel}
    ${state.study ? evidenceBrief(state.study) + info : ""}
   ${results.length ? `<h2>Results</h2>${results.map((r, i) => (i === 0 ? runOutput(r) : runRow(r))).join("")}` : ""}`;
}
function runRow(r) {
  return button(
    `${runLabel(r)} (${runStatus(r)})`,
    "run",
    "journal",
    "row",
    `data-id="${r.id}"`,
  );
}
function render() {
  if (state.study && state.step !== "material") {
    try {
      sessionStorage.setItem("cq-agent-" + state.study.id, state.step);
    } catch {}
  }
  navigation();
  $("page").innerHTML =
    state.step === "material" ? material() : agentPanel(agent(state.step));
  restoreForm();
}
function framework() {
  const groups = state.workspace.framework
    .map((p, index) => {
      const links = p.roles
        .map((id) =>
          button(agent(id).name, "select", id, "button", `data-id="${id}"`),
        )
        .join("");
      const controls = p.group
        ? `<details><summary class="button">${icon(index === 3 ? "curator" : "people")}${esc(p.group)}</summary><div class="actions">${links}</div></details>`
        : `<div class="actions">${links}</div>`;
      return `<section><h3>${esc(p.title)}</h3><p>${esc(p.purpose)}</p>${controls}</section>`;
    })
    .join("");
  dialog(
    "ContempQual: Research Framework",
    `<figure><figcaption>Researcher</figcaption><div class="branches"><p>Direct the inquiry, contribute insights, and evaluate findings.</p>${groups}</div></figure><small>Based on the five recommendations in <i>Contemporary Qualitative Consumer Research: A Forward-Looking Agenda</i>.</small>`,
  );
}
function journal() {
  const s = state.study;
  dialog(
    "Research journal",
    `<div class="actions">${button("Study report", "download", "down", "button", 'data-id="report"')}${button("JSON audit", "download", "down", "button", 'data-id="audit"')}</div>
  <h3>Agent results</h3>${s.runs.slice().reverse().map(runRow).join("") || "<p>No runs yet.</p>"}<h3>Study history</h3>${s.journal
    .slice()
    .reverse()
    .map(
      (e) =>
        `<p><small>${stamp(e.at)}, ${esc(e.actor)}</small>${esc(e.text)}</p>`,
    )
    .join("")}`,
  );
}
async function choose(id) {
  displayStudy(await request("/api/studies/" + id));
}
function displayStudy(study) {
  drafts.clear();
  state.study = study;
  state.step =
    study.entry_agent === "induction"
      ? "analysis"
      : study.entry_agent || "material";
  try {
    const last = sessionStorage.getItem("cq-agent-" + study.id);
    if (state.workspace.agents.some((a) => a.id === last)) state.step = last;
  } catch {}
  rememberStudy(study);
  render();
}
function rememberStudy(study) {
  try {
    sessionStorage.setItem("cq-study-" + sessionId, study.id);
  } catch {}
}
async function refresh(poll = false) {
  const current = state.study;
  const updated = await request(apiRoot());
  if (state.study !== current) return;
  if (poll && JSON.stringify(updated) === JSON.stringify(current)) return;
  state.study = updated;
  const brief = document.querySelector(".evidence-brief");
  if (
    brief &&
    document.querySelector('#page form[data-form="runs"][data-edited]') &&
    !ongoing()
  ) {
    brief.outerHTML = evidenceBrief(updated);
    navigation();
    return;
  }
  if (poll && document.querySelector("#page form[data-edited]")) {
    navigation();
    return;
  }
  render();
}
document.addEventListener("input", (event) => {
  const form = event.target.closest("form[data-form]");
  if (form) {
    form.dataset.edited = "true";
    delete form.dataset.requestId;
  }
});
async function clickAction(el) {
  const { act, id, quote, index } = el.dataset;
  const s = state.study,
    w = state.workspace;
  if (act === "menu") return menuOpener ? closeMenu() : openMenu(el);
  if (act === "guide") {
    closeMenu();
    return guidedExample();
  }
  if (act === "guidance") return showGuidance(s.runs.find((r) => r.id === id));
  if (act === "existing" || act === "findings" || act === "previous")
    return pickMaterial(act);
  if (act === "pick-session") return pickMaterial(el.dataset.mode, id);
  if (act === "pick-study")
    return pickMaterial(el.dataset.mode, el.dataset.session, id);
  if (act === "import") return applyPicker("findings", null, id, Number(index));
  if (act === "clear-selection") {
    if (el.form.selection.suggested)
      suggestInput(el.form, state.step === "designer" ? s.question : "");
    el.form.selection = {};
    el.form.dispatchEvent(new Event("input", { bubbles: true }));
    showSelection(el.form);
    return;
  }
  if (act === "explore") {
    const fields = el.form.elements;
    return form(
      "Explore potential sources",
      phenomenonFields(fields.phenomenon?.value, fields.question?.value) +
        area("Source preferences (optional)", "focus", 2000, "", false),
      "Suggest sources",
      "explore",
    );
  }
  if (act === "upload") el.form.querySelector('input[type="file"]').click();
  if (act === "add-evidence") dialog("Add evidence", evidenceForm());
  if (act === "close") return $("modal").close();
  if (act === "select") {
    $("modal").close();
    const fromMenu = Boolean(menuOpener);
    closeMenu();
    rememberForm();
    state.step = id;
    render();
    if (el.dataset.guidance) {
      const form = document.querySelector("#page form[data-form=runs]");
      if (form) {
        form.selection.advice = el.dataset.guidance;
        form.dataset.edited = "true";
        showSelection(form);
      }
    }
    if (fromMenu) $("page").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  if (act === "framework") framework();
  if (act === "journal") journal();
  if (act === "session")
    dialog("Your sessions", sessionPicker(await request("/api/sessions")));
  if (act === "studies") {
    const current = await request("/api/workspace");
    dialog(
      "Studies",
      button("New study", "new", "plus", "button primary") +
        current.studies
          .map((st) =>
            button(st.title, "study", "journal", "row", `data-id="${st.id}"`),
          )
          .join(""),
    );
  }
  if (act === "new") {
    drafts.clear();
    state.study = null;
    if (!w.agents.some((a) => a.id === state.step)) state.step = "evidence";
    $("modal").close();
    render();
  }
  if (act === "study") {
    await choose(id);
    $("modal").close();
  }
  if (act === "role")
    form(
      "Researcher role",
      fieldSelect("Role", "researcher_role", w.roles, s.researcher_role),
      "Save role",
      "role",
    );
  if (act === "title")
    form(
      "Edit title",
      input("Study title", "title", 140, s.title),
      "Save title",
      "title",
    );
  if (act === "question")
    form(
      s.question ? "Revise question" : "Add question",
      area("Research question", "question", 2000, s.question) +
        (s.question ? area("Reason for revision", "reason", 1500) : ""),
      "Save question",
      "question",
    );
  if (act === "source") {
    const src = s.sources.find((x) => x.id === id);
    const pos = quote ? src.text.indexOf(quote) : -1;
    const content =
      pos < 0
        ? esc(src.text)
        : esc(src.text.slice(0, pos)) +
          "<mark>" +
          esc(quote) +
          "</mark>" +
          esc(src.text.slice(pos + quote.length));
    dialog(
      src.title,
      `<p>${esc(src.kind)}, ${esc(src.provenance)}</p><p>${esc(src.context)}</p>${src.url ? `<a href="${esc(src.url)}" target="_blank" rel="noopener noreferrer">Original page</a>` : ""}<p class="preserve">${content}</p>`,
    );
  }
  if (act === "run")
    dialog("Analysis result", runOutput(s.runs.find((r) => r.id === id)));
  if (act === "refine" || act === "handoff") {
    const prior = s.runs.find((r) => r.id === id);
    $("modal").close();
    rememberForm();
    state.step = act === "handoff" ? el.dataset.target : prior.target;
    if (act === "refine") drafts.delete(state.step);
    render();
    if (act === "handoff") useFinding(prior, Number(index));
    else refine(prior);
    window.scrollTo(0, 0);
  }
  if (act === "download") {
    const response = await apiFetch(apiRoot() + "/" + id);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await response.blob());
    link.download =
      id === "audit"
        ? "contempqual-audit.json"
        : id === "report"
          ? "contempqual-study.md"
          : "contempqual-draft.md";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  if (act === "retry" || act === "follow") {
    const path = apiRoot() + "/runs/" + id;
    if (act === "retry") {
      await request(path + "/retry", {});
      await refresh();
    } else {
      const child = await request(path + "/follow-up", {
        index: Number(index),
      });
      await choose(child.id);
    }
    $("modal").close();
  }
}
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-act]");
  if (el) clickAction(el).catch((err) => toast(err.message));
  if (!e.target.closest("#sidebar,[data-act=menu]")) closeMenu();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeMenu();
});
async function fileText(file) {
  if (!/\.(docx|txt|md|csv)$/i.test(file.name))
    throw Error("Choose a DOCX, TXT, MD or CSV file.");
  if (file.size > 5000000)
    throw Error("Choose a file up to 5 MB or paste an excerpt.");
  const text = /\.docx$/i.test(file.name)
    ? (await request("/api/word-text", file)).text
    : await file.text();
  if (!text.trim()) throw Error("This file contains no readable text.");
  if (text.includes("\u0000") || text.includes("\uFFFD"))
    throw Error("Save this file as UTF-8 or paste the text instead.");
  return text;
}
async function loadEvidence(input) {
  const form = input.form;
  const files = Array.from(input.files);
  if (!files.length) return;
  input.value = "";
  const field = form.elements.text;
  const error = form.querySelector(".form-error");
  const status = form.querySelector(".file-picker span");
  const submit = form.querySelector('[type="submit"]');
  const upload = form.querySelector('[data-act="upload"]');
  error.textContent = "";
  if (field.value.trim()) {
    error.textContent =
      "Save or clear the current text before loading another source.";
    return;
  }
  submit.disabled = upload.disabled = field.readOnly = true;
  status.textContent = "Reading files…";
  try {
    if (files.length + (state.study?.sources.length || 0) > 24)
      throw Error("A study supports up to 24 sources.");
    const texts = [];
    for (const file of files) texts.push(await fileText(file));
    field.value = texts[0];
    if (!form.elements.title.value.trim())
      form.elements.title.value = files[0].name.slice(0, 140);
    form.querySelector(".more-files").innerHTML = files
      .slice(1)
      .map(
        (file, i) =>
          `<label class="formfield">${esc(file.name)}<textarea required data-title="${esc(file.name.slice(0, 140))}">${esc(texts[i + 1])}</textarea></label>`,
      )
      .join("");
    field.dispatchEvent(new Event("input", { bubbles: true }));
    status.textContent = files[0].name;
    if (texts.join("").length > Number(field.dataset.limit))
      error.textContent =
        "Shorten the text to " +
        field.dataset.limit +
        " characters before saving.";
  } catch (err) {
    status.textContent = "DOCX, TXT, MD or CSV";
    error.textContent = err.message;
  } finally {
    submit.disabled = upload.disabled = field.readOnly = false;
  }
}
document.addEventListener("change", (e) => {
  if (e.target.type === "file") return loadEvidence(e.target);
  if (e.target.name === "approach") showOtherMethods(e.target);
  if (e.target.name === "theory_mode") showTheoryInput(e.target.form);
});
async function submit(f) {
  const fields = new FormData(f),
    data = Object.fromEntries(fields);
  const type = f.dataset.form;
  if (type === "guide") return revealInterview(f);
  if (f.id === "create-session")
    return openSession((await request("/api/sessions", data)).id);
  if (type === "existing" || type === "previous")
    return applyPicker(type, fields.getAll("selected"));
  if (type === "runs") return startResearch(f, data, fields);
  if (type === "explore") {
    const entry = document.querySelector("#page form.entry");
    if (entry) {
      for (const name of ["phenomenon", "question"]) {
        if (entry.elements[name] && name in data)
          entry.elements[name].value = data[name];
      }
    }
    rememberForm();
    await startResearch(f, { ...data, explore: true }, fields);
    $("modal").close();
    return;
  }
  if (type === "sources" || type === "new") {
    const limit = Number(f.elements.text.dataset.limit);
    const extra = Array.from(f.querySelectorAll(".more-files textarea"));
    if (
      data.text.length + extra.reduce((n, field) => n + field.value.length, 0) >
      limit
    )
      throw Error(
        "Shorten the text to " + limit + " characters before saving.",
      );
    if (type === "new") data.agent = state.step;
    f.dataset.requestId ??= crypto.randomUUID();
    data.request_id = f.dataset.requestId;
    if (extra.length) {
      data.sources = [
        { ...data },
        ...extra.map((field, i) => ({
          title: field.dataset.title,
          text: field.value,
          kind: data.kind,
          provenance: data.provenance,
          context: data.context,
          request_id: data.request_id + "-" + i,
        })),
      ];
      delete data.text;
    }
    f.querySelector(".form-error").textContent = "";
    const path = type === "new" ? "/api/evidence" : apiRoot() + "/sources";
    let saved;
    try {
      saved = await request(path, data);
    } catch (error) {
      if (error.status && error.status < 500) throw error;
      await new Promise((resolve) => setTimeout(resolve, 1500));
      if (!f.isConnected || f.dataset.requestId !== data.request_id) return;
      saved = await request(path, data);
    }
    if (!f.isConnected || f.dataset.requestId !== data.request_id) return;
    if (f.classList.contains("entry")) drafts.delete("evidence");
    else rememberForm();
    const selection = drafts.get(state.step)?.selection;
    if (type === "new") {
      setSession(saved.session_id, saved.session_name);
      state.study = saved.study;
      rememberStudy(saved.study);
    } else {
      state.study = await request(apiRoot());
      if (selection?.sources)
        selection.sources.push(...[saved].flat().map((src) => src.id));
    }
    $("modal").close();
    render();
    toast("Evidence saved in " + state.workspace.session_name + ".");
    return;
  } else {
    await request(apiRoot() + "/" + type, data);
  }
  $("modal").close();
  await refresh();
}
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const submitter = e.submitter;
  if (submitter?.disabled) return;
  if (submitter) submitter.disabled = true;
  try {
    await submit(f);
  } catch (err) {
    const error = f.querySelector(".form-error");
    if (error) error.textContent = err.message;
    else toast(err.message);
  } finally {
    if (submitter) submitter.disabled = false;
  }
});
async function init() {
  const w = await request("/api/workspace");
  state.workspace = w;
  let last;
  if (sessionId) {
    try {
      last = sessionStorage.getItem("cq-study-" + sessionId);
    } catch {}
  }
  if (w.studies.length)
    await choose(w.studies.find((s) => s.id === last)?.id || w.studies[0].id);
  else render();
  let polling = false;
  let lastPoll = 0;
  setInterval(async () => {
    if (!state.study || polling || document.hidden) return;
    if (!ongoing() && Date.now() - lastPoll < 15000) return;
    lastPoll = Date.now();
    polling = true;
    try {
      await refresh(true);
    } catch (err) {
      toast(err.message);
    } finally {
      polling = false;
    }
  }, 1800);
}
init().catch((err) => {
  if (sessionId && err.status === 404) {
    location.replace(location.pathname + location.search);
    return;
  }
  $("page").innerHTML =
    `<p role="alert">${esc(err.message)}</p><a href="/">Return to the workspace</a>`;
});
