import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from contempqual.server import create_app


class HostedWorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "workspace.sqlite3"
        env = patch.dict(os.environ, {"RENDER": "true", "CQ_WORKSPACE_PASSWORD": "local-test-only"})
        env.start()
        self.addCleanup(env.stop)
        self.app = create_app(str(self.db))

    def request(self, path, data=None, authenticated=False):
        body = json.dumps(data).encode() if data else b""
        env = {
            "PATH_INFO": path,
            "REQUEST_METHOD": "POST" if data else "GET",
            "wsgi.input": io.BytesIO(body),
            "CONTENT_TYPE": "application/json",
            "CONTENT_LENGTH": str(len(body)),
        }
        if authenticated:
            env["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(b"researcher:local-test-only").decode()
        status = []
        result = self.app(env, lambda line, headers: status.append(int(line.split()[0])))
        return status[0], json.loads(b"".join(result))

    def test_health_is_public_and_study_routes_require_sign_in(self):
        self.assertEqual(self.request("/healthz")[0], 200)
        self.assertEqual(self.request("/api/workspace")[0], 401)
        self.assertEqual(
            self.request("/api/studies", {"title": "Example", "question": "Which case?"})[0], 401
        )
        self.assertEqual(self.request("/api/workspace", authenticated=True)[0], 200)

    def test_authenticated_study_survives_restart(self):
        status, new = self.request(
            "/api/studies", {"title": "Diary study", "question": "What changed?"}, True
        )
        self.assertEqual(status, 200)
        self.app = create_app(str(self.db))
        _, saved = self.request("/api/studies/" + new["id"], authenticated=True)
        self.assertEqual(saved["question"], "What changed?")

    def test_hosted_process_requires_password(self):
        with patch.dict(os.environ, {"CQ_WORKSPACE_PASSWORD": ""}):
            with self.assertRaisesRegex(RuntimeError, "CQ_WORKSPACE_PASSWORD"):
                create_app(str(self.db))
