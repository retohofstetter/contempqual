"""Session-based workspace server. Run with python -m contempqual.server."""

import argparse
import os
import json
import mimetypes
from dataclasses import asdict
from http import HTTPStatus
from pathlib import Path
from wsgiref.simple_server import make_server

from .agents import BY_ID, FRAMEWORK, TEAM
from .engine import Conflict, Engine, run_by_id
from .provider import Model, ModelError
from .store import CORPUS_LIMIT, SOURCE_LIMIT, Sessions, add_source, event, new_study

STATIC = Path(__file__).parent / "static"
KINDS = [
    "Interview",
    "Diary",
    "Field note",
    "Review",
    "Interaction log",
    "Media transcript",
    "Document",
    "Other",
]
PROVENANCE = ["Empirical material", "Researcher memo", "Fictional example"]


def field(data, key, limit, required=True):
    value = data.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()) or len(value) > limit:
        raise ValueError(f"Enter a valid {key.replace('_', ' ')} (up to {limit:,} characters).")
    return value.strip()


def summary(s):
    return {k: s[k] for k in ("id", "title", "demo", "created")}


def public_study(s):
    for r in s["runs"]:
        r["attempt_count"] = len(r.pop("attempts"))
        r["source_ids"] = [src["id"] for src in r.pop("sources")]
    for m in s["messages"]:
        m.pop("trace", None)
    return s


def report(s):
    lines = ["# " + s["title"], "", s["question"], ""]
    if s["demo"]:
        lines += ["Demonstration study using fictional material.", ""]
    if s["parent"]:
        lines += [
            "Earlier study: " + s["parent"]["title"],
            "Interpretation (" + s["parent"].get("interpretation_author", "Researcher") + "): " + s["parent"]["interpretation"],
            "",
        ]
    lines += ["## Source register", ""]
    for src in s["sources"]:
        lines += [f"- {src['id']} · {src['title']} ({src['kind']}, {src['provenance']}). {src['context']}"]
        if src.get("url"):
            lines.append("  " + src["url"])
    for r in s["runs"]:
        lines += [
            "",
            f"## Run {r['id']}",
            "",
            f"{r['at']} · {r['status']}",
            "",
            "Research question: " + r["question"],
            "",
            ("Automatic topic focus: " if r.get("topic_start") else "Researcher focus: ") + r["focus"],
        ]
        for role in TEAM:
            out = r["outputs"].get(role.id)
            if not out:
                continue
            lines += ["", "### " + role.artifact, "", "Agent: " + role.name + " · " + out["model"]]
            for item in out["result"]["items"]:
                lines += ["", "**" + item[role.heading] + "**", "", item[role.body], ""]
                lines += [f"> {c['quote']} [{c['source_id']}]" for c in item["evidence"]]
        if r["review"]:
            lines += ["", "### Researcher interpretation", "", r["review"]["interpretation"]]
    return "\n".join(lines) + "\n"


def response(code, body, mime="application/json", filename=None):
    raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
    headers = [
        ("Content-Type", mime),
        ("Content-Length", str(len(raw))),
        ("X-Content-Type-Options", "nosniff"),
        ("Cache-Control", "no-store"),
    ]
    if filename:
        headers.append(("Content-Disposition", f'attachment; filename="{filename}"'))
    return code, headers, raw


class Workspace:
    def __init__(self, sessions, model):
        self.sessions = sessions
        self.model = model

    def __call__(self, environ, start_response):
        method = environ["REQUEST_METHOD"]
        path = environ.get("PATH_INFO", "/")
        try:
            if path == "/healthz" and method in ("GET", "HEAD"):
                result = response(200, {"status": "ok"})
            elif path == "/api/sessions" and method == "POST":
                name = field(read_json(environ), "name", 80, required=False)
                result = response(201, {"id": self.sessions.create(name).session_id})
            elif path == "/api/sessions" and method in ("GET", "HEAD"):
                result = response(200, self.sessions.directory())
            elif path == "/api/workspace" and method in ("GET", "HEAD") and not environ.get("HTTP_X_CQ_SESSION"):
                result = StudyAPI(None, self.model).get(path)
            elif path.startswith("/api/"):
                store = self.sessions.open(environ.get("HTTP_X_CQ_SESSION", ""))
                api = StudyAPI(store, self.model)
                if method in ("GET", "HEAD"):
                    result = api.get(path)
                elif method == "POST":
                    data = api.action(path.strip("/").split("/"), read_json(environ))
                    result = response(200, data or {"ok": True})
                else:
                    result = response(405, {"error": "Method not allowed."})
            elif method in ("GET", "HEAD"):
                result = static_asset(path)
            else:
                result = response(405, {"error": "Method not allowed."})
        except PermissionError as exc:
            result = response(403, {"error": str(exc)})
        except KeyError as exc:
            result = response(404, {"error": exc.args[0]})
        except Conflict as exc:
            result = response(409, {"error": str(exc)})
        except ValueError as exc:
            result = response(400, {"error": str(exc)})
        except ModelError as exc:
            result = response(503, {"error": str(exc)})
        code, headers, body = result
        start_response(f"{code} {HTTPStatus(code).phrase}", headers)
        return [b"" if method == "HEAD" else body]


def static_asset(path):
    asset = (STATIC / (path.strip("/") or "index.html")).resolve()
    if not asset.is_relative_to(STATIC.resolve()) or not asset.is_file():
        raise KeyError("Page not found.")
    mime = mimetypes.guess_type(str(asset))[0] or "application/octet-stream"
    return response(200, asset.read_bytes(), mime)


def read_json(environ):
    content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0]
    if environ.get("HTTP_SEC_FETCH_SITE") == "cross-site" or content_type != "application/json":
        raise PermissionError("Use this workspace to submit changes.")
    length = int(environ.get("CONTENT_LENGTH") or "0")
    if not 0 < length <= 200000:
        raise ValueError("Request exceeds the supported size.")
    data = json.loads(environ["wsgi.input"].read(length))
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object.")
    return data


class StudyAPI:
    def __init__(self, store, model):
        self.store = store
        self.model = model
        self.engine = Engine(store, model)

    def get(self, path):
        if path == "/api/workspace":
            return response(
                200,
                {
                    "studies": [summary(s) for s in self.store.all()] if self.store else [],
                    "session_name": self.store.name if self.store else None,
                    "agents": [asdict(a) for a in TEAM],
                    "framework": FRAMEWORK,
                    "model": self.model.name,
                    "ready": self.model.ready,
                    "kinds": KINDS,
                    "provenance": PROVENANCE,
                    "provider": "OpenAI"
                    if self.model.base.startswith("https://api.openai.com/")
                    else "Configured model server",
                },
            )
        parts = path.strip("/").split("/")
        if parts[:2] == ["api", "studies"] and len(parts) >= 3:
            s = self.store.get(parts[2])
            if len(parts) == 3:
                return response(200, public_study(s))
            if parts[3:] == ["audit"]:
                return response(200, s, filename="contempqual-audit.json")
            if parts[3:] == ["report"]:
                return response(
                    200, report(s).encode(), "text/markdown; charset=utf-8", "contempqual-study.md"
                )
        raise KeyError("Unknown endpoint.")

    def action(self, path, data):
        store, engine = self.store, self.engine
        if path == ["api", "sessions", "publish"]:
            store.publish(field(data, "name", 80))
            return
        if path[:2] != ["api", "studies"]:
            raise KeyError("Unknown endpoint.")
        if len(path) == 2:
            doc = new_study(field(data, "title", 140), field(data, "question", 2000))
            material = field(data, "material", CORPUS_LIMIT, False)
            if material:
                add_source(doc, "Initial study material", "Document", "Supplied at study creation", material, "Empirical material")
            store.create(doc)
            engine.begin_topic(doc["id"])
            return summary(doc)
        if len(path) < 4:
            raise KeyError("Unknown endpoint.")
        sid, operation = path[2], path[3:]
        if operation == ["open"]:
            engine.begin_topic(sid)
            return public_study(store.get(sid))
        if operation == ["question"]:
            question = field(data, "question", 2000)
            reason = field(data, "reason", 1500)
            with store.edit(sid) as study:
                previous = study["question"]
                study["question"] = question
                event(
                    study,
                    "Researcher",
                    f"Revised the question from “{previous}” to “{question}”. Rationale: {reason}",
                )
            return
        if operation == ["sources"]:
            title = field(data, "title", 140)
            body = field(data, "text", CORPUS_LIMIT)
            kind, provenance = field(data, "kind", 60), field(data, "provenance", 60)
            if kind not in KINDS or provenance not in PROVENANCE:
                raise ValueError("Select a source type and provenance.")
            with store.edit(sid) as s:
                if (
                    sum(len(x["text"]) for x in s["sources"]) + len(body) > CORPUS_LIMIT
                    or len(s["sources"]) >= SOURCE_LIMIT
                ):
                    raise ValueError(
                        "A study supports up to 24 sources and 18,000 characters of source text."
                    )
                return add_source(s, title, kind, field(data, "context", 600, False), body, provenance)
        if operation == ["chat"]:
            return engine.chat(sid, field(data, "message", 2000))
        if operation == ["runs"]:
            rid = engine.start(sid, field(data, "target", 24), field(data, "focus", 2000, False))
            return {"id": rid}
        if len(operation) == 3 and operation[0] == "runs":
            rid, verb = operation[1:]
            if verb == "review":
                return engine.review(sid, rid, field(data, "interpretation", 3000))
            if verb == "retry":
                return engine.retry(sid, rid)
            if verb == "follow-up":
                s = store.get(sid)
                r = run_by_id(s, rid)
                if r["status"] != "complete" or "designer" not in r["outputs"]:
                    raise Conflict("Finish the study design first.")
                index = data.get("index", 0)
                items = r["outputs"]["designer"]["result"]["items"]
                if type(index) is not int or not 0 <= index < len(items):
                    raise ValueError("Select a follow-up design.")
                plan = items[index]
                review = r["review"]
                if review:
                    interpretation = review["interpretation"]
                else:
                    theory = r["outputs"]["theorist"]["result"]["items"]
                    interpretation = "\n\n".join(item["explanation"] + "\n" + item["mechanism"] for item in theory)
                parent = {
                    "id": sid,
                    "title": s["title"],
                    "run": rid,
                    "interpretation": interpretation,
                    "interpretation_author": review["author"] if review else BY_ID["theorist"].name,
                    "plan": plan,
                }
                start_analysis = data.get("start_analysis") is True
                if start_analysis:
                    engine.require_model()
                title = plan["question"][:140] if start_analysis else field(data, "title", 140)
                child = store.create_followup(sid, rid, index, new_study(title, plan["question"], parent))
                if start_analysis:
                    engine.begin_topic(child["id"], start_followup=True)
                return summary(child)
        raise KeyError("Unknown endpoint.")


def create_app(db=None):
    path = db or os.getenv("CQ_DB", ".data/workspace.sqlite3")
    return Workspace(Sessions(path), Model())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", default=8080, type=int)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--db")
    args = parser.parse_args()
    app = create_app(args.db)
    with make_server(args.host, args.port, app) as server:
        print(f"ContempQual listening on {args.host}:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
