import io
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from contempqual.server import create_app
from contempqual.store import example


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
        workspace = self.request("/api/workspace", session=a)[1]
        sid = workspace["studies"][0]["id"]
        path = "/api/studies/" + sid
        self.assertTrue(self.request(path, session=a)[1]["demo"])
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

    def test_new_and_preexisting_topics_start_on_create_or_open(self):
        session = self.session()
        path = "/api/studies"
        topic = {"title": "Brand tattoos", "question": "Why choose a brand tattoo?"}
        _, old = self.request(path, topic, session)
        self.app.model.ready = True
        with patch("contempqual.engine.background") as dispatch:
            _, new = self.request(path, topic, session)
            self.assertEqual(dispatch.call_count, 1)
            for doc in (new, old, old):
                status, study = self.request(path + "/" + doc["id"] + "/open", {}, session)
                self.assertEqual(status, 200)
                self.assertEqual(len(study["runs"]), 1)
                self.assertTrue(study["runs"][0]["topic_start"])
                self.assertEqual(study["runs"][0]["status"], "running")
            self.assertEqual(dispatch.call_count, 2)

    def test_create_with_interview_commissions_analysis_without_discovery(self):
        session = self.session()
        self.app.model.ready = True
        with patch("contempqual.engine.background"):
            status, doc = self.request("/api/studies", {
                "title": "Coffee", "question": "Why choose the brand?", "material": "It reminds me of home.",
            }, session)
        self.assertEqual(status, 200)
        study = self.request("/api/studies/" + doc["id"], session=session)[1]
        source, = study["sources"]
        run, = study["runs"]
        self.assertEqual(source["provenance"], "Empirical material")
        self.assertEqual(source["text"], "It reminds me of home.")
        self.assertEqual(run["source_ids"], [source["id"]])
        self.assertFalse(run["needs_web_sources"])

    def test_legacy_database_migration_is_private_and_idempotent(self):
        self.db = self.db.with_name("legacy.sqlite3")
        legacy = example()
        with sqlite3.connect(self.db) as conn:
            conn.execute("CREATE TABLE studies (id TEXT PRIMARY KEY, doc TEXT NOT NULL)")
            conn.execute("INSERT INTO studies VALUES (?, ?)", (legacy["id"], json.dumps(legacy)))
        self.app = create_app(str(self.db))
        with sqlite3.connect(self.db) as conn:
            legacy_session = conn.execute("SELECT session_id FROM studies").fetchone()[0]
        path = "/api/studies/" + legacy["id"]
        self.assertEqual(self.request(path, session=self.session())[0], 404)
        self.app = create_app(str(self.db))
        self.assertEqual(self.request(path, session=legacy_session)[1]["sources"], legacy["sources"])
