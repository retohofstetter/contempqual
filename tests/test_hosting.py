import io
import json
import sqlite3
import tempfile
import unittest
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

    def request(self, path, data=None, session=""):
        body = json.dumps(data).encode() if data is not None else b""
        env = {
            "PATH_INFO": path,
            "REQUEST_METHOD": "POST" if data is not None else "GET",
            "wsgi.input": io.BytesIO(body),
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": str(len(body)),
        }
        env["HTTP_X_CQ_SESSION"] = session
        status = []
        result = self.app(env, lambda line, headers: status.append(int(line.split()[0])))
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

    def test_public_directory_lists_named_empty_sessions_and_survives_restart(self):
        self.assertEqual(self.request("/api/workspace")[1]["studies"], [])
        self.assertEqual(self.request("/api/sessions")[1], [])
        _, session = self.request("/api/sessions", {"name": "Brand tattoos"})
        self.app = create_app(str(self.db))
        self.assertEqual(self.request("/api/sessions")[1], [{"id": session["id"], "name": "Brand tattoos"}])
        workspace = self.request("/api/workspace", session=session["id"])[1]
        self.assertEqual(workspace["studies"], [])
        self.assertEqual(workspace["session_name"], "Brand tattoos")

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
        self.assertEqual([a["id"] for a in steps], ["evidence", "induction", "theorist", "designer"])
        self.assertTrue(all(a["skills"] for a in steps))
        self.assertIn("coder", [a["id"] for a in workspace["historical_agents"]])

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
        self.assertEqual(self.request(path, session=legacy_session)[1]["sources"], legacy["sources"])
        docs = self.request("/api/workspace", session=legacy_session)[1]["studies"]
        self.assertEqual([s["id"] for s in docs], [legacy["id"]])
        self.assertEqual(self.request("/api/studies/" + demo["id"], session=legacy_session)[0], 404)
        self.request("/api/sessions/publish", {"name": "Our project"}, legacy_session)
        self.assertIn({"id": legacy_session, "name": "Our project"}, self.request("/api/sessions")[1])
