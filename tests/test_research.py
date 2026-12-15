import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from contempqual.agents import BY_ID, FRAMEWORK, OPERATIONS, check_evidence
from contempqual.engine import Conflict, Engine
from contempqual.server import StudyAPI, public_study, report
from contempqual.store import Sessions, add_source, new_study


class RecordedModel:
    name = "test-inference"
    ready = True

    def __init__(self):
        self.calls = []
        self.invalid_role = None

    def call(self, name, messages, schema):
        data = json.loads(messages[1]["content"])
        self.calls.append((name, data))
        meta = {"model": self.name}
        a = BY_ID[name]
        evidence = []
        if data["sources"]:
            src = data["sources"][0]
            quote = "a fabricated quote" if name == self.invalid_role else src["text"][:24]
            evidence.append({"source_id": src["id"], "quote": quote})
        if name in ("writer", "theorist"):
            return {
                section: {a.body: "Interpretation", "evidence": evidence} for section in schema["properties"]
            }, meta
        headings = ["Care", "Control"] if name in ("induction", "contrast") else [name]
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
        self.store = Sessions(self.db).create()
        study = new_study("Household purchases", "How do shoppers choose a gift?")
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
        self.assertCountEqual(mapped, BY_ID.keys())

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
            ["scout", "induction", "contrast", "contrast", "theorist", "lens"],
        )
        for run in self.store.get(self.sid)["runs"]:
            self.assertEqual(list(run["outputs"]), [run["target"]])
            self.assertEqual(run["status"], "complete")

    def test_missing_choices_do_not_launch_other_agents(self):
        induction = self.engine.start(self.sid, "induction")
        for target, options in [
            ("team", {}),
            ("theorist", {}),
            ("ggt", {}),
            ("lens", {"session": induction}),
            ("contrast", {"session": induction}),
            ("critic", {"session": induction}),
            ("designer", {"session": induction}),
        ]:
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.engine.start(self.sid, target, **options)
        self.assertEqual(len(self.model.calls), 1)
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
        self.assertEqual(len(self.model.calls), 4)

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
        recovered = Sessions(self.db).open(self.store.session_id).get(self.sid)
        self.assertFalse(recovered["chat_busy"])
        self.assertEqual(recovered["runs"][0]["status"], "failed")

        def follow(i):
            child = new_study("Next", "Which mechanism?", {"id": self.sid, "run": rid})
            return self.store.create_followup(self.sid, rid, 0, child)["id"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            children = list(pool.map(follow, range(2)))
        self.assertEqual(children[0], children[1])
        self.assertEqual(len(self.store.all()), 2)
