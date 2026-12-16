import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path

from contempqual.server import create_app
from contempqual.store import new_study


class HostedWorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "workspace.sqlite3"
        self.app = create_app(str(self.db))
        self.app.model.ready = False
        self.cookie = ""

    def request(self, path, data=None, session="", content_type="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        env = {
            "PATH_INFO": path,
            "REQUEST_METHOD": "POST" if data is not None else "GET",
            "wsgi.input": io.BytesIO(body),
            "CONTENT_TYPE": content_type,
            "CONTENT_LENGTH": str(len(body)),
        }
        env["HTTP_X_CQ_SESSION"] = session
        env["HTTP_COOKIE"] = self.cookie
        status = []

        def start_response(line, headers):
            status.append(int(line.split()[0]))
            cookie = dict(headers).get("Set-Cookie")
            if cookie:
                self.assertIn("HttpOnly", cookie)
                self.assertIn("SameSite=Strict", cookie)
                self.assertNotIn("Max-Age", cookie)
                self.assertNotIn("Expires", cookie)
                self.cookie = cookie.split(";")[0]

        result = self.app(env, start_response)
        body = b"".join(result)
        return status[0], body if path == "/" else json.loads(body)

    def session(self):
        status, data = self.request("/api/sessions", {})
        self.assertEqual(status, 201)
        self.assertRegex(data["id"], r"^[0-9a-f]{32}$")
        return data["id"]

    def test_public_entry_and_isolated_studies(self):
        self.assertEqual(self.request("/")[0], 200)
        self.assertEqual(self.request("/healthz")[0], 200)
        a, b = self.session(), self.session()
        self.assertNotEqual(a, b)
        self.assertEqual(self.request("/api/workspace", session=a)[1]["studies"], [])
        sid = self.request("/api/studies", {"title": "Coffee", "question": "Why choose it?"}, a)[1]["id"]
        path = "/api/studies/" + sid
        self.assertEqual(self.request(path, session=a)[1]["title"], "Coffee")
        self.assertNotIn(sid, [s["id"] for s in self.request("/api/workspace", session=b)[1]["studies"]])
        for other in ("", "unknown", b):
            for suffix in ("", "/audit", "/report"):
                self.assertEqual(self.request(path + suffix, session=other)[0], 404)
            self.assertEqual(self.request(path + "/question", {"question": "Changed?", "reason": "Test"}, other)[0], 404)

    def test_session_and_study_survive_restart(self):
        session = self.session()
        status, new = self.request(
            "/api/studies", {"title": "Diary study", "question": "What changed?"}, session
        )
        self.assertEqual(status, 200)
        self.app = create_app(str(self.db))
        _, saved = self.request("/api/studies/" + new["id"], session=session)
        self.assertEqual(saved["question"], "What changed?")

    def test_evidence_requires_phenomenon_and_keeps_the_question_optional(self):
        data = {"agent": "evidence", "kind": "Document", "text": "An article about AI companions.",
                "provenance": "Synthetic material", "request_id": "first"}
        self.assertEqual(self.request("/api/evidence", {**data, "question": "Why love AI?"})[0], 400)
        self.assertEqual(self.request("/api/sessions")[1], [])
        data["phenomenon"] = "Falling in love with AI companions"
        status, saved = self.request("/api/evidence", data)
        self.assertEqual(status, 200)
        self.assertEqual(saved["study"]["phenomenon"], data["phenomenon"])
        self.assertEqual(saved["study"]["question"], "")
        self.assertEqual(saved["study"]["sources"][0]["provenance"], "Synthetic material")
        self.assertEqual(self.request("/api/workspace")[1]["provenance"],
                         ["Empirical material", "Researcher memo", "Synthetic material"])

    def test_start_from_evidence_retries_and_reopens_at_selected_agent(self):
        data = {
            "agent": "induction", "text": "I kept the ticket.", "kind": "Interview",
            "provenance": "Fictional example", "request_id": "first",
        }
        with patch("contempqual.engine.background") as dispatch:
            status, result = self.request("/api/evidence", data)
            self.assertEqual(status, 200)
            dispatch.assert_not_called()
        session = result["session_id"]
        study = result["study"]
        self.assertEqual(study["entry_agent"], "induction")
        self.assertEqual(study["question"], "")
        self.assertEqual(study["runs"], [])
        self.assertEqual(study["sources"][0]["text"], data["text"])
        self.assertEqual(study["sources"][0]["provenance"], "Synthetic material")
        self.app = create_app(str(self.db))
        self.assertEqual(self.request("/api/evidence", data), (200, result))
        self.assertEqual(len(self.request("/api/sessions")[1]), 1)
        self.assertEqual(len(self.request("/api/workspace", session=session)[1]["studies"]), 1)
        path = "/api/studies/" + study["id"]
        self.assertEqual(self.request(path + "/question", {"question": "Why?"}, session)[0], 200)
        self.assertEqual(self.request(path + "/title", {"title": "Tickets"}, session)[0], 200)
        reopened = self.request(path, session=session)[1]
        self.assertEqual(reopened["question"], "Why?")
        self.assertEqual(reopened["title"], "Tickets")
        self.assertEqual(reopened["entry_agent"], "induction")
        self.cookie = ""
        self.assertEqual(self.request("/api/evidence", data, session)[0], 404)
        self.assertNotEqual(self.request("/api/evidence", data)[1]["session_id"], session)

    def test_invalid_evidence_creates_no_session_and_existing_session_is_reused(self):
        data = {
            "agent": "designer", "text": "I kept it.", "title": "Diary.txt", "kind": "Diary",
            "provenance": "Fictional example", "request_id": "diary",
        }
        for invalid in ({"text": " "}, {"text": "a" * 18001}, {"agent": "unknown"}):
            self.assertEqual(self.request("/api/evidence", {**data, **invalid})[0], 400)
        self.assertEqual(self.request("/api/sessions")[1], [])
        session = self.session()
        _, result = self.request("/api/evidence", data, session)
        self.assertEqual(result["session_id"], session)
        self.assertEqual(result["study"]["title"], "Diary.txt")
        self.assertEqual(len(self.request("/api/sessions")[1]), 1)

    def test_word_preview_retains_text_and_does_not_create_a_session(self):
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        document = io.BytesIO()
        with zipfile.ZipFile(document, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", (
                '<w:document xmlns:w="urn:word"><w:body><w:p><w:r><w:t>Café</w:t></w:r>'
                '<w:r><w:t> visit</w:t></w:r></w:p><w:p><w:r><w:t>Tea</w:t><w:br/>'
                '<w:t>please</w:t></w:r></w:p></w:body></w:document>'
            ))
        result = self.request("/api/word-text", document.getvalue(), content_type=mime)
        self.assertEqual(result, (200, {"text": "Café visit\nTea\nplease"}))
        self.assertEqual(self.request("/api/word-text", b"invalid", content_type=mime)[0], 400)
        self.assertEqual(self.request("/api/sessions")[1], [])

    def test_private_directory_lists_named_empty_sessions_and_survives_restart(self):
        self.assertEqual(self.request("/api/workspace")[1]["studies"], [])
        self.assertEqual(self.request("/api/sessions")[1], [])
        _, session = self.request("/api/sessions", {"name": "Brand tattoos"})
        self.app = create_app(str(self.db))
        self.assertEqual(self.request("/api/sessions")[1], [{"id": session["id"], "name": "Brand tattoos"}])
        workspace = self.request("/api/workspace", session=session["id"])[1]
        self.assertEqual(workspace["studies"], [])
        self.assertEqual(workspace["session_name"], "Brand tattoos")

    def test_sessions_are_private_to_the_browser_even_with_a_session_link(self):
        session = self.session()
        first_browser = self.cookie
        _, study = self.request("/api/studies", {"title": "Tea", "question": "Why tea?"}, session)
        path = "/api/studies/" + study["id"]
        self.cookie = ""
        self.assertEqual(self.request("/api/sessions")[1], [])
        other = self.session()
        for url in ("/api/workspace", path, path + "/report", path + "/audit"):
            self.assertEqual(self.request(url, session=session)[0], 404)
        self.assertEqual(self.request(path + "/sources", {}, session)[0], 404)
        self.assertEqual([row["id"] for row in self.request("/api/sessions")[1]], [other])
        self.cookie = first_browser
        self.assertEqual([row["id"] for row in self.request("/api/sessions")[1]], [session])
        self.assertEqual(self.request(path, session=session)[1]["title"], "Tea")

    def test_source_retry_after_restart_adds_one_source_and_one_event(self):
        session = self.session()
        _, study = self.request("/api/studies", {"title": "Tea", "question": "Why tea?"}, session)
        path = "/api/studies/" + study["id"]
        data = {
            "title": "Notes", "text": "Breakfast tea", "kind": "Interview",
            "provenance": "Fictional example", "request_id": "submission-1",
        }
        status, first = self.request(path + "/sources", data, session)
        self.assertEqual(status, 200)
        self.app = create_app(str(self.db))
        self.assertEqual(self.request(path + "/sources", data, session), (200, first))
        self.assertEqual(self.request(path + "/sources", {**data, "text": "Changed"}, session)[0], 409)
        saved = self.request(path, session=session)[1]
        self.assertEqual(saved["sources"], [first])
        self.assertEqual(len(saved["journal"]), 2)
        self.assertNotIn("source_requests", saved)
        data["request_id"] = "submission-2"
        self.assertEqual(self.request(path + "/sources", data, session)[1]["id"], "S02")

    def test_previously_listed_session_is_archived_on_upgrade(self):
        self.db = self.db.with_name("public.sqlite3")
        with sqlite3.connect(self.db) as conn:
            conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, name TEXT)")
            conn.execute("INSERT INTO sessions VALUES ('old', 'Public study')")
        self.app = create_app(str(self.db))
        self.assertEqual(self.request("/api/sessions")[1], [])
        self.assertEqual(self.request("/api/workspace", session="old")[0], 404)
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT name, owner FROM sessions").fetchone(), ("Public study", None))

    def test_new_and_preexisting_topics_wait_for_manual_selection(self):
        session = self.session()
        path = "/api/studies"
        topic = {"title": "Brand tattoos", "question": "Why choose a brand tattoo?"}
        _, old = self.request(path, topic, session)
        self.app.model.ready = True
        with patch("contempqual.engine.background") as dispatch:
            _, new = self.request(path, topic, session)
            for doc in (new, old, old):
                status, study = self.request(path + "/" + doc["id"] + "/open", {}, session)
                self.assertEqual(status, 200)
                self.assertEqual(study["runs"], [])
                self.assertNotIn("messages", study)
            self.assertEqual(self.request(path + "/" + new["id"] + "/chat", {"message":"Start"}, session)[0], 404)
            dispatch.assert_not_called()

    def test_workspace_exposes_four_independent_steps(self):
        _, workspace = self.request("/api/workspace")
        steps = workspace["agents"]
        self.assertEqual([a["id"] for a in steps], ["evidence", "analysis", "theorist", "designer"])
        self.assertEqual(steps[1]["name"], "Analysis Agent")
        self.assertEqual(len(workspace["approaches"]), 7)
        self.assertEqual(len(workspace["progressions"]), 4)
        self.assertIn("induction", [a["id"] for a in workspace["historical_agents"]])
        self.assertTrue(all(a["skills"] for a in steps))
        self.assertIn("coder", [a["id"] for a in workspace["historical_agents"]])

    def test_batch_upload_is_atomic_and_repeatable(self):
        source = {"kind": "Interview", "provenance": "Fictional example", "text": "One"}
        payload = {"agent": "analysis", "request_id": "first", "phenomenon": "Shopping",
                   "sources": [source, {**source, "text": "Two"}]}
        status, result = self.request("/api/evidence", payload)
        self.assertEqual(status, 200)
        self.assertEqual(self.request("/api/evidence", payload), (200, result))
        study = result["study"]
        self.assertEqual(study["title"], "Shopping")
        self.assertEqual([s["text"] for s in study["sources"]], ["One", "Two"])
        path = "/api/studies/" + study["id"]
        session = result["session_id"]
        bad = {"sources": [source, {**source, "text": ""}]}
        self.assertEqual(self.request(path + "/sources", bad, session)[0], 400)
        self.assertEqual(len(self.request(path, session=session)[1]["sources"]), 2)

    def test_question_only_entry_does_not_fabricate_material(self):
        payload = {"agent": "designer", "request_id": "first", "planning": True, "question": "Why?"}
        status, result = self.request("/api/evidence", payload)
        self.assertEqual(status, 200)
        self.assertEqual(result["study"]["sources"], [])
        self.assertEqual(result["study"]["runs"], [])

    def test_create_with_interview_stores_material_and_role_only(self):
        session = self.session()
        self.app.model.ready = True
        with patch("contempqual.engine.background"):
            status, doc = self.request("/api/studies", {
                "title": "Coffee", "question": "Why choose the brand?", "material": "It reminds me of home.",
                "kind": "Interview", "researcher_role": "Analyst",
            }, session)
        self.assertEqual(status, 200)
        study = self.request("/api/studies/" + doc["id"], session=session)[1]
        source, = study["sources"]
        self.assertEqual(study["runs"], [])
        self.assertEqual(study["researcher_role"], "Analyst")
        self.assertEqual(source["kind"], "Interview")
        self.assertEqual(source["provenance"], "Empirical material")
        self.assertEqual(source["text"], "It reminds me of home.")

    def test_legacy_database_migration_is_private_and_idempotent(self):
        self.db = self.db.with_name("legacy.sqlite3")
        legacy = new_study("Research in progress", "How do people choose?")
        demo = new_study("The delegated grocery shop", "Example?", demo=True)
        with sqlite3.connect(self.db) as conn:
            conn.execute("CREATE TABLE studies (id TEXT PRIMARY KEY, doc TEXT NOT NULL)")
            conn.execute("INSERT INTO studies VALUES (?, ?)", (legacy["id"], json.dumps(legacy)))
            conn.execute("INSERT INTO studies VALUES (?, ?)", (demo["id"], json.dumps(demo)))
        self.app = create_app(str(self.db))
        with sqlite3.connect(self.db) as conn:
            legacy_session = conn.execute("SELECT session_id FROM studies").fetchone()[0]
        path = "/api/studies/" + legacy["id"]
        self.assertEqual(self.request("/api/sessions")[1], [])
        self.assertEqual(self.request(path, session=self.session())[0], 404)
        self.app = create_app(str(self.db))
        self.assertEqual(self.request(path, session=legacy_session)[0], 404)
        self.assertEqual(self.request("/api/workspace", session=legacy_session)[0], 404)
        self.assertEqual(self.request("/api/studies/" + demo["id"], session=legacy_session)[0], 404)
        with sqlite3.connect(self.db) as conn:
            row = conn.execute("SELECT doc, session_id FROM studies WHERE id=?", (legacy["id"],)).fetchone()
            self.assertEqual(json.loads(row[0]), legacy)
            self.assertEqual(row[1], legacy_session)
