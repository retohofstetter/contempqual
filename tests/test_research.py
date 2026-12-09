import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from contempqual.agents import BY_ID, FRAMEWORK, check_evidence
from contempqual.engine import Conflict, Engine
from contempqual.server import StudyAPI, public_study, report
from contempqual.provider import ModelError
from contempqual.store import Sessions, add_source, new_study


class RecordedModel:
    name = "test-inference"
    ready = True

    def __init__(self):
        self.calls = []
        self.invalid_role = None
        self.action = "run_team"

    def call(self, name, messages, schema):
        data = json.loads(messages[1]["content"])
        self.calls.append((name, data))
        meta = {"model": self.name}
        if name == "orchestrate":
            return {
                "action": self.action,
                "specialist": "curator",
                "focus": "Check the gift purchases.",
                "reply": "I can examine that question.",
                "evidence": [],
                "suggestions": ["Compare gift purchases with everyday purchases.", "Which accounts mention price?"],
            }, meta
        a = BY_ID[name]
        evidence = []
        if data["sources"]:
            src = data["sources"][0]
            quote = "a fabricated quote" if name == self.invalid_role else src["text"][:24]
            evidence.append({"source_id": src["id"], "quote": quote})
        return {
            "items": [{a.heading: name, a.body: "Interpret the supplied material.", "evidence": evidence}]
        }, meta


class ResearchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = os.path.join(folder.name, "research.sqlite")
        self.store = Sessions(self.db).create()
        study = new_study("Household purchases", "How do shoppers choose a gift?")
        add_source(study, "Gift selection", "Interview", "", "I pick the coffee myself when it is a gift.", "Empirical material")
        self.store.create(study)
        self.sid = study["id"]
        self.model = RecordedModel()
        self.engine = Engine(self.store, self.model)
        patcher = patch("contempqual.engine.background", lambda fn, *args: fn(*args))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_seven_roles_cover_the_five_recommendations(self):
        self.assertEqual(len(FRAMEWORK), 5)
        mapped = [role for principle in FRAMEWORK for role in principle["roles"]]
        self.assertCountEqual(mapped, BY_ID.keys())

    @patch("contempqual.engine.discover")
    def test_opening_topic_concurrently_collects_and_analyzes_once(self, discover):
        topic = new_study("Brand tattoos", "Why choose a brand tattoo?")
        page = {"title": "An interview", "url": "https://example.com/interview", "text": "This one reminds me of my hometown."}
        discover.return_value = [page]
        self.store.create(topic)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(self.engine.begin_topic, [topic["id"], topic["id"]]))
        discover.assert_called_once_with(self.model, topic["title"], topic["question"])
        self.assertCountEqual([name for name, _ in self.model.calls], BY_ID)
        designer = dict(self.model.calls)["designer"]
        self.assertEqual(set(designer["handoffs"]), {"theorist", "critic", "curator"})
        self.assertNotIn("reviewed_interpretation", designer)
        inputs = dict(self.model.calls)["theorist"]
        self.assertEqual(inputs["question"], topic["question"])
        self.assertEqual(inputs["study_title"], topic["title"])
        study = self.store.get(topic["id"])
        src, = study["sources"]
        self.assertEqual(inputs["sources"], [src])
        self.assertEqual({k:src[k] for k in page}, page)
        self.assertTrue(src["added"])
        self.assertEqual(src["provenance"], "Public web excerpt")
        self.assertIn(page["url"], report(study))
        other = self.store.sessions.create()
        with self.assertRaises(KeyError):
            other.get(topic["id"])
        self.assertEqual(len(study["runs"]), 1)
        run = study["runs"][0]
        self.assertEqual(run["status"], "complete")
        item = run["outputs"]["theorist"]["result"]["items"][0]
        self.assertIn(item[BY_ID["theorist"].body], study["messages"][0]["text"])
        self.assertEqual(item["evidence"], study["messages"][0]["evidence"])
        self.assertEqual(study["messages"][0]["run"], run["id"])
        self.assertEqual([m["text"].splitlines()[0] for m in study["messages"]], [
            "Provisional explanations", "Negative-case checks", "Follow-up designs",
        ])
        self.assertIsNone(run["review"])
        follow = StudyAPI(self.store, self.model).action(
            ["api", "studies", topic["id"], "runs", run["id"], "follow-up"], {"title": "Next question"}
        )
        child = self.store.get(follow["id"])
        self.assertIn(item["mechanism"], child["parent"]["interpretation"])
        self.assertIn("Interpretation (Abductive theorist)", report(child))

    def test_open_continues_completed_legacy_topic_from_its_saved_outputs_once(self):
        rid = self.engine.start(self.sid, "theorist")
        with self.store.edit(self.sid) as study:
            run, = study["runs"]
            run["topic_start"] = True
            previous = run["outputs"]
        self.model.calls.clear()
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(self.engine.begin_topic, [self.sid, self.sid]))
        self.engine.begin_topic(self.sid)
        run, = self.store.get(self.sid)["runs"]
        self.assertEqual((run["id"], run["status"], run["target"]), (rid, "complete", "team"))
        self.assertCountEqual([name for name, _ in self.model.calls], ["curator", "critic", "designer"])
        self.assertEqual(previous, {name: run["outputs"][name] for name in previous})

    def test_chat_handoffs_review_and_export(self):
        self.engine.chat(self.sid, "Run the full team on the study.")
        s = self.store.get(self.sid)
        r = s["runs"][0]
        self.assertFalse(s["chat_busy"])
        self.assertEqual(r["status"], "review")
        self.assertNotIn("designer", r["outputs"])
        self.assertEqual(
            set(dict(self.model.calls)["theorist"]["handoffs"]), {"scout", "coder", "comparator"}
        )
        self.engine.review(self.sid, r["id"], "Safety may explain the hesitation.")
        ran = self.store.get(self.sid)
        self.assertEqual(ran["runs"][0]["status"], "complete")
        self.assertEqual(set(ran["runs"][0]["outputs"]), set(BY_ID))
        self.assertEqual(
            dict(self.model.calls)["designer"]["reviewed_interpretation"]["interpretation"],
            "Safety may explain the hesitation.",
        )
        self.assertIn("Safety may explain", report(ran))
        self.assertTrue(ran["runs"][0]["attempts"][0]["messages"])
        self.assertNotIn("attempts", public_study(ran)["runs"][0])

    def test_chat_suggestions_survive_reopening_and_can_be_sent_directly(self):
        self.model.action = "discuss"
        self.engine.chat(self.sid, "How could we develop this study?")
        reopened = self.store.sessions.open(self.store.session_id).get(self.sid)
        options = reopened["messages"][-1]["suggestions"]
        self.assertEqual(len(options), 2)
        self.model.action = "delegate"
        self.engine.chat(self.sid, options[0])
        after = self.store.get(self.sid)
        self.assertEqual([m["text"] for m in after["messages"] if m["role"] == "user"][-1], options[0])
        self.assertEqual(after["runs"][-1]["status"], "complete")

    @patch("contempqual.engine.discover")
    def test_followup_suggestion_starts_one_linked_analysis(self, discover):
        discover.return_value = [{"url": "https://example.org/gift", "title": "Gift", "text": "I recall choosing the gift for her."}]
        self.engine.begin_topic(self.sid)
        run, = self.store.get(self.sid)["runs"]
        api = StudyAPI(self.store, self.model)
        path = ["api", "studies", self.sid, "runs", run["id"], "follow-up"]
        data = {"index": 0, "start_analysis": True}
        child = api.action(path, data)
        self.assertEqual(child["id"], api.action(path, data)["id"])
        child_doc = self.store.get(child["id"])
        self.assertEqual(child_doc["question"], run["outputs"]["designer"]["result"]["items"][0]["question"])
        child_run, = child_doc["runs"]
        self.assertEqual(child_run["status"], "complete")
        self.assertCountEqual(child_run["outputs"], BY_ID)
        discover.assert_called_once()

    def test_rejected_quotation_stops_dependents_and_retry_reuses_valid_outputs(self):
        self.model.invalid_role = "coder"
        rid = self.engine.start(self.sid)
        run = self.store.get(self.sid)["runs"][0]
        self.assertEqual(run["status"], "failed")
        self.assertNotIn("theorist", run["outputs"])
        self.assertEqual([name for name, _ in self.model.calls].count("coder"), 2)
        self.model.invalid_role = None
        self.engine.retry(self.sid, rid)
        self.assertEqual(self.store.get(self.sid)["runs"][0]["status"], "review")
        self.assertEqual([name for name, _ in self.model.calls].count("scout"), 1)

    def test_source_free_planning_and_selective_delegation(self):
        s = new_study("A new phenomenon", "What should we observe?")
        self.store.create(s)
        self.model.action = "delegate"
        self.engine.chat(s["id"], "Ask the evidence planner about potential data.")
        r = self.store.get(s["id"])["runs"][0]
        self.assertEqual(r["status"], "complete")
        self.assertEqual(list(r["outputs"]), ["curator"])
        with patch("contempqual.engine.discover", side_effect=ModelError("No verified public pages")) as search:
            rid = self.engine.start(s["id"], "coder")
            r = self.store.get(s["id"])["runs"][-1]
            self.assertEqual(r["status"], "failed")
            self.assertIn("No verified", r["error"])
            with self.store.edit(s["id"]) as study:
                add_source(study, "Interview", "Interview", "", "I choose this brand.", "Empirical material")
            self.engine.retry(s["id"], rid)
            search.assert_called_once()
            r = self.store.get(s["id"])["runs"][-1]
            self.assertEqual(r["status"], "complete")
            self.assertEqual(r["sources"][0]["text"], "I choose this brand.")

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
        rid = self.engine.start(self.sid)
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

    def test_human_review_cannot_be_skipped(self):
        rid = self.engine.start(self.sid, "coder")
        with self.assertRaises(Conflict):
            self.engine.start(self.sid, "designer")
        with self.assertRaises(Conflict):
            self.engine.review(self.sid, rid, "A premature decision")
