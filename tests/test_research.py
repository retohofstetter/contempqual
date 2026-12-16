import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from contempqual.agents import BY_ID, FRAMEWORK, OPERATIONS, STEPS, check_evidence, contract
from contempqual.engine import Conflict, Engine
from contempqual.provider import ModelError
from contempqual.server import StudyAPI, public_study, report
from contempqual.store import Sessions, add_source, new_study


class RecordedModel:
    name = "test-inference"
    ready = True

    def __init__(self):
        self.calls = []
        self.invalid_role = None
        self.decision = "keep"

    def call(self, name, messages, schema):
        data = json.loads(messages[1]["content"])
        self.calls.append((name, data))
        meta = {"model": self.name}
        a = BY_ID[name]
        if "destination" in schema["properties"]:
            assessment = {key: "Compare the accounts." for key in schema["properties"]}
            assessment.update(decision="Compare", destination="analysis", unresolved="Who chose the gift?")
            return assessment, meta
        if "draft" in data:
            return {
                skill: {"decision": self.decision, "reason": "Check the contrast between accounts."}
                for skill in schema["properties"]
            }, meta
        evidence = []
        for src in data["sources"]:
            quote = "a fabricated quote" if name == self.invalid_role else src["text"][:24]
            evidence.append({"source_id": src["id"], "quote": quote})
        if name == "theorist":
            perspective = {"perspective": "Signaling theory"} if data.get("theory_mode") == "suggest" else {}
            return {
                section: {**perspective, "mechanism": "Interpretation", "evidence": evidence,
                          "open_question": "What would happen for a different occasion?"}
                for section in schema["properties"]
            }, meta
        if name == "writer":
            return {
                section: {a.body: "Interpretation", "evidence": evidence} for section in schema["properties"]
            }, meta
        if name == "induction":
            return {
                "items": [
                    {
                        "theory": heading,
                        "code_and_pattern": "Choosing personally",
                        "mechanism": "Choice signals " + heading,
                        "unexplained": "Does the occasion matter?",
                        "evidence": evidence,
                    }
                    for heading in ("Care", "Control")
                ]
            }, meta
        headings = ["Care", "Control"] if name == "contrast" else [name]
        return {
            "items": [
                {a.heading: h, a.body: "Interpret the material as " + h, "evidence": evidence}
                for h in headings
            ]
        }, meta


class ResearchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = os.path.join(folder.name, "research.sqlite")
        self.store = Sessions(self.db).create(owner="researcher")
        study = new_study("Household purchases", "How do shoppers choose a gift?")
        study["phenomenon"] = "Gift selection"
        add_source(
            study,
            "Gift selection",
            "Interview",
            "",
            "I pick the coffee myself when it is a gift.",
            "Empirical material",
        )
        self.store.create(study)
        self.sid = study["id"]
        self.model = RecordedModel()
        self.engine = Engine(self.store, self.model)
        patcher = patch("contempqual.engine.background", lambda fn, *args: fn(*args))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_specialists_cover_the_five_recommendations(self):
        self.assertEqual(len(FRAMEWORK), 5)
        mapped = [role for principle in FRAMEWORK for role in principle["roles"]]
        self.assertEqual(set(mapped), {a.id for a in STEPS})

    def test_draft_schemas_require_evidence_for_every_reading(self):
        readings = contract(BY_ID["theorist"], source_count=2)["properties"]
        for operation in OPERATIONS:
            self.assertEqual(readings[operation]["properties"]["evidence"]["minItems"], 1)
        for agent, count, expected in [("curator", 0, 0), ("evidence", 1, 1), ("evidence", 2, 2)]:
            schema = contract(BY_ID[agent], source_count=count)
            citations = schema["properties"]["items"]["items"]["properties"]["evidence"]
            self.assertEqual(citations.get("minItems", 0), expected)

    def test_each_step_can_start_from_sources_and_self_check(self):
        for a in STEPS:
            with self.subTest(agent=a.id):
                self.model.calls.clear()
                self.engine.start(self.sid, a.id, interpretation="Choosing may signal care.")
                run = self.store.get(self.sid)["runs"][-1]
                self.assertEqual(run["status"], "complete")
                self.assertEqual(run["handoffs"], {})
                self.assertEqual([name for name, _ in self.model.calls], [a.id, a.id])
                self.assertEqual(run["outputs"][a.id]["result"], self.model.calls[1][1]["draft"])
                self.assertEqual(set(run["rounds"][0]["checks"]), set(a.skills))
                for skill in a.skills:
                    self.assertIn(skill, run["attempts"][0]["messages"][0]["content"])

    def test_guidance_is_requested_once_per_result_and_keeps_the_original_material(self):
        api = StudyAPI(self.store, self.model)
        for agent in STEPS:
            with self.subTest(agent=agent.id):
                rid = self.engine.start(self.sid, agent.id, interpretation="How do shoppers choose a gift?")
                path = ["api", "studies", self.sid, "runs", rid, "guidance"]
                original = self.store.get(self.sid)["runs"]
                calls = len(self.model.calls)
                advice = api.action(path, {})
                self.assertEqual(api.action(path, {}), advice)
                self.assertEqual(len(self.model.calls), calls + 1)
                name, data = self.model.calls[-1]
                self.assertEqual(name, agent.id)
                self.assertEqual(data["sources"], original[-1]["sources"])
                self.assertEqual(data["result"][name], original[-1]["outputs"][name]["result"])
                self.assertEqual(data["last_check"], original[-1]["rounds"][-1])
                study = self.store.get(self.sid)
                self.assertEqual(len(study["runs"]), len(original))
                self.assertIn(advice["action"], report(study))
                self.assertEqual(public_study(study)["runs"][-1]["guidance"], advice)

    def test_guidance_failure_and_duplicate_request_leave_result_available(self):
        rid = self.engine.start(self.sid, "evidence", explore=True)
        original = self.store.get(self.sid)["runs"][0]

        def fail_during_request(*args):
            with self.assertRaises(Conflict):
                self.engine.guidance(self.sid, rid)
            raise ModelError("Temporary failure")

        with patch.object(self.model, "call", side_effect=fail_during_request):
            with self.assertRaises(ModelError):
                self.engine.guidance(self.sid, rid)
        self.assertEqual(self.store.get(self.sid)["runs"][0], original)
        self.engine.guidance(self.sid, rid)
        self.assertEqual(self.model.calls[-1][1]["sources"], [])
        self.assertTrue(self.model.calls[-1][1]["explore"])

    def test_guidance_requires_a_completed_result_in_the_same_session(self):
        self.model.invalid_role = "evidence"
        rid = self.engine.start(self.sid, "evidence")
        with self.assertRaises(Conflict):
            self.engine.guidance(self.sid, rid)
        other = Sessions(self.db).create(owner="other")
        with self.assertRaises(KeyError):
            Engine(other, self.model).guidance(self.sid, rid)

    def test_alternative_casing_keeps_open_issues_and_quoted_sources_in_design(self):
        evidence = self.engine.start(self.sid, "evidence")
        self.model.decision = "revise"
        rid = self.engine.start(self.sid, "theorist", session=evidence, finding=0)
        advice = self.engine.guidance(self.sid, rid)
        study = self.store.get(self.sid)
        items = study["runs"][-1]["outputs"]["theorist"]["result"]["items"]
        index = OPERATIONS.index("Alternative casing")
        self.engine.start(self.sid, "designer", session=rid, finding=index, interpretation=study["question"])
        data = self.model.calls[-1][1]
        self.assertEqual(data["question"], study["question"])
        self.assertEqual(data["handoffs"]["theorist"]["items"], [items[index]])
        self.assertEqual(data["sources"], study["sources"])
        self.assertTrue(items[index]["open_question"])
        self.assertIn(advice["unresolved"], data["unresolved_input_concerns"].values())
        self.assertIn("Check the contrast between accounts.", data["unresolved_input_concerns"].values())

    def test_analysis_specific_finding_and_source_selection(self):
        with self.store.edit(self.sid) as study:
            add_source(study, "Second", "Diary", "", "Cup cup CUP.", "Fictional example")
        run = self.engine.start(self.sid, "analysis", source_ids=["S02"],
                                approach="Computational text analysis", request_id="count")
        self.assertEqual(self.model.calls[0][1]["word_counts"], [["cup", 3]])
        self.assertEqual(self.engine.start(self.sid, "analysis", request_id="count"), run)
        self.assertEqual(len(self.model.calls), 2)
        self.engine.start(self.sid, "theorist", session=run, finding=0, context="A gift")
        payload = self.model.calls[-1][1]
        self.assertEqual(payload["context"], "A gift")
        self.assertEqual([s["id"] for s in payload["sources"]], ["S02"])
        self.assertEqual(len(payload["handoffs"]["analysis"]["items"]), 1)
        with self.assertRaises(ValueError):
            self.engine.start(self.sid, "theorist", session=run, finding=0, source_ids=["S01"])
        with self.assertRaises(ValueError):
            self.engine.start(self.sid, "analysis", source_ids=["S99"])
        with self.assertRaises(ValueError):
            self.engine.start(self.sid, "analysis", approach="Researcher-defined approach")

    def test_planning_and_abduction_without_sources(self):
        study = new_study("Gifts", "How do people choose?")
        study["phenomenon"] = "Gift selection"
        self.store.create(study)
        for target, fields in [
            ("evidence", {"explore": True}),
            ("designer", {"interpretation": "How do people choose?"}),
            ("theorist", {"focus": "A puzzling case"}),
        ]:
            self.engine.start(study["id"], target, **fields)
            run = self.store.get(study["id"])["runs"][-1]
            self.assertEqual(run["status"], "complete")
            self.assertEqual(run["outputs"][target]["result"]["items"][0]["evidence"], [])
            self.assertEqual(len(run["rounds"]), 1)
        self.engine.start(study["id"], "designer", interpretation="Why?", previous_studies=[self.sid],
                          progression=["Phenomenon progression", "Methodological progression"])
        data = self.model.calls[-1][1]
        self.assertEqual(len(data["progression"]), 2)
        self.assertEqual(data["previous_studies"][0]["id"], self.sid)
        other = Sessions(self.db).create(owner="other")
        private = new_study("Other study", "What?")
        other.create(private)
        with self.assertRaises(KeyError):
            self.engine.start(self.sid, "designer", interpretation="Why?", previous_studies=[private["id"]])

    def test_theory_choices_affect_draft_review_and_result_without_an_extra_call(self):
        for mode in ("open", "suggest", "specified"):
            with self.subTest(mode=mode):
                self.model.calls.clear()
                lens = "Signaling theory and gift exchange"
                self.engine.start(self.sid, "theorist", theory_mode=mode, lens=lens)
                run = self.store.get(self.sid)["runs"][-1]
                self.assertEqual(run["status"], "complete")
                self.assertEqual(len(self.model.calls), 2)
                for _, data in self.model.calls:
                    self.assertEqual(data["theory_mode"], mode)
                    self.assertEqual(data["method"]["lens"], lens if mode == "specified" else "")
                schema = run["attempts"][0]["schema"]["properties"]["Alternative casing"]
                self.assertEqual("perspective" in schema["required"], mode == "suggest")
                for item in run["outputs"]["theorist"]["result"]["items"]:
                    self.assertEqual("perspective" in item, mode == "suggest")
        for mode in ("specified", "unknown"):
            with self.assertRaises(ValueError):
                self.engine.start(self.sid, "theorist", theory_mode=mode, lens="  ")

    def test_existing_study_can_add_a_phenomenon_when_running_evidence(self):
        study = new_study("Gifts", "")
        self.store.create(study)
        with self.assertRaisesRegex(ValueError, "phenomenon"):
            self.engine.start(study["id"], "evidence", question="Why?", explore=True)
        self.engine.start(study["id"], "evidence", phenomenon="Gift giving", explore=True)
        data = self.model.calls[0][1]
        self.assertEqual(data["phenomenon"], "Gift giving")
        self.assertEqual(data["question"], "")
        self.assertEqual(data["sources"], [])

    def test_revision_loop_is_bounded_and_researcher_can_continue(self):
        self.model.decision = "revise"
        rid = self.engine.start(self.sid, "induction", "Compare cases")
        run = self.store.get(self.sid)["runs"][0]
        self.assertEqual(len(run["rounds"]), 2)
        self.assertEqual([a["phase"] for a in run["attempts"]], ["draft", "check"] * 2)
        self.assertEqual(self.model.calls[2][1]["feedback"], run["rounds"][0]["checks"])
        self.assertEqual(self.model.calls[2][1]["previous_draft"], self.model.calls[1][1]["draft"])
        self.assertIn("Agent self-check 2", report(self.store.get(self.sid)))
        self.model.decision = "keep"
        self.engine.start(self.sid, "induction", "Look at control", session=rid)
        data = self.model.calls[-2][1]
        self.assertEqual(data["handoffs"]["induction"], run["outputs"]["induction"]["result"])
        self.assertEqual(data["previous_focus"], "Compare cases")
        self.assertEqual(data["researcher_focus"], "Look at control")
        self.assertEqual(set(data["unresolved_input_concerns"]), set(BY_ID["induction"].skills))
        self.assertEqual(self.store.get(self.sid)["runs"][0], run)

    def test_new_path_compares_sources_and_uses_a_named_lens(self):
        with self.store.edit(self.sid) as s:
            add_source(s, "Observed", "Observation", "", "A gift is auto-selected.", "Empirical material")
        evidence = self.engine.start(self.sid, "evidence")
        induction = self.engine.start(self.sid, "induction", session=evidence)
        self.assertNotIn("method", self.model.calls[-1][1])
        self.engine.start(self.sid, "theorist", session=induction, direction="Convergence", lens="Signaling")
        data = self.model.calls[-1][1]
        self.assertEqual(data["direction"], "Convergence")
        self.assertEqual(data["method"]["lens"], "Signaling")
        self.assertEqual(len(data["handoffs"]["evidence"]["items"][0]["evidence"]), 2)
        grounding = data["handoffs"]["induction"]["items"][0]["grounding"]
        self.assertIn("Choice signals Care", grounding)
        self.assertIn("Does the occasion matter?", grounding)
        self.assertEqual(set(data["handoffs"]), {"evidence", "induction"})

    def test_one_agent_per_selection_and_explicit_transition(self):
        start = self.engine.start
        assumption = start(self.sid, "scout")
        induction = start(self.sid, "induction", session=assumption)
        for direction in ("Divergence", "Convergence"):
            transition = start(self.sid, "contrast", session=induction, direction=direction)
            self.assertEqual(self.model.calls[-1][1]["direction"], direction)
        theory = start(self.sid, "theorist", session=transition)
        self.assertEqual(set(self.model.calls[-1][1]["handoffs"]), {"scout", "induction", "contrast"})
        result = self.store.get(self.sid)["runs"][-1]["outputs"]["theorist"]["result"]
        self.assertEqual([x["explanation"] for x in result["items"]], list(OPERATIONS))
        start(self.sid, "lens", session=theory, lens="Signaling theory")
        self.assertEqual(self.model.calls[-1][1]["method"]["lens"], "Signaling theory")
        self.assertEqual(
            [name for name, _ in self.model.calls],
            ["scout", "induction", "induction", "contrast", "contrast", "theorist", "theorist", "lens"],
        )
        for run in self.store.get(self.sid)["runs"]:
            self.assertEqual(list(run["outputs"]), [run["target"]])
            self.assertEqual(run["status"], "complete")

    def test_missing_choices_do_not_launch_other_agents(self):
        induction = self.engine.start(self.sid, "induction")
        for target, options in [
            ("team", {}),
            ("theorist", {"direction": "Unsupported"}),
            ("ggt", {}),
            ("lens", {"session": induction}),
            ("contrast", {"session": induction}),
            ("critic", {"session": induction}),
            ("designer", {"session": induction}),
        ]:
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.engine.start(self.sid, target, **options)
        self.assertEqual(len(self.model.calls), 2)
        self.assertEqual(len(self.store.get(self.sid)["runs"]), 1)

    def test_selected_snapshot_and_sections_for_writing(self):
        coder = self.engine.start(self.sid, "coder")
        ggt = self.engine.start(self.sid, "ggt", session=coder)
        with self.store.edit(self.sid) as s:
            s["question"] = "Revised question?"
            add_source(s, "New", "Memo", "", "New thought", "Researcher memo")
        rid = self.engine.start(self.sid, "writer", session=ggt, sections=["Method", "Summary"])
        data = self.model.calls[-1][1]
        self.assertEqual(set(data["handoffs"]), {"coder", "ggt"})
        self.assertNotEqual(data["question"], "Revised question?")
        self.assertEqual(len(data["sources"]), 1)
        api = StudyAPI(self.store, self.model)
        _, _, draft = api.get(f"/api/studies/{self.sid}/runs/{rid}/draft")
        self.assertIn("## Method", draft.decode())
        self.assertIn("## Summary", draft.decode())
        self.assertNotIn("## Findings", draft.decode())
        self.assertIn(ggt, draft.decode())
        self.assertIn("[^1]:", draft.decode())
        run = public_study(self.store.get(self.sid))["runs"][-1]
        self.assertNotIn("attempts", run)
        self.assertNotIn("handoffs", run)

    def test_pilot_is_scoped_to_consent_and_excluded_from_analysis(self):
        with self.assertRaises(ValueError):
            self.engine.start(self.sid, "twin", "Why?", source_id="S01")
        pilot = self.engine.start(self.sid, "twin", "Why?", source_id="S01", consent=True)
        with self.assertRaises(ValueError):
            self.engine.start(self.sid, "writer", session=pilot, sections=["Summary"])
        self.engine.start(self.sid, "induction")
        self.assertEqual(self.model.calls[-1][1]["handoffs"], {})

    def test_reviewed_followup_never_starts_another_run(self):
        induction = self.engine.start(self.sid, "induction")
        theory = self.engine.start(self.sid, "theorist", session=induction)
        check = self.engine.start(self.sid, "critic", session=theory)
        with self.assertRaises(ValueError):
            self.engine.start(self.sid, "designer", session=check)
        design = self.engine.start(self.sid, "designer", session=check, interpretation="My reading")
        api = StudyAPI(self.store, self.model)
        child = api.action(
            ["api", "studies", self.sid, "runs", design, "follow-up"], {"start_analysis": True}
        )
        study = self.store.get(child["id"])
        self.assertEqual(study["runs"], [])
        self.assertIn("My reading", report(study))
        self.assertEqual(len(self.model.calls), 7)

    @patch("contempqual.engine.discover")
    def test_web_discovery_requires_explicit_selection(self, search):
        topic = new_study("Coffee", "How is it chosen?")
        self.store.create(topic)
        self.engine.start(topic["id"], "curator")
        with self.assertRaises(ValueError):
            self.engine.start(topic["id"], "induction")
        search.assert_not_called()
        search.return_value = [
            {"title": "Coffee", "text": "I choose this brand.", "url": "https://example.org/coffee"}
        ]
        self.engine.start(topic["id"], "curator", search=True)
        search.assert_called_once()
        self.assertIn("https://example.org/coffee", report(self.store.get(topic["id"])))
        self.assertEqual([a for a, _ in self.model.calls], ["curator", "curator"])

    def test_rejected_quotation_retry_runs_only_selected_agent(self):
        self.model.invalid_role = "coder"
        rid = self.engine.start(self.sid, "coder")
        self.assertEqual(self.store.get(self.sid)["runs"][0]["status"], "failed")
        self.model.invalid_role = None
        self.engine.retry(self.sid, rid)
        self.assertEqual(self.store.get(self.sid)["runs"][0]["status"], "complete")
        self.assertEqual([a for a, _ in self.model.calls], ["coder"] * 3)

    def test_concurrent_start_is_blocked(self):
        with patch("contempqual.engine.background") as background:
            self.engine.start(self.sid, "coder")
            with self.assertRaises(Conflict):
                self.engine.start(self.sid, "induction")
            background.assert_called_once()

    def test_source_id_and_exact_quote_are_both_required(self):
        sources = [{"id": "S01", "text": "A real passage"}]
        for cites in (
            [],
            [{"source_id": "S02", "quote": "real"}],
            [{"source_id": "S01", "quote": ""}],
            [{"source_id": "S01", "quote": "a paraphrase"}],
        ):
            with self.assertRaises(ValueError):
                check_evidence(cites, sources)

    def test_restart_and_duplicate_followup(self):
        rid = self.engine.start(self.sid, "coder")
        with self.store.edit(self.sid) as s:
            s["chat_busy"] = True
            s["runs"][0]["status"] = "running"
        recovered = Sessions(self.db).open(self.store.session_id, owner="researcher").get(self.sid)
        self.assertFalse(recovered["chat_busy"])
        self.assertEqual(recovered["runs"][0]["status"], "failed")

        def follow(i):
            child = new_study("Next", "Which mechanism?", {"id": self.sid, "run": rid})
            return self.store.create_followup(self.sid, rid, 0, child)["id"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            children = list(pool.map(follow, range(2)))
        self.assertEqual(children[0], children[1])
        self.assertEqual(len(self.store.all()), 2)
