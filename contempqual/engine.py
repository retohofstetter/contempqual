import json
import logging
import re
import threading
from collections import Counter
from dataclasses import replace

from .agents import (
    BY_ID,
    APPROACHES,
    GUIDANCE,
    GUIDANCE_TASK,
    PROGRESSIONS,
    METHODS,
    OPERATIONS,
    COMMON,
    SECTIONS,
    THEORY_MODES,
    contract,
    review_contract,
    validate,
    validate_review,
)
from .provider import ModelError
from .store import CORPUS_LIMIT, SOURCE_LIMIT, add_source, event, now, uid
from .web_sources import discover

MAX_ROUNDS = 2


class Conflict(ValueError):
    pass


def background(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def run_by_id(study, rid):
    for run in study["runs"]:
        if run["id"] == rid:
            return run
    raise KeyError("Run not found.")


def inputs(system, data):
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
    ]


def notes(run):
    return {key: value["result"] for key, value in run["outputs"].items()}


def commission(s, target, focus):
    run = {
        "id": uid("run"),
        "at": now(),
        "target": target,
        "focus": focus,
        "status": "running",
        "question": s["question"],
        "phenomenon": s.get("phenomenon", ""),
        "sources": list(s["sources"]),
        "parent": s["parent"],
        "outputs": {},
        "attempts": [],
        "active": [target],
        "manual": True,
        "method": s["method"],
        "researcher_role": s["researcher_role"],
        "handoffs": {},
        "review": None,
        "error": "",
    }
    return run


def attach_analysis(study, run, session, finding=None):
    analysis = run_by_id(study, session)
    if analysis["status"] not in ("review", "complete") or analysis["target"] in (
        "curator",
        "twin",
        "writer",
    ):
        raise ValueError("Select a completed analysis.")
    run.update(
        session=session,
        sources=analysis["sources"],
        question=analysis["question"],
        method=analysis.get("method", study["method"]),
        handoffs={**analysis.get("handoffs", {}), **notes(analysis)},
    )
    if finding is not None:
        key = analysis["target"]
        items = analysis["outputs"].get(key, {}).get("result", {}).get("items", [])
        if type(finding) is not int or not 0 <= finding < len(items):
            raise ValueError("Select a finding from the chosen result.")
        item = items[finding]
        cited = {ref["source_id"] for ref in item["evidence"]}
        run.update(
            finding=finding,
            handoffs={key: {"items": [item]}},
            sources=[src for src in analysis["sources"] if src["id"] in cited],
        )
    if analysis.get("rounds"):
        concerns = {
            skill: check["reason"]
            for skill, check in analysis["rounds"][-1]["checks"].items()
            if check["decision"] == "revise"
        }
        if concerns:
            run["input_concerns"] = concerns
    if run["target"] == "designer" and analysis.get("guidance"):
        run.setdefault("input_concerns", {})["Previous assessment"] = analysis["guidance"]["unresolved"]
    return analysis


def configure_writeup(study, run, session, sections):
    if not session:
        raise ValueError("Select an analysis session in Writing.")
    analysis = attach_analysis(study, run, session)
    if not isinstance(sections, list) or not sections or any(name not in SECTIONS for name in sections):
        raise ValueError("Choose at least one manuscript section.")
    run.update(
        sections=[name for name in SECTIONS if name in sections],
        analysis_focus=analysis["focus"],
        analysis_review=analysis["review"],
    )


def configure_pilot(study, run, source_id, consent):
    profile = next((src for src in study["sources"] if src["id"] == source_id), None)
    if not profile or profile["kind"] != "Interview" or profile["provenance"] != "Empirical material":
        raise ValueError("Select an empirical US participant interview.")
    if consent is not True or not run["focus"].strip():
        raise ValueError("Confirm consent for the US interview and enter a pilot question.")
    run.update(sources=[profile], parent=None, us_simulation_consent=True)


def configure_step(study, run, session, direction, lens, interpretation, finding, theory_mode):
    agent = BY_ID[run["target"]]
    if finding is not None and not session:
        raise ValueError("Select the result containing this finding.")
    if session:
        prior = attach_analysis(study, run, session, finding)
        if prior.get("explore"):
            raise ValueError("A source plan cannot be used as a finding.")
        continuing = bool(agent.skills) and prior["target"] == agent.id
        if not continuing and not any(key in prior["outputs"] for key in agent.inputs):
            raise ValueError("Select a compatible input for this agent.")
        if continuing:
            run["previous_focus"] = prior["focus"]
    elif agent.inputs and not agent.skills:
        raise ValueError("Select a prior result for this agent.")
    if agent.skills:
        run["rounds"] = []
        run["phase"] = "Drafting"
    if agent.id in ("contrast", "theorist"):
        if agent.id == "theorist":
            direction = direction or "Divergence"
            if lens is None:
                lens = study["method"]["lens"]
            # Lens-only requests from earlier clients still select the specified theory.
            theory_mode = theory_mode or ("specified" if lens else "open")
            if theory_mode not in THEORY_MODES:
                raise ValueError("Choose how to use theory.")
            if theory_mode == "specified" and not lens.strip():
                raise ValueError("Enter at least one enabling theory.")
            if theory_mode != "specified":
                lens = ""
            run["theory_mode"] = theory_mode
            run["method"] = {"name": METHODS[1] if lens else METHODS[0], "lens": lens}
        if direction not in ("Divergence", "Convergence"):
            raise ValueError("Choose Divergence or Convergence.")
        run["direction"] = direction
    if agent.id == "lens":
        if not lens:
            raise ValueError("Enter the theory to use as an enabling lens.")
        run["method"] = {"name": METHODS[1], "lens": lens}
    if agent.id == "designer":
        if not interpretation.strip():
            raise ValueError("Enter your reading of the evidence or an unresolved question.")
        run["review"] = {"interpretation": interpretation, "at": now(), "author": "Researcher"}
        run["question"] = interpretation


def configure_material(study, run, source_ids, approach, progression, explore):
    target = run["target"]
    if source_ids is not None:
        if not isinstance(source_ids, list) or not all(isinstance(key, str) for key in source_ids):
            raise ValueError("Choose sources from this study.")
        selected = [s for s in study["sources"] if s["id"] in source_ids]
        if len(selected) != len(source_ids):
            raise ValueError("Choose distinct sources from this study.")
        for result in run["handoffs"].values():
            for item in result["items"]:
                if any(ref["source_id"] not in source_ids for ref in item["evidence"]):
                    raise ValueError("Include the sources cited by the imported result.")
        run["sources"] = selected
    if explore:
        if target != "evidence" or not run["phenomenon"]:
            raise ValueError("Describe the phenomenon first.")
        run.update(explore=True, sources=[], handoffs={})
    elif not run["sources"] and target != "designer":
        if target != "theorist" or not (run["focus"] or run["handoffs"]):
            raise ValueError("Add text about the phenomenon first.")
    if target == "analysis":
        if approach not in APPROACHES:
            raise ValueError("Select an analytical approach.")
        if approach == "Researcher-defined approach" and not run["focus"]:
            raise ValueError("Describe your analytical approach.")
        run["approach"] = approach
        if approach == "Computational text analysis":
            counts = Counter(
                token for src in run["sources"]
                for token in re.findall(r"[^\W\d_]+", src["text"].casefold())
            )
            run["word_counts"] = counts.most_common(20)
    if target == "designer":
        if not isinstance(progression, (tuple, list)) or any(p not in PROGRESSIONS for p in progression):
            raise ValueError("Select a research progression.")
        run["progression"] = list(progression)


class Engine:
    def __init__(self, store, model):
        self.store = store
        self.model = model

    def require_model(self):
        if not self.model.ready:
            raise ModelError("Connect a model provider to run the agents.")

    def start(
        self,
        sid,
        target,
        focus="",
        *,
        session=None,
        sections=None,
        source_id=None,
        consent=False,
        direction="",
        lens=None,
        theory_mode="",
        phenomenon="",
        question="",
        interpretation="",
        search=False,
        approach="Exploratory analysis",
        progression=(),
        previous_studies=(),
        source_ids=None,
        finding=None,
        explore=False,
        context="",
        request_id="",
    ):
        if target not in BY_ID:
            raise ValueError("Select one agent.")
        self.require_model()
        with self.store.edit(sid) as study:
            if request_id:
                for previous in study["runs"]:
                    if previous.get("request_id") == request_id:
                        return previous["id"]
            if any(r["status"] == "running" for r in study["runs"]):
                raise Conflict("An agent is already running.")
            if target == "evidence":
                if not study.get("phenomenon"):
                    if not phenomenon.strip():
                        raise ValueError("Describe the phenomenon first.")
                    study["phenomenon"] = phenomenon.strip()
                if question and not study["question"]:
                    study["question"] = question
            run = commission(study, target, focus)
            if request_id:
                run["request_id"] = request_id
            if target == "writer":
                configure_writeup(study, run, session, sections)
            elif target == "twin":
                configure_pilot(study, run, source_id, consent)
            elif target == "curator":
                run["needs_web_sources"] = search is True
            else:
                configure_step(study, run, session, direction, lens, interpretation, finding, theory_mode)
                configure_material(study, run, source_ids, approach, progression, explore)
                if target == "theorist" and context:
                    run["context"] = context
                if target == "designer" and previous_studies:
                    if not isinstance(previous_studies, list) or len(previous_studies) > 24:
                        raise ValueError("Select up to 24 previous studies.")
                    run["previous_studies"] = []
                    for key in previous_studies:
                        if not isinstance(key, str):
                            raise ValueError("Select a previous study.")
                        previous = self.store.get(key)
                        run["previous_studies"].append({
                            "id": key, "title": previous["title"], "question": previous["question"],
                            "materials": [src["title"] for src in previous["sources"]],
                        })
            study["runs"].append(run)
            detail = run.get("approach") or ", ".join(run.get("progression", []))
            event(study, "Researcher", "Selected " + BY_ID[target].name + (f" ({detail})" if detail else "") + ".")
        background(self.work, sid, run["id"])
        return run["id"]

    def guidance(self, sid, rid):
        """Assess a frozen result on request, once, without starting a research run."""
        with self.store.edit(sid) as study:
            run = run_by_id(study, rid)
            if run["status"] != "complete" or not run["outputs"]:
                raise Conflict("Choose a completed result for guidance.")
            if run.get("guidance"):
                return run["guidance"]
            if run.get("guidance_pending"):
                raise Conflict("This result is being assessed. Reopen it in a moment.")
            self.require_model()
            run["guidance_pending"] = True

        try:
            data = {key: run[key] for key in (
                "target", "question", "focus", "sources", "approach", "method", "direction", "review",
                "context", "progression", "previous_studies", "input_concerns", "explore", "word_counts",
                "handoffs", "researcher_role", "previous_focus", "phenomenon", "theory_mode",
            ) if key in run}
            data["result"] = notes(run)
            data["last_check"] = (run.get("rounds") or [None])[-1]
            messages = inputs(GUIDANCE_TASK, data)
            target = run["target"]
            result, meta = self.model.call(target, messages, GUIDANCE)
            for key, spec in GUIDANCE["properties"].items():
                value = result.get(key)
                if not isinstance(value, str) or not value.strip() or (
                    "enum" in spec and value not in spec["enum"]
                ):
                    raise ModelError("The assessment was incomplete. Please try again.")
            with self.store.edit(sid) as study:
                current = run_by_id(study, rid)
                current["guidance"] = result
                current["attempts"].append({
                    "at": now(), "agent": target, "phase": "guidance", "messages": messages,
                    "schema": GUIDANCE, "response": result, **meta,
                })
                event(study, "Researcher", f"Requested guidance on {rid}. Suggested action: {result['action']}")
            return result
        finally:
            with self.store.edit(sid) as study:
                run_by_id(study, rid).pop("guidance_pending", None)

    def retry(self, sid, rid):
        self.require_model()
        with self.store.edit(sid) as study:
            run = run_by_id(study, rid)
            if not run.get("manual") or run["status"] != "failed":
                raise Conflict("Select an agent again to start a new analysis.")
            if any(r["status"] == "running" for r in study["runs"]):
                raise Conflict("An agent is already running.")
            run.update(status="running", error="", active=[run["target"]])
            if BY_ID[run["target"]].skills:
                run.update(rounds=[], phase="Drafting")
            event(study, "Researcher", "Retried " + BY_ID[run["target"]].name + ".")
        background(self.work, sid, rid)

    def collect_web_sources(self, sid, rid):
        study = self.store.get(sid)
        candidates = discover(self.model, study["title"], run_by_id(study, rid)["question"])
        with self.store.edit(sid) as study:
            run = run_by_id(study, rid)
            remaining = CORPUS_LIMIT - sum(len(s["text"]) for s in study["sources"])
            before = len(study["sources"])
            for page in candidates:
                if len(study["sources"]) >= SOURCE_LIMIT:
                    break
                if len(page["text"]) > remaining:
                    continue
                add_source(
                    study,
                    page["title"],
                    "Document",
                    "Retrieved from the public web",
                    page["text"],
                    "Public web excerpt",
                    url=page["url"],
                )
                remaining -= len(page["text"])
            if len(study["sources"]) == before:
                raise ValueError("The study has no room for a verified web passage.")
            run["sources"] = list(study["sources"])
            run["needs_web_sources"] = False

    def work(self, sid, rid):
        try:
            r = run_by_id(self.store.get(sid), rid)
            if r.get("needs_web_sources"):
                self.collect_web_sources(sid, rid)
            self.specialist(sid, rid, BY_ID[r["target"]])
        except Exception as exc:
            message = (
                str(exc) if isinstance(exc, (ModelError, ValueError)) else "The research run was interrupted."
            )
            logging.warning("Research run failed (%s)", type(exc).__name__)
            with self.store.edit(sid) as s:
                failed = run_by_id(s, rid)
                failed.update(status="failed", active=[], error=message)
                failed.pop("phase", None)
                event(s, "System", message)

    def specialist(self, sid, rid, agent):
        study = self.store.get(sid)
        r = run_by_id(study, rid)
        data = {
            "study_title": study["title"],
            "question": r["question"],
            "researcher_focus": r["focus"],
            "prior_study": r["parent"],
            "sources": r["sources"],
            "method": r.get("method"),
            "researcher_role": r.get("researcher_role"),
            "handoffs": r["handoffs"],
            "direction": r.get("direction"),
        }
        if agent.id in ("evidence", "scout", "analysis", "induction", "contrast", "designer"):
            # Keep the data-led steps independent of a lens selected for later use.
            data.pop("method")
        sections = r.get("sections", [])
        if "input_concerns" in r:
            data["unresolved_input_concerns"] = r["input_concerns"]
        if "previous_focus" in r:
            data["previous_focus"] = r["previous_focus"]
        if agent.id == "writer":
            data.update(
                analysis_focus=r["analysis_focus"],
                reviewed_interpretation=r["analysis_review"],
                requested_sections=sections,
            )
        if agent.id == "designer":
            data["reviewed_interpretation"] = r["review"]
        for key in ("approach", "progression", "context", "previous_studies", "word_counts"):
            if key in r:
                data[key] = r[key]
        phenomenon = r.get("phenomenon", study.get("phenomenon"))
        if phenomenon:
            data["phenomenon"] = phenomenon
        if r.get("explore"):
            agent = replace(
                agent,
                artifact="Potential sources",
                instructions=BY_ID["curator"].instructions + " Use puzzle for the research interest and "
                "observations for the proposed source plan.",
                skills={
                    "Source comparison": "Suggest complementary source types and explain their value.",
                    "Assumption check": "Check feasibility, consent and the assumptions behind the plan.",
                },
            )
        assignment = COMMON + "\nYour assignment as " + agent.name + ": " + agent.instructions
        if agent.id == "theorist":
            mode = r.get("theory_mode", "specified" if r["method"]["lens"] else "open")
            data["theory_mode"] = mode
            assignment += "\n" + THEORY_MODES[mode]
        if "approach" in r:
            assignment += "\n" + APPROACHES[r["approach"]]
        if not r["sources"]:
            assignment += (
                "\nNo original sources were supplied. Return empty evidence arrays. Treat researcher "
                "input as a starting point only. Label plans and conjectures. Make no empirical claims."
            )
        for name, instruction in agent.skills.items():
            assignment += f"\n{name}: {instruction}"
        if agent.skills:
            assignment += (
                "\nTreat previous findings as provisional. When revising, address the supplied feedback "
                "and return a full replacement grounded in the original sources."
            )
        rounds = []
        draft_data = data
        for number in range(1, MAX_ROUNDS + 1):
            result, meta = self.infer(r, agent, inputs(assignment, draft_data), sid)
            if not agent.skills:
                break
            with self.store.edit(sid) as study:
                run_by_id(study, rid)["phase"] = "Checking skills"
            review = assignment + (
                "\nNow audit your draft against each skill and the sources. For each skill return keep or "
                "revise with a concrete reason of at most 25 words. Request revision for unsupported claims, "
                "missed contrasts or omissions. Keep an explicit limitation if evidence is unavailable."
            )
            checks, _ = self.infer(r, agent, inputs(review, {**data, "draft": result}), sid, review=True)
            rounds.append({"number": number, "checks": checks})
            if number == MAX_ROUNDS or all(check["decision"] == "keep" for check in checks.values()):
                break
            draft_data = {**data, "previous_draft": result, "feedback": checks}
            with self.store.edit(sid) as study:
                run_by_id(study, rid).update(rounds=rounds, phase="Revising")
        with self.store.edit(sid) as study:
            current = run_by_id(study, rid)
            current["outputs"][agent.id] = {"at": now(), "result": result, "model": meta["model"]}
            current.update(active=[], status="complete", rounds=rounds)
            current.pop("phase", None)
            event(study, agent.name, "Delivered " + agent.artifact.lower() + ".")

    def infer(self, r, agent, messages, sid, *, review=False):
        rid = r["id"]
        sections = r.get("sections", [])
        schema = review_contract(agent) if review else contract(
            agent, sections, source_count=len(r["sources"]), theory_mode=r.get("theory_mode", "open")
        )
        for attempt in range(2):
            log = {
                "at": now(),
                "agent": agent.id,
                "phase": "check" if review else "draft",
                "messages": list(messages),
                "model": self.model.name,
                "schema": schema,
            }
            try:
                result, meta = self.model.call(agent.id, messages, schema)
                log.update(meta, response=result)
                if review:
                    validate_review(agent, result)
                else:
                    result = checked_output(agent, result, r)
            except (ValueError, TypeError, KeyError, AttributeError, ModelError) as exc:
                log["validation"] = str(exc)
                with self.store.edit(sid) as s:
                    run_by_id(s, rid)["attempts"].append(log)
                if attempt or isinstance(exc, ModelError):
                    raise ValueError(str(exc)) from exc
                messages.append(
                    {
                        "role": "user",
                        "content": "Validation failed: "
                        + str(exc)
                        + " Return a corrected response matching the requested schema.",
                    }
                )
                continue
            with self.store.edit(sid) as s:
                log["validation"] = (
                    "Skill checks complete." if review else "Verbatim source references verified."
                )
                run_by_id(s, rid)["attempts"].append(log)
            return result, meta


def checked_output(agent, result, run):
    if agent.id == "induction":
        theories = []
        for item in result["items"]:
            parts = [item[key].strip() for key in ("code_and_pattern", "mechanism", "unexplained")]
            if not all(parts):
                raise ValueError("Explain the pattern, mechanism and limits of each theory.")
            pattern, mechanism, gap = parts
            theories.append(
                {
                    "theory": item["theory"],
                    "grounding": f"{pattern}\n{mechanism}\nOpen question: {gap}",
                    "evidence": item["evidence"],
                }
            )
        result = {"items": theories}
    if agent.id in ("writer", "theorist"):
        names = run["sections"] if agent.id == "writer" else OPERATIONS
        if set(result) != set(names):
            raise ValueError("Return exactly the requested sections.")
        result = {"items": [{**result[name], agent.heading: name} for name in names]}
        if agent.id == "theorist" and any(not item["open_question"].strip() for item in result["items"]):
            raise ValueError("Identify an open question for each explanation.")
        if agent.id == "theorist" and run.get("theory_mode") == "suggest":
            if any(not item.get("perspective", "").strip() for item in result["items"]):
                raise ValueError("Suggest a relevant theoretical perspective for each explanation.")
    validate(agent, result, run["sources"])
    if agent.id == "contrast" and run["direction"] == "Divergence":
        readings = {item["alternative"].strip().casefold() for item in result["items"]}
        if len(readings) < 2:
            raise ValueError("Return at least two distinct alternatives in separate items.")
    return result
