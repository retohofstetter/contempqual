import json
import logging
import threading

from .agents import BY_ID, METHODS, OPERATIONS, COMMON, SECTIONS, contract, validate
from .provider import ModelError
from .store import CORPUS_LIMIT, SOURCE_LIMIT, add_source, event, now, uid
from .web_sources import discover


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


def attach_analysis(study, run, session):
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


def configure_step(study, run, session, direction, lens, interpretation):
    agent = BY_ID[run["target"]]
    if session or (agent.inputs and agent.id != "induction"):
        if not session:
            raise ValueError("Select a prior result for this agent.")
        prior = attach_analysis(study, run, session)
        if not any(key in prior["outputs"] for key in agent.inputs):
            raise ValueError("Select a compatible input for this agent.")
    if agent.id == "contrast":
        if direction not in ("Divergence", "Convergence"):
            raise ValueError("Choose Divergence or Convergence.")
        run["direction"] = direction
    if agent.id == "lens":
        if not lens:
            raise ValueError("Enter the theory to use as an enabling lens.")
        run["method"] = {"name": METHODS[1], "lens": lens}
    if agent.id == "designer":
        if not interpretation:
            raise ValueError("Enter your interpretation of the negative-case check.")
        run["review"] = {"interpretation": interpretation, "at": now(), "author": "Researcher"}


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
        lens="",
        interpretation="",
        search=False,
    ):
        if target not in BY_ID:
            raise ValueError("Select one agent.")
        self.require_model()
        with self.store.edit(sid) as study:
            if any(r["status"] == "running" for r in study["runs"]):
                raise Conflict("An agent is already running.")
            run = commission(study, target, focus)
            if target == "writer":
                configure_writeup(study, run, session, sections)
            elif target == "twin":
                configure_pilot(study, run, source_id, consent)
            elif target == "curator":
                run["needs_web_sources"] = search is True
            else:
                if not study["sources"]:
                    raise ValueError("Add text about the phenomenon first.")
                configure_step(study, run, session, direction, lens, interpretation)
            study["runs"].append(run)
            event(study, "Researcher", "Selected " + BY_ID[target].name + ".")
        background(self.work, sid, run["id"])
        return run["id"]

    def retry(self, sid, rid):
        self.require_model()
        with self.store.edit(sid) as study:
            run = run_by_id(study, rid)
            if not run.get("manual") or run["status"] != "failed":
                raise Conflict("Select an agent again to start a new analysis.")
            if any(r["status"] == "running" for r in study["runs"]):
                raise Conflict("An agent is already running.")
            run.update(status="running", error="", active=[run["target"]])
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
                run_by_id(s, rid).update(status="failed", active=[], error=message)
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
        if agent.id in ("scout", "induction", "contrast"):
            # Keep the data-led steps independent of a lens selected for later use.
            data.pop("method")
        sections = r.get("sections", [])
        schema = contract(agent, sections)
        if agent.id == "writer":
            data.update(
                analysis_focus=r["analysis_focus"],
                reviewed_interpretation=r["analysis_review"],
                requested_sections=sections,
            )
        if agent.id == "designer":
            data["reviewed_interpretation"] = r["review"]
        messages = inputs(COMMON + "\nYour assignment as " + agent.name + ": " + agent.instructions, data)
        for attempt in range(2):
            log = {
                "at": now(),
                "agent": agent.id,
                "messages": list(messages),
                "model": self.model.name,
                "schema": schema,
            }
            try:
                result, meta = self.model.call(agent.id, messages, schema)
                log.update(meta, response=result)
                if agent.id == "writer":
                    if set(result) != set(sections):
                        raise ValueError("Return exactly the requested sections.")
                    result = {"items": [{**result[name], "section": name} for name in sections]}
                if agent.id == "theorist":
                    if set(result) != set(OPERATIONS):
                        raise ValueError("Complete all three abductive operations.")
                    result = {"items": [{**result[name], "explanation": name} for name in OPERATIONS]}
                validate(agent, result, r["sources"])
                if agent.id == "contrast" and r["direction"] == "Divergence":
                    readings = {item["alternative"].strip().casefold() for item in result["items"]}
                    if len(readings) < 2:
                        raise ValueError("Return at least two distinct alternatives in separate items.")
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
                        + " Regenerate from the original sources with very short exact quotations.",
                    }
                )
                continue
            with self.store.edit(sid) as s:
                current = run_by_id(s, rid)
                log["validation"] = "Verbatim source references verified."
                current["attempts"].append(log)
                current["outputs"][agent.id] = {"at": now(), "result": result, "model": meta["model"]}
                current.update(active=[], status="complete")
                event(s, agent.name, "Delivered " + agent.artifact.lower() + ".")
            return
