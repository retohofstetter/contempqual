import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4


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


def add_source(s, title, kind, origin, body, provenance):
    source = {
        "id": f"S{len(s['sources']) + 1:02d}",
        "title": title,
        "kind": kind,
        "context": origin,
        "text": body,
        "provenance": provenance,
        "added": now(),
    }
    s["sources"].append(source)
    event(s, "Researcher", "Added " + source["id"] + " · " + title)
    return source


class Store:
    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE IF NOT EXISTS studies (id TEXT PRIMARY KEY, doc TEXT NOT NULL)")
            if not conn.execute("SELECT id FROM studies LIMIT 1").fetchone():
                doc = example()
                conn.execute("INSERT INTO studies VALUES (?, ?)", (doc["id"], json.dumps(doc)))
        for s in self.all():
            if s["chat_busy"] or any(r["status"] == "running" for r in s["runs"]):
                with self.edit(s["id"]) as d:
                    d["chat_busy"] = False
                    for r in d["runs"]:
                        if r["status"] == "running":
                            r.update(
                                status="failed", error="Server restarted during the analysis.", active=[]
                            )
                    event(
                        d, "System", "The interrupted operation was closed. Completed outputs are preserved."
                    )

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=20)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def create(self, doc):
        with self.connect() as conn:
            conn.execute("INSERT INTO studies VALUES (?, ?)", (doc["id"], json.dumps(doc)))

    def create_followup(self, parent_id, run_id, index, child):
        """Record both ends of a study link together. A repeated selection reopens it."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            parent = self._read(conn, parent_id)
            run = next(r for r in parent["runs"] if r["id"] == run_id)
            links = run.setdefault("followups", {})
            if str(index) in links:
                return self._read(conn, links[str(index)])
            links[str(index)] = child["id"]
            event(parent, "Researcher", "Opened follow-up study · " + child["title"])
            conn.execute("INSERT INTO studies VALUES (?, ?)", (child["id"], json.dumps(child)))
            conn.execute("UPDATE studies SET doc=? WHERE id=?", (json.dumps(parent), parent_id))
            return child

    def all(self):
        with self.connect() as conn:
            return [json.loads(row[0]) for row in conn.execute("SELECT doc FROM studies ORDER BY rowid")]

    def get(self, sid):
        with self.connect() as conn:
            return self._read(conn, sid)

    def _read(self, conn, sid):
        row = conn.execute("SELECT doc FROM studies WHERE id=?", (sid,)).fetchone()
        if not row:
            raise KeyError("Study not found.")
        return json.loads(row[0])

    @contextmanager
    def edit(self, sid):
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            doc = self._read(conn, sid)
            yield doc
            conn.execute("UPDATE studies SET doc=? WHERE id=?", (json.dumps(doc), sid))
