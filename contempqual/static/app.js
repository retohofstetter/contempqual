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
const state = { workspace: null, study: null, step: "material" };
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
async function apiFetch(path, data, selectedSession = sessionId) {
  const headers = {};
  if (selectedSession && path !== "/api/sessions")
    headers["X-CQ-Session"] = selectedSession;
  const options = { headers };
  if (data !== undefined) {
    options.method = "POST";
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  if (!response.ok) {
    const result = await response.json();
    throw Error(result.error || `Request failed (${response.status})`);
  }
  return response;
}
async function request(path, data) {
  return (await apiFetch(path, data)).json();
}
function openSession(id) {
  if (!validSessionId.test(id)) throw Error("Enter a valid session ID.");
  const hash = "#session=" + id;
  if (location.hash === hash) location.reload();
  else location.hash = hash;
}
window.addEventListener("hashchange", () => location.reload());
window.addEventListener("pageshow", (event) => {
  if (event.persisted && !sessionId) location.reload();
});

function rememberSession(id) {
  try {
    localStorage.setItem("cq-session-" + id, "1");
  } catch {
    /* The session link also works when browser storage is unavailable. */
  }
}

function rememberedIds(storageName, prefix) {
  try {
    return Object.keys(window[storageName])
      .filter((key) => key.startsWith(prefix))
      .map((key) => key.slice(prefix.length))
      .filter((id) => validSessionId.test(id));
  } catch {
    return [];
  }
}

async function sessionDirectory() {
  const listed = await request("/api/sessions");
  // Older clients kept just the selected study in the tab, keyed by its session ID.
  const known = new Set([
    ...rememberedIds("localStorage", "cq-session-"),
    ...rememberedIds("sessionStorage", "cq-study-"),
  ]);
  for (const { id } of listed) known.delete(id);
  const local = await Promise.all(
    Array.from(known, async (id) => {
      try {
        const response = await apiFetch("/api/workspace", undefined, id);
        const workspace = await response.json();
        rememberSession(id);
        return {
          id,
          name:
            workspace.session_name ||
            workspace.studies[0]?.title ||
            "Session " + id.slice(0, 8),
          local: true,
        };
      } catch {
        return null;
      }
    }),
  );
  return [...local.filter(Boolean), ...listed];
}
let toastTimer;
function toast(text) {
  $("toast").textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("toast").textContent = ""), 5500);
}
function dialog(title, html) {
  $("dialog-body").innerHTML =
    `<div class="dialog-head"><h2 id="dialog-title">${esc(title)}</h2>${button("", "close", "close", "iconbtn", 'aria-label="Close dialog"')}</div>${html}`;
  if (!$("modal").open) $("modal").showModal();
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
    ({ id, name, local }) =>
      `<a class="session-row" href="#session=${esc(id)}"><strong>${esc(name)}</strong><span>${local ? "Saved in this browser · " : ""}${id === sessionId ? "Current" : "Join"} ${icon("chev")}</span></a>`,
  );
  return `<form class="create-session" id="create-session"><label class="formfield">Session name<input name="name" placeholder="Name your session" maxlength="80"></label><button type="submit" class="button primary">Create session</button></form>
    <p class="micro muted">New sessions are public. Anyone can join and edit their studies.</p>
    <h3>Join a session</h3>${rows.length ? `<div class="directory-list">${rows.join("")}</div>` : "<p class='muted'>No sessions listed yet.</p>"}
    <details><summary>Open by session ID</summary><form id="open-session"><label class="formfield">Session ID<input name="session" required spellcheck="false" autocapitalize="none"></label><button type="submit" class="smallbtn">Open session</button></form></details>`;
}
function fieldSelect(label, name, options, selected = "", required = true) {
  return `<label class="formfield">${label}<select name="${name}" ${required ? "required" : ""}>${options
    .map((option) => {
      const [value, text] = Array.isArray(option) ? option : [option, option];
      return `<option value="${esc(value)}" ${value === selected ? "selected" : ""}>${esc(text)}</option>`;
    })
    .join("")}</select></label>`;
}
const stepButton = (label, id, symbol) =>
  button(
    label,
    "select",
    symbol,
    "nav-item",
    `data-id="${id}" ${state.step === id ? 'aria-current="step"' : ""}`,
  );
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
  let html = "<h3>Research steps</h3>";
  for (const [index, a] of w.agents.entries()) {
    const active = ongoing()?.active.includes(a.id);
    const done = s?.runs.some((r) => r.outputs[a.id]);
    html += `<button type="button" class="nav-item step ${active ? "active-box" : ""}" data-act="select" data-id="${a.id}" ${state.step === a.id ? 'aria-current="step"' : ""}>
      <span class="number">${index + 1}</span><span><strong>${esc(a.name)}</strong><small>${esc(a.stage)}</small></span>
      ${active ? icon("clock") : done ? icon("check") : ""}</button>`;
  }
  if (s)
    html += `<details class="tools" ${w.tools.some((a) => a.id === state.step) ? "open" : ""}>
    <summary>Study tools</summary>${w.tools.map((a) => stepButton(a.name, a.id, a.id)).join("")}</details>`;
  $("sidebar").innerHTML =
    `<div class="brandrow"><a href="/" class="brand">ContempQual</a>${button("", "menu", "close", "iconbtn mobile", 'aria-label="Close menu"')}</div><nav aria-label="Research steps">${html}</nav>`;
  if (menuOpener) $("sidebar").querySelector("[data-act=menu]").focus();
  $("topbar").innerHTML =
    `${button("", "menu", "menu", "iconbtn mobile", 'aria-label="Research steps"')}${button(w.session_name && w.session_name !== s?.title ? w.session_name : "Sessions", "session", "folder", "plain session")}
     ${sessionId ? `<span class="separator">/</span>${button(s?.title || "Studies", "studies", "chev", "plain study")}` : ""}
     <div class="spacer"></div>${button("Framework", "framework", "framework", "plain")}${s ? button("Journal", "journal", "journal", "plain") : ""}`;
}
function header(stage, title, description) {
  const label = stage ? `<div class="eyebrow">${esc(stage)}</div>` : "";
  return `${label}<h1>${esc(title)}</h1>${description ? `<p class="lede">${esc(description)}</p>` : ""}`;
}
function setupHeader() {
  const selected = agent(state.step);
  return selected
    ? header(selected.name, selected.stage, selected.task) +
        "<small>Save your study to run this agent.</small>"
    : header(
        "New study",
        "Describe the phenomenon",
        "Start with a question and a passage from an interview, observation or other source.",
      );
}
function setup() {
  const w = state.workspace;
  return `<div class="intro"><div>${setupHeader()}</div><img src="/fieldwork.webp" alt=""></div>
  <form class="sheet" data-form="new">
    ${input("Study title", "title", 140)}
    ${area("Research question", "question", 2000)}
    ${area("Source text (optional)", "material", 18000, "", false)}
    <div class="pair">${fieldSelect("Source type", "kind", w.kinds, "Document")}${fieldSelect("Provenance", "provenance", w.provenance)}</div>
    <details><summary>Researcher role</summary>${fieldSelect("Role", "researcher_role", w.roles)}</details>
    <div class="end"><span class="muted">${sessionId ? (w.session_name ? "Anyone in this public session can read and edit the study." : "Shared by session link.") : "Creates a public session. Anyone can read and edit the study."}</span><button class="button primary" type="submit">${sessionId ? "Save study" : "Create public study"} ${icon("arrow")}</button></div>
  </form>
  ${!sessionId ? button("Join an existing session", "session", "folder", "plain") : ""}`;
}
function sourceRow(src) {
  return `<button type="button" class="row" data-act="source" data-id="${src.id}"><span class="tag">${src.id}</span><span><strong>${esc(src.title)}</strong><small>${esc(src.kind)} · ${esc(src.provenance)}</small></span>${icon("chev")}</button>`;
}
function material() {
  const s = state.study,
    w = state.workspace;
  return `${header("", s.title, s.question)}
  <div class="actions">${button("Edit question", "question", "journal")}${button(s.researcher_role, "role", "team")}</div>
  ${
    s.parent
      ? `<details><summary>Previous study · ${esc(s.parent.title)}</summary>
    <p>${esc(s.parent.interpretation)}</p><p>${esc(s.parent.plan?.design)}</p>
    ${button("Open previous study", "study", "link", "plain", `data-id="${s.parent.id}"`)}</details>`
      : ""
  }
  <div class="section"><h2>Source material</h2><span class="muted">${s.sources.length} / 24 sources</span></div>
  ${s.sources.map(sourceRow).join("")}
  <details class="source-form" ${s.sources.length ? "" : "open"}><summary>Add a source</summary><form data-form="sources" class="sheet">
    ${area("Add information about the phenomenon", "text", 18000)}
    <div class="pair">${input("Source title", "title", 140)}<label class="formfield">Source type<select name="kind">${w.kinds.map((k) => `<option>${esc(k)}</option>`).join("")}<option disabled>Voice (planned)</option><option disabled>Video (planned)</option></select></label></div>
    <div class="pair">${fieldSelect("Provenance", "provenance", w.provenance)}<label class="formfield">Context or origin (optional)<input name="context" maxlength="600"></label></div>
    <div class="end"><span class="muted">${18000 - s.sources.reduce((n, x) => n + x.text.length, 0)} characters available</span><button class="button primary" type="submit">${icon("plus")} Add source</button></div>
  </form></details>
  ${s.sources.length ? `<div class="end"><span class="muted">Choose any agent to start.</span>${button("Select agent", "menu", "menu", "button mobile")}</div>` : ""}`;
}
function runLabel(r) {
  const title = agent(r.target)?.name || "Research team";
  return [title, r.direction, stamp(r.at), r.id.slice(-5)]
    .filter(Boolean)
    .join(" · ");
}
function eligible(a) {
  return state.study.runs
    .filter((r) => {
      if (!["complete", "review"].includes(r.status)) return false;
      if (a.id === "writer")
        return !["writer", "twin", "curator"].includes(r.target);
      return r.target === a.id || a.inputs.some((id) => r.outputs[id]);
    })
    .reverse();
}
function inputFields(a) {
  const s = state.study;
  if (!s.sources.length && a.id !== "curator")
    return `<p>Add text about the phenomenon before running this agent.</p>${button("Add material", "select", "plus", "button", 'data-id="material"')}`;
  let fields = "";
  if (a.id === "writer" || Object.keys(a.skills).length) {
    const options = eligible(a).map((r) => [r.id, runLabel(r)]);
    const optional = a.id !== "writer";
    if (optional)
      fields += `<div class="brief">${esc(s.question)} ${button("Sources (" + s.sources.length + ")", "select", "sources", "plain", 'data-id="material"')}</div>`;
    if (!options.length && !optional) {
      return "<p>Run a research agent first, then select its result here.</p>";
    }
    if (options.length) {
      options.unshift([
        "",
        optional ? "Current sources only" : "Choose a result…",
      ]);
      fields += fieldSelect(
        optional ? "Evidence base" : "Analysis session",
        "session",
        options,
        "",
        !optional,
      );
      fields += `<div id="input-summary" class="muted"></div>`;
    }
  } else if (a.id !== "twin") {
    fields += `<div class="brief">${icon("sources")} ${s.sources.length} sources ${button("View material", "select", "chev", "plain", 'data-id="material"')}</div>`;
  }
  if (a.id === "curator" && state.workspace.provider === "OpenAI")
    fields += `<label class="choice"><input type="checkbox" name="search"> Search public pages for excerpts using the study title and question</label>`;
  if (a.id === "theorist") {
    fields += `<div class="pair">${fieldSelect("Direction", "direction", [
      ["Divergence", "Divergence · seek rivals"],
      ["Convergence", "Convergence · combine accounts"],
    ])}
      <label class="formfield">Enabling theory (optional)<input name="lens" maxlength="1000" placeholder="Phenomenon-centered by default" value="${esc(s.method.lens)}"></label></div>`;
  }
  if (a.id === "designer")
    fields += area(
      "What have you learned, and what remains unclear?",
      "interpretation",
      3000,
    );
  if (a.id === "twin") {
    const interviews = s.sources.filter(
      (x) => x.kind === "Interview" && x.provenance === "Empirical material",
    );
    if (!interviews.length)
      return `<p>Add a consented US interview to pilot a question.</p>${button("Add interview", "select", "plus", "button", 'data-id="material"')}`;
    fields +=
      fieldSelect(
        "Digital Twins (US Sample)",
        "source_id",
        interviews.map((src) => [src.id, src.title]),
      ) +
      `<label class="choice"><input type="checkbox" name="consent" required>I confirm this US participant consented to AI simulation.</label>`;
  }
  if (a.id === "writer")
    fields += `<fieldset><legend>Manuscript sections</legend>${state.workspace.sections.map((section) => `<label class="choice"><input type="checkbox" name="sections" value="${section}">${section}</label>`).join("")}</fieldset><small>* The Writing Agent drafts the selected sections from the analysis session you choose.</small>`;
  const prompt =
    a.id === "twin" ? "Pilot question" : "Instructions or feedback (optional)";
  return (
    fields +
    area(prompt, "focus", 2000, "", a.id === "twin") +
    `<div class="end"><span class="muted">${state.workspace.ready ? "" : "Connect a model provider to run agents."}</span><button class="button primary" type="submit" ${state.workspace.ready ? "" : "disabled"}>Run ${esc(a.name)} ${icon("arrow")}</button></div>`
  );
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
  const summary = needsReview(rounds) ? "Review needed" : "Agent self-check";
  const checks = rounds
    .map(
      (round) => `<h4>Round ${round.number}</h4>
    ${Object.entries(round.checks)
      .map(
        ([skill, check]) =>
          `<p><strong>${esc(skill)} · ${esc(check.decision)}</strong><br>${esc(check.reason)}</p>`,
      )
      .join("")}`,
    )
    .join("");
  return `<details class="checks">
    <summary>${summary} · ${rounds.length === 1 ? "1 round" : "2 rounds"}</summary>${checks}</details>`;
}
function runOutput(r) {
  const outputs = Object.entries(r.outputs)
    .map(([id, out]) => {
      const a = agent(id);
      return (
        `<h3>${esc(a.artifact)}</h3>` +
        out.result.items
          .map(
            (
              item,
              index,
            ) => `<article><h4>${esc(item[a.heading])}</h4><p class="preserve">${esc(item[a.body])}</p>
    ${item.evidence.map((c) => `<button type="button" class="citation" data-act="source" data-id="${esc(c.source_id)}" data-quote="${esc(c.quote)}">“${esc(c.quote)}” <strong>${esc(c.source_id)}</strong></button>`).join("")}
    ${id === "designer" ? button("Open follow-up study", "follow", "plus", "button", `data-id="${r.id}" data-index="${index}"`) : ""}</article>`,
          )
          .join("")
      );
    })
    .join("");
  return `<div class="result"><div class="muted">${esc(runLabel(r))} · ${esc(runStatus(r))}</div><p>${esc(r.question)}</p>
    ${r.method?.lens && !["induction", "evidence"].includes(r.target) ? `<p>Lens · ${esc(r.method.lens)}</p>` : ""}
    ${r.focus ? `<p>Researcher input · ${esc(r.focus)}</p>` : ""}
    ${r.session ? button("Inspect input result", "run", "link", "plain", `data-id="${r.session}"`) : ""}
    ${r.target === "twin" ? "<p><strong>Simulated response · Pilot only</strong></p>" : ""}
    ${r.review ? `<p>Researcher interpretation · ${esc(r.review.interpretation)}</p>` : ""}
    ${r.error ? `<p role="alert">${esc(r.error)}</p>${r.manual && !ongoing() ? button("Retry this agent", "retry", "arrow", "button", `data-id="${r.id}"`) : ""}` : ""}
    ${selfChecks(r.rounds)}
    ${outputs}
    ${r.status === "complete" && state.workspace.agents.some((a) => a.id === r.target) && !ongoing() ? button("Refine with feedback", "refine", "journal", "button", `data-id="${r.id}"`) : ""}
    ${r.outputs.writer ? button("Download draft", "download", "down", "button", `data-id="runs/${r.id}/draft"`) : ""}
  </div>`;
}
function agentPanel(a) {
  const results = state.study.runs
    .filter((r) => r.target === a.id || r.outputs[a.id])
    .reverse();
  const busy = ongoing();
  const skills = Object.entries(a.skills);
  const info = skills.length
    ? `<details class="skills"><summary>Skills &amp; self-check</summary>
    ${skills.map(([skill, instruction]) => `<p><strong>${esc(skill)}</strong> · ${esc(instruction)}</p>`).join("")}
    <small>This agent checks its draft against each skill. It can revise once and flags any remaining concerns for you.</small></details>`
    : "";
  return `${header(a.stage, a.name, a.task)}${info}
   ${busy ? `<p class="working" role="status">${icon("clock")} ${esc(agent(busy.target)?.name)} · ${esc(busy.phase || "Working")}…</p>` : `<form class="sheet" data-form="runs">${inputFields(a)}</form>`}
   ${results.length ? `<h2>Results</h2>${results.map((r, i) => (i === 0 ? runOutput(r) : runRow(r))).join("")}` : ""}`;
}
function runRow(r) {
  return button(
    runLabel(r) + " · " + runStatus(r),
    "run",
    "journal",
    "row",
    `data-id="${r.id}"`,
  );
}
function render() {
  navigation();
  $("page").innerHTML = !state.study
    ? setup()
    : state.step === "material"
      ? material()
      : agentPanel(agent(state.step));
}
function framework() {
  const groups = state.workspace.framework
    .map(
      (p) =>
        `<section><h3>${esc(p.title)}</h3><p>${esc(p.purpose)}</p><div class="actions">${p.roles.map((id) => button(agent(id).name, "select", id, "button " + (ongoing()?.active.includes(id) ? "active-box" : ""), `data-id="${id}"`)).join("")}</div></section>`,
    )
    .join("");
  dialog(
    "Multi-Agent Architecture for ContempQual",
    `<figure><figcaption>Researcher</figcaption><div class="branches">${groups}</div></figure><small>Agent assignments based on the five recommendations in <i>Contemporary Qualitative Consumer Research: A Forward-Looking Agenda</i>.</small>`,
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
        `<p><small>${stamp(e.at)} · ${esc(e.actor)}</small>${esc(e.text)}</p>`,
    )
    .join("")}`,
  );
}
async function choose(id) {
  const study = await request("/api/studies/" + id);
  state.study = study;
  state.step = "material";
  try {
    sessionStorage.setItem("cq-study-" + sessionId, id);
  } catch {}
  render();
}
async function refresh(poll = false) {
  const current = state.study;
  const updated = await request(apiRoot());
  if (state.study !== current) return;
  if (poll && JSON.stringify(updated) === JSON.stringify(current)) return;
  state.study = updated;
  if (poll && document.querySelector("#page form[data-edited]")) {
    navigation();
    return;
  }
  render();
}
document.addEventListener("input", (event) => {
  const form = event.target.closest("#page form");
  if (form) form.dataset.edited = "true";
});
async function clickAction(el) {
  const { act, id, quote, index } = el.dataset;
  const s = state.study,
    w = state.workspace;
  if (act === "menu") return menuOpener ? closeMenu() : openMenu(el);
  if (act === "close") return $("modal").close();
  if (act === "select") {
    $("modal").close();
    const fromMenu = Boolean(menuOpener);
    closeMenu();
    state.step = id;
    if (s) render();
    else {
      navigation();
      $("page").querySelector(".intro>div").innerHTML = setupHeader();
    }
    if (fromMenu) $("page").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  if (act === "framework") framework();
  if (act === "journal") journal();
  if (act === "session") {
    const sessions = await sessionDirectory();
    const publish =
      sessionId && !w.session_name
        ? `<form id="publish-session">${input("Public session name", "name", 80)}<button class="button">List publicly</button></form>`
        : "";
    dialog(
      "Research sessions",
      `${sessionId ? button("Copy session link", "copy", "link") + publish : ""}${sessionPicker(sessions)}`,
    );
  }
  if (act === "copy") {
    await navigator.clipboard.writeText(location.href);
    toast("Session link copied.");
  }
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
    state.study = null;
    state.step = "material";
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
  if (act === "question")
    form(
      "Revise question",
      area("Research question", "question", 2000, s.question) +
        area("Reason for revision", "reason", 1500),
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
      `<p>${esc(src.kind)} · ${esc(src.provenance)}</p><p>${esc(src.context)}</p>${src.url ? `<a href="${esc(src.url)}" target="_blank" rel="noopener noreferrer">Original page</a>` : ""}<p class="preserve">${content}</p>`,
    );
  }
  if (act === "run")
    dialog("Analysis result", runOutput(s.runs.find((r) => r.id === id)));
  if (act === "refine") {
    const prior = s.runs.find((r) => r.id === id);
    $("modal").close();
    state.step = prior.target;
    render();
    const fields = document.querySelector('form[data-form="runs"]').elements;
    fields.session.value = id;
    fields.session.dispatchEvent(new Event("change", { bubbles: true }));
    if (fields.direction)
      fields.direction.value = prior.direction || "Divergence";
    if (fields.lens) fields.lens.value = prior.method?.lens || "";
    if (fields.interpretation)
      fields.interpretation.value = prior.review?.interpretation || "";
    fields.namedItem("focus").focus();
    fields.namedItem("focus").scrollIntoView({ block: "center" });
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
document.addEventListener("change", (e) => {
  if (e.target.name !== "session" || !$("input-summary")) return;
  const r = state.study.runs.find((x) => x.id === e.target.value);
  $("input-summary").innerHTML = r
    ? `${esc(r.question)} · ${r.source_ids.length} original sources ${button("Inspect result", "run", "link", "plain", `data-id="${r.id}"`)}
       ${needsReview(r.rounds) ? "<strong>Review the open concerns in this result.</strong>" : ""}`
    : "";
});
async function submit(f) {
  const fields = new FormData(f),
    data = Object.fromEntries(fields);
  const type = f.dataset.form;
  if (f.id === "open-session") return openSession(data.session.trim());
  if (f.id === "publish-session") {
    await request("/api/sessions/publish", data);
    return location.reload();
  }
  if (f.id === "create-session")
    return openSession((await request("/api/sessions", data)).id);
  if (type === "new") {
    if (!sessionId) {
      const name = data.title.trim().slice(0, 80);
      if (!name || !data.question.trim())
        throw Error("Enter a study title and question.");
      const created = await request("/api/sessions", { name });
      sessionId = created.id;
      rememberSession(sessionId);
      history.replaceState(null, "", "#session=" + sessionId);
      state.workspace.session_name = name;
    }
    const selection = state.step;
    const created = await request("/api/studies", data);
    await choose(created.id);
    state.step = selection;
    render();
    return;
  }
  if (type === "runs") {
    data.target = state.step;
    data.sections = fields.getAll("sections");
    data.consent = fields.has("consent");
    data.search = fields.has("search");
  }
  await request(apiRoot() + "/" + type, data);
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
    rememberSession(sessionId);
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
  $("page").innerHTML =
    `<p role="alert">${esc(err.message)}</p><a href="/">Return to the workspace</a>`;
});
