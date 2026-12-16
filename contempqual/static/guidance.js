"use strict";

// The staged exercise stays in the dialog and never enters the source register.
function guidedExample() {
  dialog(
    "Guided example",
    `
    <p class="eyebrow">Synthetic interviews</p>
    <h3>What does it mean to let something go?</h3>
    <p>In the <strong>Evidence Agent</strong>, name the phenomenon, such as giving away inherited objects. You can add a research question later. Choose <strong>Add evidence</strong> to save the interviews, then <strong>Run Evidence Agent</strong> to look for a puzzle.</p>
    <blockquote><strong>A</strong> “My father left me his tools. I haven't used them in twelve years. Someone offered me quite a lot of money for them, but I couldn't sell them. Last month, I gave them all to a young carpenter I barely know.”</blockquote>
    <blockquote><strong>B</strong> “My mother wanted me to keep her sewing machine. I sold it to someone who restores old machines. My sister thinks I betrayed her. I think I did exactly what my mother would have wanted.”</blockquote>
    <p>Choose <strong>Use in Analysis</strong> to compare cases or <strong>Use in Abduction</strong> to explore explanations directly. Try a comparison here. A refused a sale. B defended one.</p>
    <form data-form="guide">
      ${area("How do you make sense of that difference?", "reading", 1200)}
      <small>Your reading stays in this example until you close it.</small>
      <div class="form-error" role="alert"></div>
      <div class="end"><button type="submit" class="button primary">Save my reading and reveal C ${icon("arrow")}</button></div>
    </form>`,
  );
}

function revealInterview(form) {
  const reading = form.elements.reading.value.trim();
  if (!reading) throw Error("Write a short interpretation before revealing C.");
  const links = state.workspace.agents
    .map((a) => button(a.name, "select", a.id, "button", `data-id="${a.id}"`))
    .join("");
  dialog(
    "Revisit your reading",
    `
    <p class="eyebrow">Your reading of A and B</p>
    <p class="preserve">${esc(reading)}</p>
    <blockquote><strong>Synthetic interview C</strong> “I paid someone to take away my grandfather's furniture. I kept the old delivery receipt I found in one of the drawers.”</blockquote>
    <h3>Try another explanation</h3>
    <p>The <strong>Abduction Agent</strong> asks what else this could be a case of. Did A and B want a skill to live on, or did they feel responsible for honoring a parent’s wishes? These accounts give us grounds to compare explanations. A general claim about consumers would need more evidence.</p>
    <p><strong>What would you change in your reading to account for the receipt?</strong></p>
    <h3>Choose your next move</h3>
    <p>Try <strong>What should I do next?</strong> after a result. Here, C kept a receipt and says nothing about who used the furniture next. Return to <strong>Analysis</strong> to compare all three accounts until you can say which details each explanation leaves out.</p>
    <p>If motives remain unclear, choose <strong>Use in Study Design</strong> under an explanation to plan a follow-up about how people choose what to keep.</p>
    <div class="actions">${links}</div>
    <small>These links open your workspace. The synthetic interviews stay in this example.</small>`,
  );
  $("modal").querySelector(".iconbtn").focus();
}

function guidanceContent(run, advice) {
  const destination = state.workspace.agents.find(
    (a) => a.id === advice.destination,
  );
  const section = (label, value) =>
    `<p><strong>${label}</strong><br>${esc(value)}</p>`;
  return `
    <small>${esc(runLabel(run))}</small>
    <h3>${esc(advice.decision)}</h3>
    <p>${esc(advice.why)}</p>
    ${section("What’s sufficiently developed", advice.sufficient)}
    ${section("What remains unresolved", advice.unresolved)}
    <details class="checks">
      <summary>How the agent weighed the alternatives</summary>
      ${section("Current position", advice.position)}
      ${section("Strongest challenge", advice.challenge)}
      ${section("What another round could change", advice.another_round)}
      ${section("Risk of moving on too early", advice.too_early)}
      ${section("Risk of staying too long", advice.too_long)}
    </details>
    ${section("One next action", advice.action)}
    ${section("When to stop or reconsider", advice.done_when)}
    <div class="actions">
      ${destination && !ongoing() ? button("Open " + destination.name, "select", destination.id, "button primary", `data-id="${destination.id}" data-guidance="${run.id}"`) : ""}
      ${button("Back to result", "run", "journal", "button", `data-id="${run.id}"`)}
    </div>`;
}

async function showGuidance(run) {
  const title = "What should I do next?";
  if (run.guidance) return dialog(title, guidanceContent(run, run.guidance));
  dialog(
    title,
    `<p class="working" role="status">${icon("clock")} Assessing this result and its open questions…</p>
    <small>You can close this window. The assessment will be saved with this result.</small>`,
  );
  const pending = $("modal").querySelector(".working");
  const studyId = state.study.id;
  try {
    const advice = await request(
      apiRoot() + "/runs/" + run.id + "/guidance",
      {},
    );
    if (state.study?.id !== studyId) return;
    const current = state.study.runs.find((r) => r.id === run.id);
    current.guidance = advice;
    if (pending.isConnected && $("modal").open)
      dialog(title, guidanceContent(current, advice));
  } catch (error) {
    if (pending.isConnected && $("modal").open) {
      dialog(
        title,
        `<p role="alert">${esc(error.message)}</p>${button("Try again", "guidance", "bubble", "button", `data-id="${run.id}"`)}`,
      );
    } else if (state.study?.id === studyId) toast(error.message);
  }
}
