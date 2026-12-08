import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

CORPUS_LIMIT = 18000
SOURCE_LIMIT = 24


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
        "parent": parent,
        "demo": demo,
        "created": now(),
        "sources": [],
        "runs": [],
        "messages": [],
        "journal": [],
        "chat_busy": False,
    }
    event(doc, "Researcher", "Opened this study.")
    return doc


def example():
    s = new_study(
        "The delegated grocery shop",
        "When do shoppers take back control from an AI shopping assistant?",
        demo=True,
    )
    for title, kind, origin, body in [
        (
            "Interview with Mira",
            "Interview",
            "Invented interview excerpt",
            "I let it refill the basics. Oats are oats. But when it picked a birthday cake for my daughter, I emptied the cart and started again. Choosing the cake is part of the birthday for me.",
        ),
        (
            "A week of substitutions",
            "Diary",
            "Invented diary entry",
            "Tuesday: the assistant swapped my usual rice for a cheaper bag. I kept it. Friday: it switched the coffee I buy for my dad. I changed it back before checkout. He would have noticed.",
        ),
        (
            "Watching a reorder",
            "Field note",
            "Invented observation",
            "The shopper accepted the suggested flowers for a dinner host without opening the alternatives. At the milk suggestion, she paused, opened the label, and checked it for an allergen before continuing.",
        ),
    ]:
        add_source(s, title, kind, origin, body, "Fictional example")
    return s


def add_source(s, title, kind, origin, body, provenance, *, url=None):
    source = {
        "id": f"S{len(s['sources']) + 1:02d}",
        "title": title,
        "kind": kind,
        "context": origin,
        "text": body,
        "provenance": provenance,
        "added": now(),
    }
    if url:
        source["url"] = url
    s["sources"].append(source)
    event(s, "Orchestrator" if url else "Researcher", "Added " + source["id"] + " · " + title)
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
            interrupted = conn.execute("""
                SELECT id, doc FROM studies WHERE json_extract(doc, '$.chat_busy') OR EXISTS (
                    SELECT 1 FROM json_each(doc, '$.runs') WHERE json_extract(value, '$.status')='running'
                )
            """)
            for sid, raw in interrupted.fetchall():
                study = json.loads(raw)
                study["chat_busy"] = False
                for run in study["runs"]:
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

    def create(self):
        store = Store(self, uuid4().hex)
        store.create(example())
        return store

    def open(self, session_id):
        with self.connect() as conn:
            if not conn.execute("SELECT 1 FROM studies WHERE session_id=? LIMIT 1", (session_id,)).fetchone():
                raise KeyError("Session not found.")
        return Store(self, session_id)


class Store:
    def __init__(self, sessions, session_id):
        self.sessions = sessions
        self.session_id = session_id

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
            event(parent, "Researcher", "Opened follow-up study · " + child["title"])
            self._insert(conn, child)
            self._save(conn, parent)
            return child

    def all(self):
        with self.sessions.connect() as conn:
            rows = conn.execute("SELECT doc FROM studies WHERE session_id=? ORDER BY rowid", (self.session_id,))
            return [json.loads(row[0]) for row in rows]

    def get(self, sid):
        with self.sessions.connect() as conn:
            return self._read(conn, sid)

    def _read(self, conn, sid):
        row = conn.execute("SELECT doc FROM studies WHERE session_id=? AND id=?", (self.session_id, sid)).fetchone()
        if not row:
            raise KeyError("Study not found.")
        return json.loads(row[0])

    @contextmanager
    def edit(self, sid):
        with self.sessions.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            doc = self._read(conn, sid)
            yield doc
            self._save(conn, doc)
