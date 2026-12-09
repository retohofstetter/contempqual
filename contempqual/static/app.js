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
const labels = {
  desk: "Research desk",
  team: "Agent team",
  sources: "Source library",
  framework: "Framework",
  journal: "Research journal",
};
const state = {
  workspace: null,
  study: null,
  view: "desk",
  figure: "",
  draft: "",
  loading: false,
};
const button = (label, act, symbol, cls = "button", data = "") =>
  `<button type="button" class="${cls}" data-act="${act}" ${data}>${symbol ? icon(symbol) : ""}${esc(label)}</button>`;
const agent = (id) => state.workspace.agents.find((a) => a.id === id);
const latest = () => state.study?.runs.find((r) => r.status === "running") || state.study?.runs.at(-1);
const stamp = (at) =>
  new Date(at).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
const hourglassAsset = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "/hourglass.png" : "/hourglass.gif";
const hourglass = () => `<img src="${hourglassAsset()}" width="24" height="24" alt="">`;
const badge = (id) => `<span class="avatar">${agentStatus(id) === "Working" ? hourglass() : icon(id)}</span>`;
const apiRoot = () => "/api/studies/" + state.study.id;
const sessionId = new URLSearchParams(location.hash.slice(1)).get("session");
const validSessionId = /^[a-f0-9]{32}$/;
async function apiFetch(path, data, selectedSession = sessionId) {
  const headers = {};
  if (selectedSession && path !== "/api/sessions") headers["X-CQ-Session"] = selectedSession;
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
  } catch { /* The session link also works when browser storage is unavailable. */ }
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
  const known = new Set([...rememberedIds("localStorage", "cq-session-"), ...rememberedIds("sessionStorage", "cq-study-")]);
  for (const { id } of listed) known.delete(id);
  const local = await Promise.all(Array.from(known, async (id) => {
    try {
      const response = await apiFetch("/api/workspace", undefined, id);
      const workspace = await response.json();
      rememberSession(id);
      return { id, name: workspace.session_name || workspace.studies[0]?.title || "Session " + id.slice(0, 8), local: true };
    } catch {
      return null;
    }
  }));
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
    `<div class="dialog-head"><h2>${esc(title)}</h2>${button("", "close", "close", "iconbtn", 'aria-label="Close dialog"')}</div>${html}`;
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
const select = (label, name, options) =>
  `<label class="formfield">${label}<select name="${name}">${options.map((x) => `<option>${esc(x)}</option>`).join("")}</select></label>`;
function nav() {
  const w = state.workspace,
    s = state.study;
  $("sidebar").innerHTML =
    `<a class="brand" href="/" aria-label="ContempQual home"><img src="/mark.svg" alt="">ContempQual</a><div class="navlabel">Workspace</div><nav aria-label="Research workspace">${Object.entries(
      labels,
    )
      .map(([key, name]) =>
        button(
          name,
          "view",
          key,
          "navitem " + (key === state.view ? "selected" : ""),
          `data-view="${key}" ${!s && ["sources", "journal"].includes(key) ? "disabled" : ""}`,
        ),
      )
      .join("")}</nav>
    ${sessionId ? `<div class="side-studies"><div class="navlabel">Studies</div>${w.studies.map((x) => `<button class="study-link ${x.id === s?.id ? "current" : ""}" data-act="study" data-id="${x.id}"><span class="dot"></span>${esc(x.title)}</button>`).join("")}${button("New study", "new", "plus", "side-new")}</div>` : ""}
    <div class="side-foot"><div class="monogram">R</div><div><strong>Researcher</strong>${sessionId ? `<small>${esc(w.session_name || "Session " + sessionId.slice(0, 8))}</small>` : ""}</div></div>`;
  $("topbar").innerHTML =
    `<div class="crumb">${button("", "menu", "menu", "iconbtn mobile-menu", 'aria-label="Toggle navigation"')}${icon("folder")} Workspace ${icon("chev")} <strong>${labels[state.view]}</strong></div><div class="top-actions"><span class="model-state"><span class="dot active"></span>${w.ready ? "Model configured" : "Model offline"}</span>${sessionId ? button("Sessions", "session", null, "smallbtn") : ""}${s ? button("Export", "export", "down", "smallbtn") : ""}</div>`;
}
function hero() {
  const s = state.study;
  return `<section class="hero"><div class="hero-content"><div class="hero-labels"><span class="eyebrow">Active study</span>${s.parent ? '<span class="tag">Follow-up study</span>' : ""}</div><h2>${esc(s.title)}</h2><p>${esc(s.question)}</p><div class="hero-meta"><span>${icon("sources")} ${s.sources.length} sources</span><span>${icon("team")} ${state.workspace.agents.length} specialists</span></div></div></section>`;
}
function originalLink(source) {
  if (!source?.url || !/^https?:\/\//i.test(source.url)) return "";
  const host = new URL(source.url).hostname;
  return `<a class="web-source" href="${esc(source.url)}" target="_blank" rel="noopener noreferrer">${esc(host)}</a>`;
}
function evidence(citations) {
  return (citations || [])
    .map(
      (c) =>
        `<button class="cite" data-act="quote" data-id="${esc(c.source_id)}" data-quote="${esc(c.quote)}"><b>${esc(c.source_id)}</b> “${esc(c.quote)}”</button> ${originalLink(state.study.sources.find((s) => s.id === c.source_id))}`,
    )
    .join("");
}
function runButton(rid) {
  return button(
    "Inspect run",
    "run",
    "arrow",
    "linkbtn",
    `data-id="${esc(rid)}"`,
  );
}
function nextStepButtons(study, run) {
  const runData = run ? `data-id="${esc(run.id)}"` : "";
  if (run?.status === "running") return button("See active handoffs", "run", "arrow", "chip", runData);
  if (!state.workspace.ready || study.chat_busy) return "";
  if (run?.status === "failed") return button("Resume interrupted run", "retry", "arrow", "chip", runData);
  if (run?.status === "review") return button("Review the interpretation", "review", "arrow", "chip", runData);

  const actions = [];
  const plans = run?.outputs.designer?.result.items || [];
  for (const [index, plan] of plans.entries()) {
    const child = run.followups?.[index];
    const label = (child ? "Continue study" : "Research next") + " · " + plan.question;
    actions.push(child ? button(label, "study", "arrow", "chip", `data-id="${esc(child)}"`)
      : button(label, "research-followup", "arrow", "chip", `${runData} data-index="${index}"`));
  }
  let prompts = study.messages.at(-1)?.suggestions;
  if (!prompts?.length) {
    if (plans.length) prompts = ["Which findings support the proposed design?"];
    else if (run?.outputs.theorist) prompts = ["Check the explanation for counterexamples.", "Which evidence would distinguish rival explanations?"];
    else if (study.sources.length) prompts = ["Identify the central puzzle in my sources.", "Compare the sources for disagreements."];
    else prompts = ["Research this question using public web sources.", "Propose a sampling strategy for this question."];
  }
  for (const prompt of prompts) {
    actions.push(button(prompt, "prompt", "arrow", "chip", `data-prompt="${esc(prompt)}"`));
  }
  return actions.join("");
}
function chatPanel() {
  const s = state.study,
    w = state.workspace;
  const run = latest();
  const coordinating = orchestratorWorking(run);
  const startingTopic = run?.topic_start && run.status === "running";
  const history = s.messages
    .map(
      (m) =>
        `<article class="message ${m.role}"><div class="message-head">${m.role === "user" ? "Researcher" : "Orchestrator"} <time>${stamp(m.at)}</time></div><p>${esc(m.text)}</p>${evidence(m.evidence)}${m.run ? runButton(m.run) : ""}</article>`,
    )
    .join("");
  const steps = nextStepButtons(s, run);
  return `<section class="panel chatpanel"><div class="panel-head"><div class="inline"><span class="orb">${coordinating ? hourglass() : icon("orchestrator")}</span><div><h2>Orchestrator</h2><p>Research coordination</p></div></div><span class="tag">${s.chat_busy ? "Responding" : coordinating ? "Working" : "Chat"}</span></div><div class="conversation" id="conversation" role="log" aria-label="Study conversation">
    ${history || (startingTopic ? "" : `<div class="welcome"><strong>Where would you like to begin?</strong><p>${s.sources.length ? "We can explore a puzzle in your sources, compare cases, or commission the full team. What would you like to investigate?" : "Tell me about the phenomenon you want to investigate. We can frame the question and ask the evidence planner where to look first."}</p></div>`)}
    ${s.chat_busy ? '<div class="working">The orchestrator is reading your message…</div>' : ""}${
      latest()?.status === "running"
        ? `<div class="working">${icon("clock")} ${esc(
            run.needs_web_sources ? "Finding public sources for " + s.title : run
              .active.map((k) => agent(k).name)
              .join(" · ") || "Preparing handoff",
          )}</div>`
        : ""
    }</div>
    <div class="chat-foot">${steps ? `<fieldset class="chips"><legend>Suggested next steps</legend>${steps}</fieldset>` : ""}<form id="chat-form" class="composer"><label class="sr-only" for="chat-input">Message the orchestrator</label><textarea id="chat-input" placeholder="Message the orchestrator…" rows="2" maxlength="2000" required>${esc(state.draft)}</textarea><button class="send" aria-label="Send message" ${s.chat_busy || !w.ready ? "disabled" : ""}>${icon("send")}</button></form>${!w.ready ? '<p class="micro muted">Configure a model in the server environment to use chat.</p>' : ""}</div></section>`;
}
function orchestratorWorking(run) {
  return state.study?.chat_busy || (run?.status === "running" && !run.active.length);
}
function agentStatus(id) {
  const r = latest();
  if (r?.status === "running" && r.active.includes(id)) return "Working";
  if (r?.outputs[id]) return "Output ready";
  return "Available";
}
function teamPanel() {
  const order = state.workspace.framework.flatMap((f) => f.roles);
  return `<section class="panel"><div class="panel-head"><h2>Specialist agents</h2><span class="count">${order.length}</span></div><div class="agent-list">${order.map((id) => `<button class="agent-row" data-act="agent" data-id="${id}">${badge(id)}<span><strong>${agent(id).name}</strong><small>${agentStatus(id)}</small></span>${icon("chev")}</button>`).join("")}</div></section>`;
}
function figure(compact = false) {
  const credit = compact ? "" : "<p>ContempQual’s agent mapping for the five recommendations in <em>Contemporary Qualitative Consumer Research: A Forward-Looking Agenda</em>.</p>";
  return `<figure class="panel framework-figure ${compact ? "compact" : ""}"><div class="figure-scroll">${state.figure}</div><figcaption><div class="flow-summary" hidden></div>${credit}</figcaption></figure>`;
}
function showActivity() {
  const diagram = document.querySelector(".framework-figure");
  if (!diagram || !state.study) return;
  const run = latest();
  const working = run?.status === "running";
  if (!working && !state.study.chat_busy) return;
  const status = working ? (run.needs_web_sources ? "Finding web sources" : "Coordinating analysis") : "Reading your message";
  diagram.querySelector(".coordination-status").textContent = status.toUpperCase();
  diagram.querySelector(".orchestrator-node").classList.add("coordinating");
  if (orchestratorWorking(run)) {
    addDiagramHourglass(diagram.querySelector(".orchestrator-node").parentNode, 312, 221);
  }
  const transfers = [];
  const sending = new Set();
  const receiving = new Set();
  const pillarFor = (id) => diagram.querySelector(`[data-agent="${id}"]`).closest("[data-pillar]").dataset.pillar;
  for (const id of working ? run.active : []) {
    const specialist = agent(id);
    const node = diagram.querySelector(`[data-agent="${id}"]`);
    node.classList.add("working-agent");
    node.closest("[data-pillar]").classList.add("working-pillar");
    receiving.add(pillarFor(id));
    const parents = specialist.parents.filter((parent) => run.outputs[parent]);
    for (const parent of parents) sending.add(pillarFor(parent));
    const from = parents.map((parent) => agent(parent).name);
    if (id === "designer" && run.review) from.push("Researcher review");
    transfers.push((from.join(" + ") || "Orchestrator") + " → " + specialist.name);
  }
  for (const path of diagram.querySelectorAll("[data-route]")) {
    const group = path.dataset.route;
    if (sending.has(group)) {
      const inbound = path.cloneNode(false);
      inbound.setAttribute("class", "flow-in");
      inbound.setAttribute("marker-start", "url(#flow-arrow)");
      if (receiving.has(group)) inbound.setAttribute("transform", "translate(-8 0)");
      path.after(inbound);
    }
    if (receiving.has(group)) {
      path.setAttribute("class", "flow-out");
      path.setAttribute("marker-end", "url(#flow-arrow)");
    }
  }
  for (const pillar of diagram.querySelectorAll(".working-pillar")) {
    const circle = pillar.querySelector("circle");
    addDiagramHourglass(pillar, circle.cx.baseVal.value - 14, circle.cy.baseVal.value - 14);
  }
  const summary = diagram.querySelector(".flow-summary");
  summary.textContent = transfers.length ? transfers.join("\n") : (working && run.needs_web_sources ? "Orchestrator → Public web search" : status);
  summary.hidden = false;
}
function addDiagramHourglass(group, x, y) {
  const image = document.createElementNS("http://www.w3.org/2000/svg", "image");
  image.setAttribute("href", hourglassAsset());
  image.setAttribute("x", x);
  image.setAttribute("y", y);
  image.setAttribute("width", 28);
  image.setAttribute("height", 28);
  image.setAttribute("aria-hidden", "true");
  group.append(image);
}
function sessionPicker(sessions) {
  const rows = sessions.map(({id, name, local}) => `<a class="session-row" href="#session=${esc(id)}"><strong>${esc(name)}</strong><span>${local ? "Saved in this browser · " : ""}${id === sessionId ? "Current" : "Join"} ${icon("chev")}</span></a>`);
  return `<form class="create-session" id="create-session"><label class="formfield">Session name<input name="name" placeholder="Name your session" maxlength="80"></label><button type="submit" class="button primary">Create session</button></form>
    <p class="micro muted">New sessions are public. Anyone can join and edit their studies.</p>
    <h3>Join a session</h3>${rows.length ? `<div class="directory-list">${rows.join("")}</div>` : "<p class='muted'>No sessions listed yet.</p>"}
    <details><summary>Open by session ID</summary><form id="open-session"><label class="formfield">Session ID<input name="session" required spellcheck="false" autocapitalize="none"></label><button type="submit" class="smallbtn">Open session</button></form></details>`;
}
function desk() {
  let primary;
  if (state.study) primary = chatPanel();
  else if (sessionId) primary = `<section class="panel directory"><h2>${esc(state.workspace.session_name || "Your session")}</h2><p>Start your first study with a topic or research question.</p>${button("New study", "new", "plus", "button primary")}</section>`;
  else primary = `<section class="panel directory"><h2>Research sessions</h2>${sessionPicker(state.sessions)}</section>`;
  return `${state.study ? hero() : ""}<div class="desk-grid"><div>${primary}<div class="section-bar"><h2 class="section-title">Research framework</h2>${button("Open figure", "view", "arrow", "linkbtn", 'data-view="framework"')}</div>${figure(true)}</div>${teamPanel()}</div>`;
}
function sourceCard(src) {
  return `<button class="source-card" data-act="source" data-id="${src.id}"><div class="spread"><span class="eyebrow">${esc(src.id)} · ${esc(src.kind)}</span>${icon("file")}</div><h3>${esc(src.title)}</h3><p>${esc(src.text)}</p><span class="tag">${esc(src.provenance)}</span></button>`;
}
function agentCard(id) {
  const a = agent(id);
  return `<button class="team-card" data-act="agent" data-id="${id}">${badge(id)}<h3>${a.name}</h3><p>${a.task}</p><small>${agentStatus(id)}</small></button>`;
}
const statuses = {
  running: "Running",
  review: "Awaiting researcher review",
  complete: "Complete",
  failed: "Interrupted",
};
function runList() {
  const rs = [...state.study.runs].reverse();
  return rs.length
    ? rs
        .map(
          (r) =>
            `<div class="panel run spread"><div><strong>${r.target === "team" ? "Research team" : agent(r.target).name}</strong><div class="micro muted">${stamp(r.at)} · ${statuses[r.status]} · ${Object.keys(r.outputs).length} outputs</div></div>${runButton(r.id)}</div>`,
        )
        .join("")
    : '<div class="panel empty">Agent handoffs will appear here when you commission a task.</div>';
}
function render() {
  const s = state.study,
    w = state.workspace;
  document.title = `${labels[state.view]} · ContempQual`;
  const activeInput = document.activeElement?.id === "chat-input";
  const caret = activeInput ? document.activeElement.selectionStart : 0;
  const prevLog = $("conversation");
  const stick =
    !prevLog ||
    prevLog.scrollHeight - prevLog.scrollTop - prevLog.clientHeight < 30;
  const oldScroll = prevLog?.scrollTop || 0;
  nav();
  let headAction =
    state.view === "sources"
      ? button("Add source", "add-source", "plus", "button primary")
      : state.view === "framework"
        ? '<a class="button" href="/framework.svg" download="ContempQual-framework.svg">Download figure</a>'
        : state.view === "team"
          ? button("Run team", "start-team", "team", "button primary")
          : state.view === "desk"
            ? button("New study", "new", "plus")
            : button("Revise question", "revise", "designer");
  if (!s && state.view !== "framework") headAction = "";
  let content = "";
  if (state.view === "desk") content = desk();
  if (state.view === "team")
    content =
      w.framework
        .map(
          (f, i) =>
            `<div class="section-bar"><h2 class="section-title group-title"><span>${String(i + 1).padStart(2, "0")}</span>${esc(f.title)}</h2></div><div class="team-grid">${f.roles.map(agentCard).join("")}</div>`,
        )
        .join("") +
      (s ? `<div class="section-bar"><h2 class="section-title">Agent runs</h2></div>${runList()}` : "");
  if (state.view === "sources")
    content = `<p class="muted">Source material for ${esc(s.title)}.</p>${s.sources.length ? `<div class="source-strip">${s.sources.map(sourceCard).join("")}</div>` : '<div class="panel empty">Add an interview, field note, diary, or other text to begin examining evidence.</div>'}`;
  if (state.view === "framework")
    content =
      figure() +
      `<div class="section-bar"><h2 class="section-title">The five recommendations</h2></div><div class="col">${w.framework.map((f, i) => `<button class="panel framework-row" data-act="pillar" data-index="${i}"><span class="number">${String(i + 1).padStart(2, "0")}</span><div><strong>${esc(f.title)}</strong><p>${esc(f.purpose)}</p></div>${icon("chev")}</button>`).join("")}</div>`;
  if (state.view === "journal")
    content = `${s.parent ? `<div class="notice">Continues ${w.studies.some((entry) => entry.id === s.parent.id) ? button(s.parent.title, "study", null, "linkbtn", `data-id="${esc(s.parent.id)}"`) : esc(s.parent.title)}<br>${esc(s.parent.interpretation_author || "Researcher")} · ${esc(s.parent.interpretation)}</div>` : ""}<h2 class="section-title">Agent runs</h2><div class="run-list">${runList()}</div><div class="section-bar"><h2 class="section-title">Decision log</h2></div><div class="panel">${[
      ...s.journal,
    ]
      .reverse()
      .map(
        (e) =>
          `<div class="audit-row"><time>${stamp(e.at)}</time><strong>${esc(e.actor)}</strong><span>${esc(e.text)}</span></div>`,
      )
      .join("")}</div>`;
  $("page").innerHTML =
    `<div class="page-head"><h1>${labels[state.view]}</h1>${headAction}</div>${content}`;
  showActivity();
  if ($("conversation"))
    $("conversation").scrollTop = stick
      ? $("conversation").scrollHeight
      : oldScroll;
  if (activeInput && $("chat-input")) {
    $("chat-input").focus({ preventScroll: true });
    $("chat-input").setSelectionRange(caret, caret);
  }
}
async function refresh() {
  const sid = state.study.id;
  const fresh = await request("/api/studies/" + sid);
  if (state.study.id !== sid || JSON.stringify(state.study) === JSON.stringify(fresh)) return;
  state.study = fresh;
  render();
}
async function choose(id) {
  const study = await request("/api/studies/" + id + "/open", {});
  state.study = study;
  state.view = "desk";
  state.draft = "";
  try {
    sessionStorage.setItem("cq-study-" + sessionId, id);
  } catch { /* Selecting a study does not require browser storage. */ }
  render();
}
async function sendChat(message, keepDraft = false) {
  const sid = state.study.id;
  if (!message.trim() || state.study.chat_busy || state.sendingChat === sid) return;
  state.sendingChat = sid;
  const f = $("chat-form");
  if (f) f.querySelector("button").disabled = true;
  try {
    await request(apiRoot() + "/chat", { message: message.trim() });
    if (state.study.id !== sid) return;
    if (!keepDraft && state.draft === message) state.draft = "";
    await refresh();
  } catch (error) {
    if (f) f.querySelector("button").disabled = false;
    throw error;
  } finally {
    if (state.sendingChat === sid) state.sendingChat = null;
  }
}
function showSource(id, quote = "") {
  const s = state.study.sources.find((x) => x.id === id);
  if (!s) return;
  const start = quote ? s.text.indexOf(quote) : -1;
  const passage =
    start < 0
      ? esc(s.text)
      : esc(s.text.slice(0, start)) +
        "<mark>" +
        esc(quote) +
        "</mark>" +
        esc(s.text.slice(start + quote.length));
  dialog(
    s.title,
    `<div class="row wrap"><span class="tag">${esc(s.id)} · ${esc(s.kind)}</span><span class="tag">${esc(s.provenance)}</span></div><p class="muted">${esc(s.context)} ${originalLink(s)}</p><div class="source-body">${passage}</div>`,
  );
}
function showAgent(id) {
  const a = agent(id),
    f = state.workspace.framework.find((x) => x.roles.includes(id));
  const r = state.study?.runs.findLast((r) => r.outputs[id]);
  dialog(
    a.name,
    `<span class="eyebrow">${esc(a.artifact)}</span><p>${esc(a.task)}</p><h3>Framework recommendation</h3><p>${esc(f.title)}</p><h3>Inputs</h3><p>${esc(["Study question", id === "curator" ? "Available sources" : "Source corpus", ...a.parents.map((k) => agent(k).artifact), ...(id === "designer" ? ["Researcher interpretation (when supplied)"] : [])].join(" · "))}</p>${r ? `<h3>Latest output</h3>${items(a, r)}` : ""}<div class="form-end">${!state.study ? "" : id === "designer" ? button("Inspect runs", "view", "journal", "button", 'data-view="journal"') : button("Commission agent", "commission", "arrow", "button primary", `data-id="${id}"`)}</div>`,
  );
}
function items(a, r) {
  return r.outputs[a.id].result.items
    .map(
      (item, i) =>
        `<div class="artifact"><h4>${esc(item[a.heading])}</h4><p>${esc(item[a.body])}</p>${evidence(item.evidence)}${a.id === "designer" ? button("Start linked study", "follow", "plus", "smallbtn", `data-id="${r.id}" data-index="${i}"`) : ""}</div>`,
    )
    .join("");
}
function showRun(id) {
  const r = state.study.runs.find((r) => r.id === id);
  if (!r) return;
  dialog(
    "Research run",
    `<div class="badge-line">${stamp(r.at)} · ${statuses[r.status]} · ${r.source_ids.length} sources</div><p>${esc(r.focus || r.question)}</p>${r.active.length ? `<p class="working">Working · ${esc(r.active.map((k) => agent(k).name).join(", "))}</p>` : ""}${r.error ? `<p class="notice">${esc(r.error)}</p>` : ""}
    ${Object.keys(r.outputs)
      .map(
        (id) =>
          `<details ${(id === "critic" && r.status === "review") || (id === "designer" && r.status === "complete") ? "open" : ""}><summary>${esc(agent(id).name)} · ${esc(agent(id).artifact)}</summary><p class="micro muted">${esc(r.outputs[id].model)} · ${stamp(r.outputs[id].at)}</p>${items(agent(id), r)}</details>`,
      )
      .join("")}
    ${r.review ? `<h3>Researcher interpretation</h3><p>${esc(r.review.interpretation)}</p>` : ""}<div class="form-end">${r.status === "review" ? button("Review interpretation", "review", null, "button primary", `data-id="${r.id}"`) : r.status === "failed" ? button("Resume run", "retry", null, "button", `data-id="${r.id}"`) : r.status === "running" ? button("Refresh progress", "reload-run", null, "smallbtn", `data-id="${r.id}"`) : ""}</div>`,
  );
}
function openPillar(i) {
  const f = state.workspace.framework[i];
  dialog(
    f.title,
    `<p>${esc(f.purpose)}</p><div class="col">${f.roles.map(agentCard).join("")}</div>`,
  );
}
function showReview(id) {
  const r = state.study.runs.find((x) => x.id === id);
  const initial = r.outputs.theorist.result.items
    .map((x) => x.explanation + " — " + x.mechanism)
    .join("\n\n");
  form(
    "Review the interpretation",
    `<h3>Provisional explanation</h3>${items(agent("theorist"), r)}<h3>Negative-case check</h3>${items(agent("critic"), r)}${area("Your interpretation for the study designer", "interpretation", 3000, initial)}`,
    "Send to study designer",
    "review",
    `data-id="${id}"`,
  );
}
async function clickAction(el) {
  const act = el.dataset.act,
    id = el.dataset.id,
    idx = Number(el.dataset.index);
  if (act === "close") return $("modal").close();
  if (act === "session") {
    const sessions = await sessionDirectory();
    const publish = state.workspace.session_name ? "" : `<form id="publish-session"><label class="formfield">Public session name<input name="name" maxlength="80" required></label><button type="submit" class="smallbtn">List this session publicly</button></form>`;
    return dialog("Sessions", `<h3>${esc(state.workspace.session_name || "Your session")}</h3><p class="session-id"><code>${esc(sessionId)}</code></p>${button("Copy session link", "copy-session", null, "smallbtn")}${publish}<hr>${sessionPicker(sessions)}`);
  }
  if (act === "copy-session") {
    await navigator.clipboard.writeText(location.href);
    return toast("Session link copied.");
  }
  if (act === "download") {
    const audit = el.dataset.format === "audit";
    const response = await apiFetch(apiRoot() + (audit ? "/audit" : "/report"));
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await response.blob());
    link.download = audit ? "contempqual-audit.json" : "contempqual-study.md";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    return;
  }
  if (act === "menu") return $("sidebar").classList.toggle("open");
  if (act === "view" || act === "study") {
    $("modal").close();
    $("sidebar").classList.remove("open");
    if (act === "study") await choose(id);
    else {
      state.view = el.dataset.view;
      render();
    }
    window.scrollTo(0, 0);
    return;
  }
  if (act === "new")
    return form(
      "New study",
      input("Study title", "title", 140) +
        area("Phenomenon or research question", "question", 2000) +
        area("Your interview, observation or other source (optional)", "material", 18000, "", false) +
        '<p class="micro muted">Analysis starts when you create the study. Leave the source blank to find public web material.</p>',
      "Create study",
      "new",
    );
  if (act === "revise")
    return form(
      "Revise the research question",
      area("Research question", "question", 2000, state.study.question) +
        area("What prompted the change?", "reason", 1500),
      "Record revision",
      "question",
    );
  if (act === "export")
    return dialog(
      "Export study",
      `<p>Download the study report or the full audit record, including the corpus, prompts, model responses, and researcher decisions.</p><div class="col">${button("Download Markdown report", "download", null, "button", 'data-format="report"')}${button("Download JSON audit record", "download", null, "button", 'data-format="audit"')}</div>`,
    );
  if (act === "add-source")
    return form(
      "Add source",
      input("Source title", "title", 140) +
        `<div class="form-pair">${select("Source type", "kind", state.workspace.kinds)}${select("Provenance", "provenance", state.workspace.provenance)}</div>` +
        area("Context, date, or origin", "context", 600, "", false) +
        `<label class="formfield">Import a text file (optional)<input type="file" id="source-file" accept=".txt,.md,text/plain"></label>` +
        area("Source text", "text", 18000),
      "Add to library",
      "source",
    );
  if (act === "source" || act === "quote")
    return showSource(id, el.dataset.quote);
  if (act === "agent") return showAgent(id);
  if (act === "run") return showRun(id);
  if (act === "reload-run") {
    await refresh();
    return showRun(id);
  }
  if (act === "review") return showReview(id);
  if (act === "follow")
    return form(
      "Start a follow-up study",
      input("Title of the new study", "title", 140) +
        `<p class="micro muted">The new study carries forward the interpretation and the selected research design. Add its own evidence when collected.</p>`,
      "Create follow-up",
      "follow",
      `data-id="${id}" data-index="${idx}"`,
    );
  if (act === "pillar") return openPillar(idx);
  if (act === "commission" || act === "start-team")
    return form(
      act === "commission"
        ? "Commission " + agent(id).name
        : "Commission the research team",
      area("Researcher focus (optional)", "focus", 2000, "", false) +
        `<p class="micro muted">The study corpus will be processed by ${esc(state.workspace.model)}.</p>`,
      "Start analysis",
      "start",
      `data-id="${id || "team"}"`,
    );
  if (act === "prompt") return sendChat(el.dataset.prompt, true);
  if (act === "research-followup") {
    const sid = state.study.id;
    const child = await request(`${apiRoot()}/runs/${id}/follow-up`, { index: idx, start_analysis: true });
    if (state.study.id !== sid) return;
    state.workspace = await request("/api/workspace");
    if (state.study.id === sid) await choose(child.id);
    return;
  }
  if (act === "retry") {
    await request(`${apiRoot()}/runs/${id}/retry`, {});
    await refresh();
    return showRun(id);
  }
}
document.addEventListener("input", (e) => {
  if (e.target.id === "chat-input") state.draft = e.target.value;
});
document.addEventListener("change", async (e) => {
  if (e.target.id !== "source-file") return;
  const file = e.target.files[0];
  if (!file) return;
  if (file.size > 72000)
    return toast("Choose a source of up to 18,000 characters.");
  const text = await file.text();
  if (text.length > 18000)
    return toast("This source exceeds 18,000 characters.");
  const form = e.target.form;
  form.elements.text.value = text;
  if (!form.elements.title.value) form.elements.title.value = file.name;
});
document.addEventListener("keydown", (e) => {
  if (
    e.target.id === "chat-input" &&
    e.key === "Enter" &&
    !e.shiftKey &&
    !e.isComposing
  ) {
    e.preventDefault();
    e.target.form.requestSubmit();
  }
  const pillar = e.target.closest?.("[data-pillar]");
  if (pillar && ["Enter", " "].includes(e.key)) {
    e.preventDefault();
    openPillar(Number(pillar.dataset.pillar) - 1);
  }
});
document.addEventListener("click", (e) => {
  if (e.target === $("modal")) return $("modal").close();
  const el = e.target.closest("[data-act]");
  if (el) {
    const steps = el.closest(".chips");
    if (steps?.disabled) return;
    if (steps) steps.disabled = true;
    clickAction(el).catch((err) => toast(err.message)).finally(() => {
      if (steps) steps.disabled = false;
    });
    return;
  }
  const pillar = e.target.closest("[data-pillar]");
  if (pillar) openPillar(Number(pillar.dataset.pillar) - 1);
  if (!e.target.closest("#sidebar")) $("sidebar").classList.remove("open");
});
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  if (f.id === "create-session" || f.id === "publish-session") {
    const submit = f.querySelector('[type="submit"]');
    if (submit.disabled) return;
    submit.disabled = true;
    try {
      const data = {name: f.elements.name.value.trim()};
      if (f.id === "publish-session") {
        await request("/api/sessions/publish", data);
        location.reload();
      } else {
        const created = await request("/api/sessions", data);
        openSession(created.id);
      }
    } catch (err) {
      toast(err.message);
      submit.disabled = false;
    }
    return;
  }
  if (f.id === "open-session") {
    try {
      openSession(f.elements.session.value.trim());
    } catch (err) {
      toast(err.message);
    }
    return;
  }
  if (f.id === "chat-form") {
    try {
      await sendChat($("chat-input").value);
    } catch (err) {
      toast(err.message);
    }
    return;
  }
  const btn = f.querySelector('[type="submit"]');
  if (!btn || btn.disabled) return;
  btn.disabled = true;
  const data = Object.fromEntries(new FormData(f)),
    k = f.dataset.form;
  try {
    if (k === "new" || k === "follow") {
      const created = await request(
        k === "new"
          ? "/api/studies"
          : `${apiRoot()}/runs/${f.dataset.id}/follow-up`,
        { ...data, index: Number(f.dataset.index || 0) },
      );
      state.workspace = await request("/api/workspace");
      await choose(created.id);
    } else {
      if (k === "source") await request(apiRoot() + "/sources", data);
      if (k === "question") await request(apiRoot() + "/question", data);
      if (k === "start")
        await request(apiRoot() + "/runs", { ...data, target: f.dataset.id });
      if (k === "review")
        await request(`${apiRoot()}/runs/${f.dataset.id}/review`, data);
      if (k === "start" || k === "review") state.view = "desk";
      await refresh();
    }
    $("modal").close();
  } catch (err) {
    f.querySelector(".form-error").textContent = err.message;
    btn.disabled = false;
  }
});
async function init() {
  if (sessionId !== null && !validSessionId.test(sessionId)) throw Error("Enter a valid session ID.");
  const [w, svg, sessions] = await Promise.all([
    request("/api/workspace"),
    fetch("/framework.svg").then((r) => r.text()),
    sessionId ? [] : sessionDirectory(),
  ]);
  state.workspace = w;
  state.figure = svg;
  state.sessions = sessions;
  let last;
  if (sessionId) {
    rememberSession(sessionId);
    try {
      last = sessionStorage.getItem("cq-study-" + sessionId);
    } catch { /* Use the first study when there is no saved selection. */ }
  }
  if (w.studies.length) await choose(w.studies.some((s) => s.id === last) ? last : w.studies[0].id);
  else render();
  // Pick up runs started by another participant, then follow them at the active cadence.
  let lastPoll = 0;
  setInterval(async () => {
    if (state.loading || !state.study || document.hidden) return;
    if (!state.study.chat_busy && latest()?.status !== "running" && Date.now() - lastPoll < 10000) return;
    lastPoll = Date.now();
    state.loading = true;
    try {
      await refresh();
    } catch (err) {
      toast(err.message);
    } finally {
      state.loading = false;
    }
  }, 1700);
}
init().catch((err) => {
  $("page").innerHTML = `<h1>Research desk</h1><p role="alert">${esc(err.message)}</p><a class="button" href="/">Open session list</a>`;
});
