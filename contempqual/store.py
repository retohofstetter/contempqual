import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from .agents import DEFAULT_METHOD, ROLES

CORPUS_LIMIT = 18000
SOURCE_LIMIT = 24
SYNTHETIC = "Synthetic material"


def source_provenance(value):
    return SYNTHETIC if value in ("Fictional example", "Fictional material") else value


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def uid(prefix):
    return prefix + "-" + uuid4().hex[:10]


def event(study, actor, text):
    study["journal"].append({"at": now(), "actor": actor, "text": text})


def new_study(title, question, parent=None, demo=False):
    doc = {
        "id": uid("study"),
        "title": title,
        "question": question,
        "method": dict(DEFAULT_METHOD),
        "researcher_role": ROLES[0],
        "parent": parent,
        "demo": demo,
        "created": now(),
        "sources": [],
        "runs": [],
        "journal": [],
    }
    event(doc, "Researcher", "Opened this study.")
    return doc


def add_source(s, title, kind, origin, body, provenance, *, url=None):
    source = {
        "id": f"S{len(s['sources']) + 1:02d}",
        "title": title,
        "kind": kind,
        "context": origin,
        "text": body,
        "provenance": source_provenance(provenance),
        "added": now(),
    }
    if url:
        source["url"] = url
    s["sources"].append(source)
    event(s, "Data Collection Agent" if url else "Researcher", f"Added {source['id']} ({title})")
    return source


class Sessions:
    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS studies (
                    id TEXT PRIMARY KEY, doc TEXT NOT NULL, session_id TEXT NOT NULL
                )
            """)
            if "session_id" not in {row[1] for row in conn.execute("PRAGMA table_info(studies)")}:
                conn.execute("ALTER TABLE studies ADD COLUMN session_id TEXT")
                conn.execute("UPDATE studies SET session_id=?", (uuid4().hex,))
            conn.execute("CREATE INDEX IF NOT EXISTS studies_session ON studies(session_id)")
            conn.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, name TEXT)")
            if "owner" not in {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}:
                # Previously public session IDs cannot establish ownership.
                conn.execute("ALTER TABLE sessions ADD COLUMN owner TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS sessions_owner ON sessions(owner)")
            # Preserve old link-only sessions, including those containing just the retired demo.
            conn.execute("INSERT OR IGNORE INTO sessions(id) SELECT DISTINCT session_id FROM studies")
            interrupted = conn.execute("""
                SELECT id, doc FROM studies WHERE json_extract(doc, '$.chat_busy') OR EXISTS (
                    SELECT 1 FROM json_each(doc, '$.runs') WHERE json_extract(value, '$.status')='running'
                    OR json_extract(value, '$.guidance_pending')
                )
            """)
            for sid, raw in interrupted.fetchall():
                study = json.loads(raw)
                study["chat_busy"] = False
                for run in study["runs"]:
                    run.pop("guidance_pending", None)
                    if run["status"] == "running":
                        run.update(status="failed", error="Server restarted during the analysis.", active=[])
                event(study, "System", "The interrupted operation was closed. Completed outputs are preserved.")
                conn.execute("UPDATE studies SET doc=? WHERE id=?", (json.dumps(study), sid))

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=20)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def create(self, name="", *, owner):
        session_id = uuid4().hex
        with self.connect() as conn:
            return self._insert_session(conn, session_id, name or "Session " + session_id[:8], owner)

    def _insert_session(self, conn, session_id, name, owner):
        conn.execute("INSERT INTO sessions(id, name, owner) VALUES (?, ?, ?)", (session_id, name, owner))
        return Store(self, session_id, name)

    def start_with_evidence(self, owner, store, doc):
        """Create the session and first source together, or reopen a retried submission."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            previous = conn.execute(
                """SELECT sessions.id, sessions.name FROM sessions
                   JOIN studies ON studies.session_id=sessions.id
                   WHERE sessions.owner=? AND studies.id=?""",
                (owner, doc["id"]),
            ).fetchone()
            if previous:
                store = Store(self, *previous)
                return store, store._read(conn, doc["id"])
            if not store:
                store = self._insert_session(conn, uuid4().hex, doc["title"][:80], owner)
            store._insert(conn, doc)
            return store, doc

    def directory(self, owner):
        with self.connect() as conn:
            rows = conn.execute("SELECT id, name FROM sessions WHERE owner=? ORDER BY rowid DESC", (owner,))
            return [{"id": sid, "name": name} for sid, name in rows]

    def open(self, session_id, *, owner):
        with self.connect() as conn:
            row = conn.execute(
                "SELECT name FROM sessions WHERE id=? AND owner=?", (session_id, owner)
            ).fetchone()
            if not row:
                raise KeyError("Session not found.")
        return Store(self, session_id, row[0])


class Store:
    def __init__(self, sessions, session_id, name):
        self.sessions = sessions
        self.session_id = session_id
        self.name = name

    def _insert(self, conn, doc):
        conn.execute(
            "INSERT INTO studies(id, session_id, doc) VALUES (?, ?, ?)",
            (doc["id"], self.session_id, json.dumps(doc)),
        )

    def _save(self, conn, doc):
        conn.execute(
            "UPDATE studies SET doc=? WHERE session_id=? AND id=?",
            (json.dumps(doc), self.session_id, doc["id"]),
        )

    def create(self, doc):
        with self.sessions.connect() as conn:
            self._insert(conn, doc)

    def create_followup(self, parent_id, run_id, index, child):
        """Record both ends of a study link together. A repeated selection reopens it."""
        with self.sessions.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            parent = self._read(conn, parent_id)
            run = next(r for r in parent["runs"] if r["id"] == run_id)
            links = run.setdefault("followups", {})
            if str(index) in links:
                return self._read(conn, links[str(index)])
            links[str(index)] = child["id"]
            event(parent, "Researcher", "Opened follow-up study " + child["title"])
            self._insert(conn, child)
            self._save(conn, parent)
            return child

    def all(self):
        with self.sessions.connect() as conn:
            rows = conn.execute("""
                SELECT doc FROM studies WHERE session_id=? AND json_extract(doc,'$.demo') IS NOT 1 ORDER BY rowid
            """, (self.session_id,))
            return [json.loads(row[0]) for row in rows]

    def get(self, sid):
        with self.sessions.connect() as conn:
            return self._read(conn, sid)

    def _read(self, conn, sid):
        row = conn.execute("""
            SELECT doc FROM studies WHERE session_id=? AND id=? AND json_extract(doc,'$.demo') IS NOT 1
        """, (self.session_id, sid)).fetchone()
        if not row:
            raise KeyError("Study not found.")
        study = json.loads(row[0])
        # Normalize source labels on read, preserving the original model-call audit.
        for record in [study, *study["runs"]]:
            for source in record.get("sources", []):
                if "provenance" in source:
                    source["provenance"] = source_provenance(source["provenance"])
        study.setdefault("method", dict(DEFAULT_METHOD))
        study.setdefault("researcher_role", ROLES[0])
        return study

    @contextmanager
    def edit(self, sid):
        with self.sessions.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            doc = self._read(conn, sid)
            yield doc
            self._save(conn, doc)
