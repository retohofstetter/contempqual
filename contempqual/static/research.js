"use strict";

function researchArea(label, name, placeholder, value = "", max = 2000) {
  return `<label class="formfield">${label}<textarea name="${name}" placeholder="${placeholder}" maxlength="${max}">${esc(value)}</textarea></label>`;
}

function evidenceActions(includeFindings = false) {
  return `<fieldset><legend>Evidence</legend><div class="research-actions">
    ${button("Select existing evidence", "existing")}
    ${includeFindings ? button("Import analytical findings", "findings") : ""}
    ${button("Upload new evidence", "add-evidence", includeFindings ? "" : "upload")}
  </div></fieldset>`;
}

function analysisFields() {
  const methods = state.workspace.approaches;
  return `<div>
    ${fieldSelect("Analytical approach", "approach", methods)}
    <small class="method-options">Other options: ${methods.slice(1).map(esc).join(", ")}</small>
  </div>
  ${evidenceActions()}
  ${researchArea("Analytical question or instructions (optional)", "focus", "What would you like to investigate? Specify an analytical approach or explore the material without predetermined categories.")}`;
}

function abductionFields() {
  return `${researchArea(
    "Phenomenon, empirical pattern, or finding to explain",
    "focus",
    "Describe what requires explanation or select a finding from an earlier analysis.",
  )}
  ${evidenceActions(true)}
  ${researchArea(
    "Relevant theories, contextual knowledge, or proposed explanations (optional)",
    "context",
    "Add theoretical perspectives, your own interpretations, or contextual information.",
    "",
    3000,
  )}
  <section class="theory-options">
    <h3>Abductive approach (optional)</h3>
    <fieldset>
      <legend>Use of theory</legend>
      <label class="choice"><input type="radio" name="theory_mode" value="open" checked>Keep theoretical perspectives open (default)</label>
      <label class="choice"><input type="radio" name="theory_mode" value="suggest">Suggest relevant theoretical perspectives</label>
      <label class="choice"><input type="radio" name="theory_mode" value="specified">Use researcher-specified enabling theory or theories</label>
    </fieldset>
    <label class="formfield lens-field">Enabling theory or theories<input name="lens" maxlength="1000" placeholder="Enter one or more theories" value="${esc(state.study?.method.lens)}"></label>
    <details><summary>Direction of inquiry</summary>
    ${fieldSelect("Direction", "direction", [
      ["Divergence", "Divergence (seek rivals)"],
      ["Convergence", "Convergence (combine accounts)"],
    ])}
    </details>
  </section>`;
}

function showTheoryInput(form) {
  const specified = form.elements.theory_mode.value === "specified";
  form.querySelector(".lens-field").hidden = !specified;
  form.elements.lens.required = specified;
}

function designFields() {
  return `${researchArea(
    "Research question or objective",
    "interpretation",
    "Enter a question or select an unresolved question from previous research activities.",
    state.study?.question,
    3000,
  )}
  <fieldset><legend>Previous studies and findings (if available)</legend>
    <div class="research-actions">
      ${button("Select previous studies", "previous")}
      ${button("Import analytical findings", "findings")}
    </div>
  </fieldset>
  <fieldset><legend>Research progression (optional)</legend>
    <div class="progression">${state.workspace.progressions
      .map(
        (p) =>
          `<label class="choice"><input type="checkbox" name="progression" value="${esc(p)}">${esc(p)}</label>`,
      )
      .join("")}
    </div>
  </fieldset>
  ${researchArea(
    "Methodological preferences and practical constraints (optional)",
    "focus",
    "Qualitative, experimental, quantitative, or multimethod approaches; access to participants, data, time, and resources",
  )}`;
}

function researchForm(a) {
  const fields = {
    analysis: analysisFields,
    theorist: abductionFields,
    designer: designFields,
  };
  const actions = {
    analysis: "Analyze evidence",
    theorist: "Examine explanations",
    designer: "Develop study design",
    evidence: "Run Evidence Agent",
  };
  const evidence = a.id === "evidence";
  const content = evidence
    ? `${state.study.phenomenon ? "" : phenomenonFields()}
       <div class="research-actions">
         ${button("Upload files", "add-evidence", "upload")}
         ${button("Select existing evidence", "existing", "curator")}
         ${button("Explore potential sources", "explore", "analysis")}
       </div>` +
      area("Instructions or feedback (optional)", "focus", 2000, "", false)
    : fields[a.id]();
  const ready = state.workspace.ready;
  return `<form data-form="runs" class="${evidence ? "sheet" : "research-card " + a.id}">
    ${evidence ? "" : setupHeader()}
    ${content}
    <div id="input-summary"></div>
    <div class="form-error" role="alert"></div>
    <div class="end">${ready ? "" : "<small>Connect a model provider to run agents.</small>"}
      <button class="button primary" type="submit" ${ready ? "" : "disabled"}>${actions[a.id]} ${icon("arrow")}</button>
    </div>
  </form>`;
}

// Keep per-agent drafts in memory while switching agents or opening a material picker.
const drafts = new Map();
function rememberForm() {
  const entry = document.querySelector("#page form.entry");
  if (entry && !ongoing()) {
    drafts.set("evidence", { entry });
    return;
  }
  const form = document.querySelector("#page form[data-form=runs]");
  if (!form || ongoing()) return;
  const values = new FormData(form);
  drafts.set(state.step, {
    values,
    selection: form.selection,
    requestId: form.dataset.requestId,
  });
}

function restoreForm() {
  const entry = document.querySelector("#page form.entry");
  const draft = drafts.get(state.step);
  if (entry && draft?.entry) {
    const saved = draft.entry;
    // Exploring potential sources can create the study while an upload is still a draft.
    if (saved.dataset.form !== entry.dataset.form) {
      saved
        .querySelector(".phenomenon-fields")
        .replaceWith(entry.querySelector(".phenomenon-fields"));
    }
    saved.dataset.form = entry.dataset.form;
    entry.replaceWith(saved);
    return;
  }
  const f = document.querySelector("#page form[data-form=runs]");
  if (!f) return;
  if (draft?.values) {
    for (const field of f.elements) {
      if (!field.name) continue;
      if (field.type === "checkbox" || field.type === "radio")
        field.checked = draft.values.getAll(field.name).includes(field.value);
      else if (draft.values.has(field.name))
        field.value = draft.values.get(field.name);
    }
    if (draft.requestId) f.dataset.requestId = draft.requestId;
    f.dataset.edited = "true";
    if (f.elements.approach) showOtherMethods(f.elements.approach);
  }
  f.selection = draft?.selection || {
    suggested: f.elements.interpretation?.value,
  };
  if (f.elements.theory_mode) showTheoryInput(f);
  showSelection(f);
}

function showOtherMethods(select) {
  const others = state.workspace.approaches.filter(
    (name) => name !== select.value,
  );
  select.form.querySelector(".method-options").textContent =
    "Other options: " + others.join(", ");
}

function showSelection(f) {
  const { sources, session, finding, previous, advice } = f.selection;
  const study = state.study;
  const summary = [];
  const recommendation = study?.runs.find((run) => run.id === advice)?.guidance;
  if (recommendation) {
    summary.push(`<strong>Suggested action</strong> ${esc(recommendation.action)}
      ${button("Review advice", "guidance", "bubble", "plain", `data-id="${advice}"`)}`);
  }
  if (sources) {
    const names = study.sources
      .filter((s) => sources.includes(s.id))
      .map((s) => s.title);
    summary.push(esc(names.join(", ") || "No evidence selected"));
  }
  if (session) {
    const run = study.runs.find((r) => r.id === session);
    const item = run.outputs[run.target].result.items[finding];
    const title = item ? item[agent(run.target).heading] : runLabel(run);
    summary.push(button(title, "run", "link", "plain", `data-id="${session}"`));
    if (state.step === "designer" && item) {
      if (item.perspective) summary.push(esc(item.perspective));
      summary.push(esc(item[agent(run.target).body]));
      const concerns = Object.values(run.rounds?.at(-1)?.checks || {})
        .filter((check) => check.decision === "revise")
        .map((check) => check.reason);
      const issues = [
        item.open_question,
        run.guidance?.unresolved,
        ...concerns,
      ].filter(Boolean);
      if (issues.length)
        summary.push(
          `<strong>Open issues</strong><ul>${[...new Set(issues)].map((issue) => `<li>${esc(issue)}</li>`).join("")}</ul>`,
        );
    } else if (needsReview(run.rounds)) {
      summary.push("Review the open concerns in this result.");
    }
  }
  if (previous?.length)
    summary.push(esc(previous.map((st) => st.title).join(", ")));
  $("input-summary").innerHTML = summary.length
    ? `<div class="brief"><div>${summary.join("<br>")}</div>${button("Clear selection", "clear-selection", "close", "plain")}</div>`
    : "";
}

function suggestInput(f, suggestion) {
  const field = f.elements.namedItem(
    state.step === "designer" ? "interpretation" : "focus",
  );
  if (!field.value.trim() || field.value === f.selection.suggested) {
    field.value = suggestion;
    f.selection.suggested = suggestion;
  }
  field.dispatchEvent(new Event("input", { bubbles: true }));
}

function designQuestion(run, item) {
  // Older studies may have only a puzzle or researcher focus, with no saved question.
  const study = state.study;
  const operations = Object.keys(agent("theorist").skills);
  const candidates = [study.question, run.question, item.question, item.puzzle];
  if (run.target === "theorist") candidates.push(run.focus);
  candidates.push(
    study.phenomenon,
    item.open_question,
    run.guidance?.unresolved,
  );
  return (
    candidates.find(
      (text) => text?.trim() && !operations.includes(text.trim()),
    ) || ""
  );
}

function useFinding(run, index) {
  const f = document.querySelector("#page form[data-form=runs]");
  const item = run.outputs[run.target].result.items[index];
  f.selection.session = run.id;
  f.selection.finding = index;
  f.selection.sources = [...new Set(item.evidence.map((c) => c.source_id))];
  const suggestion =
    state.step === "designer"
      ? designQuestion(run, item)
      : item[agent(run.target).heading];
  suggestInput(f, suggestion);
  showSelection(f);
}

function refine(prior) {
  const f = document.querySelector("#page form[data-form=runs]");
  f.selection = {
    session: prior.id,
    sources: prior.source_ids,
    previous: prior.previous_studies,
  };
  for (const name of ["approach", "direction", "context"]) {
    if (f.elements[name] && prior[name]) f.elements[name].value = prior[name];
  }
  if (f.elements.lens) {
    f.elements.lens.value = prior.method?.lens || "";
    f.elements.theory_mode.value =
      prior.theory_mode || (prior.method?.lens ? "specified" : "open");
    showTheoryInput(f);
  }
  if (f.elements.approach) showOtherMethods(f.elements.approach);
  if (f.elements.interpretation)
    f.elements.interpretation.value = prior.review?.interpretation || "";
  for (const box of f.querySelectorAll("[name=progression]"))
    box.checked = prior.progression?.includes(box.value);
  showSelection(f);
  f.elements.namedItem("focus").focus();
  f.elements.namedItem("focus").scrollIntoView({ block: "center" });
}

function findingRows(study) {
  const allowed = new Set([...agent(state.step).inputs, state.step]);
  return study.runs
    .slice()
    .reverse()
    .filter(
      (r) => r.status === "complete" && allowed.has(r.target) && !r.explore,
    )
    .map((r) =>
      r.outputs[r.target].result.items
        .map(
          (item, index) =>
            `<button type="button" class="row" data-act="import" data-id="${r.id}" data-index="${index}">
       <span><strong>${esc(item[agent(r.target).heading])}</strong><small>${esc(runLabel(r))}</small></span>${icon("chev")}</button>`,
        )
        .join(""),
    )
    .join("");
}

function pickerRows(options, selected) {
  return options
    .map(
      (
        o,
      ) => `<label class="choice"><input type="checkbox" name="selected" value="${esc(o.id)}"
    ${selected.includes(o.id) ? "checked" : ""}><span>${esc(o.title)}<small>${esc(o.kind || o.question)}</small></span></label>`,
    )
    .join("");
}

// Resolve the session through the same browser-owned API even when starting at the root.
async function pickMaterial(
  mode,
  ownerSession = sessionId,
  studyId = state.study?.id,
) {
  const title = {
    existing: "Select existing evidence",
    previous: "Select previous studies",
    findings: "Import analytical findings",
  }[mode];
  if (!ownerSession) {
    const sessions = await request("/api/sessions");
    const choices = sessions
      .map((s) =>
        button(
          s.name,
          "pick-session",
          "folder",
          "row",
          `data-mode="${mode}" data-id="${s.id}"`,
        ),
      )
      .join("");
    return dialog(
      title,
      choices || "<p>No saved sessions in this browser yet.</p>",
    );
  }
  const workspace = await request("/api/workspace", undefined, ownerSession);
  const current = document.querySelector(
    "#page form[data-form=runs]",
  )?.selection;
  if (mode !== "previous" && !studyId) {
    const rows = workspace.studies
      .map((st) =>
        button(
          st.title,
          "pick-study",
          "journal",
          "row",
          `data-mode="${mode}" data-session="${ownerSession}" data-id="${st.id}"`,
        ),
      )
      .join("");
    return dialog(title, rows || "<p>No studies in this session yet.</p>");
  }
  const study = studyId
    ? await request("/api/studies/" + studyId, undefined, ownerSession)
    : null;
  if (mode === "findings") {
    dialog(
      title,
      findingRows(study) || "<p>No compatible findings in this study yet.</p>",
    );
  } else {
    const previous = mode === "previous";
    const choices = previous ? workspace.studies : study.sources;
    if (!choices.length)
      return dialog(title, "<p>No material available here yet.</p>");
    const selected = previous
      ? current?.previous?.map((st) => st.id)
      : current?.sources;
    form(
      title,
      pickerRows(choices, selected || []),
      previous ? "Use studies" : "Use evidence",
      mode,
    );
  }
  $("modal").picker = { workspace, study, ownerSession };
}

function setSession(id, name) {
  sessionId = id;
  history.replaceState(null, "", "#session=" + id);
  state.workspace.session_name = name;
}

function applyPicker(mode, selected, runId, index) {
  const { study, workspace, ownerSession } = $("modal").picker;
  if (selected && !selected.length) throw Error("Select at least one item.");
  if (study?.runs.some((r) => r.status === "running"))
    throw Error("Wait until the current run finishes.");
  rememberForm();
  setSession(ownerSession, workspace.session_name);
  if (study) {
    state.study = study;
    rememberStudy(study);
  }
  $("modal").close();
  render();
  const f = document.querySelector("#page form[data-form=runs]");
  if (mode === "findings")
    return useFinding(
      study.runs.find((r) => r.id === runId),
      index,
    );
  if (mode === "previous") {
    f.selection.previous = workspace.studies.filter((st) =>
      selected.includes(st.id),
    );
    const question = f.selection.previous.find((st) => st.question)?.question;
    if (question) suggestInput(f, question);
  } else {
    f.selection.sources = selected;
    if (state.step === "evidence" && drafts.get("evidence")?.entry) {
      const entry = drafts.get("evidence").entry;
      for (const name of ["phenomenon", "question"]) {
        if (f.elements[name])
          f.elements[name].value = entry.elements[name]?.value || "";
      }
      drafts.delete("evidence");
    }
  }
  f.dispatchEvent(new Event("input", { bubbles: true }));
  showSelection(f);
}

async function startResearch(f, data, fields) {
  const target = state.step;
  const selection = f.selection || {};
  data.target = target;
  data.source_ids = selection.sources;
  data.session = selection.session;
  data.finding = selection.finding;
  data.progression = fields.getAll("progression");
  data.previous_studies = selection.previous?.map((st) => st.id);
  if (target === "theorist") {
    if (data.theory_mode !== "specified") delete data.lens;
    else if (!data.lens.trim())
      throw Error("Enter at least one enabling theory.");
  }
  if (target === "designer" && !data.interpretation.trim())
    throw Error("Enter a research question or objective.");
  if (data.approach === "Researcher-defined approach" && !data.focus.trim())
    throw Error("Describe your analytical approach.");
  if (
    target === "analysis" &&
    !(data.source_ids || state.study?.sources)?.length
  )
    throw Error("Select existing evidence or upload new evidence.");
  if (
    target === "theorist" &&
    !data.focus.trim() &&
    !data.session &&
    !(data.source_ids || state.study?.sources)?.length
  )
    throw Error("Describe a phenomenon or select a finding to explain.");
  f.dataset.requestId ??= crypto.randomUUID();
  data.request_id = f.dataset.requestId;
  if (!state.study) {
    const saved = await request("/api/evidence", {
      agent: target,
      request_id: data.request_id,
      planning: true,
      question: data.question || data.interpretation?.trim().slice(0, 2000),
      phenomenon: target === "theorist" ? data.focus : data.phenomenon,
    });
    if (!f.isConnected) return;
    setSession(saved.session_id, saved.session_name);
    state.study = saved.study;
    rememberStudy(saved.study);
    navigation();
  }
  await request(apiRoot() + "/runs", data);
  if (!data.explore) drafts.delete(target);
  else delete document.querySelector("#page form")?.dataset.edited;
  if (f.isConnected) {
    delete f.dataset.edited;
    await refresh();
  }
}
