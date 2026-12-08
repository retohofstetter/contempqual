import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from contempqual.server import create_app
from contempqual.store import example


class HostedWorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "workspace.sqlite3"
        self.app = create_app(str(self.db))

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
