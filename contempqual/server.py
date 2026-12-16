"""Session-based workspace server. Run with python -m contempqual.server."""

import argparse
import hashlib
import io
import os
import json
import mimetypes
import re
import secrets
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import asdict
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from wsgiref.simple_server import make_server

from .agents import APPROACHES, BY_ID, FRAMEWORK, METHODS, PROGRESSIONS, ROLES, SECTIONS, STEPS, TEAM, TOOLS
from .engine import Conflict, Engine, run_by_id
from .provider import Model, ModelError
from .store import CORPUS_LIMIT, SOURCE_LIMIT, SYNTHETIC, Sessions, add_source, event, new_study, source_provenance

STATIC = Path(__file__).parent / "static"
KINDS = [
    "Interview",
    "Diary",
    "Field note",
    "Observation",
    "Memo",
    "Review",
    "Interaction log",
    "Media transcript",
    "Document",
    "Other",
]
PROVENANCE = ["Empirical material", "Researcher memo", SYNTHETIC]


def field(data, key, limit, required=True):
    value = data.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()) or len(value) > limit:
        raise ValueError(f"Enter a valid {key.replace('_', ' ')} (up to {limit:,} characters).")
    return value.strip()


def source_metadata(data):
    kind = field(data, "kind", 60)
    provenance = source_provenance(field(data, "provenance", 60))
    if kind not in KINDS or provenance not in PROVENANCE:
        raise ValueError("Select a source type and provenance.")
    if kind == "Memo" and provenance == "Empirical material":
        provenance = "Researcher memo"
    return kind, provenance


def summary(s):
    return {k: s[k] for k in ("id", "title", "demo", "created")}


def public_study(s):
    s.pop("source_requests", None)
    for r in s["runs"]:
        r.pop("handoffs", None)
        r.pop("guidance_pending", None)
        r["attempt_count"] = len(r.pop("attempts"))
        r["source_ids"] = [src["id"] for src in r.pop("sources")]
    s.pop("messages", None)
    s.pop("chat_busy", None)
    return s


def report(s):
    lines = ["# " + s["title"], "", s["question"], ""]
    if s.get("phenomenon"):
        lines += ["Phenomenon: " + s["phenomenon"], ""]
    if s.get("method"):
        lines += [s["method"]["name"], s["method"]["lens"], s["researcher_role"], ""]
    if s["demo"]:
        lines += ["Demonstration study using synthetic material.", ""]
    if s["parent"]:
        lines += [
            "Earlier study: " + s["parent"]["title"],
            "Interpretation (" + s["parent"].get("interpretation_author", "Researcher") + "): " + s["parent"]["interpretation"],
            "",
        ]
    lines += ["## Source register", ""]
    for src in s["sources"]:
        lines += [f"- {src['id']} {src['title']} ({src['kind']}, {src['provenance']}). {src['context']}"]
        if src.get("url"):
            lines.append("  " + src["url"])
    for r in s["runs"]:
        lines += [
            "",
            f"## Run {r['id']}",
            "",
            f"{r['at']} ({r['status']})",
            "",
            "Research question: " + r["question"],
            "",
            ("Automatic topic focus: " if r.get("topic_start") else "Researcher focus: ") + r["focus"],
        ]
        if r.get("method"):
            lines += [r["method"]["name"], r["method"]["lens"], r["researcher_role"]]
        if r.get("session"):
            label = "Draft based on analysis session " if r["target"] == "writer" else "Input analysis "
            lines += ["", label + r["session"]]
        if r.get("direction"):
            lines.append(r["direction"])
        if r.get("approach"):
            lines.append("Analytical approach: " + r["approach"])
        if r.get("progression"):
            lines.append("Progression: " + ", ".join(r["progression"]))
        if r.get("context"):
            lines.append("Researcher context: " + r["context"])
        if r.get("explore"):
            lines.append("Source planning only")
        for cycle in r.get("rounds", []):
            lines += ["", f"### Agent self-check {cycle['number']}"]
            for skill, check in cycle["checks"].items():
                lines.append(f"- {skill} ({check['decision']}) — {check['reason']}")
        if r["target"] == "twin":
            lines += ["", "Simulated pilot only. Verify against real interviews."]
        for role in TEAM:
            out = r["outputs"].get(role.id)
            if not out:
                continue
            lines += ["", "### " + role.artifact, "", f"Agent: {role.name} ({out['model']})"]
            for item in out["result"]["items"]:
                lines += ["", "**" + item[role.heading] + "**", ""]
                if item.get("perspective"):
                    lines.append("Suggested theoretical perspective: " + item["perspective"])
                lines += [item[role.body], ""]
                if item.get("open_question"):
                    lines.append("Open question: " + item["open_question"])
                lines += [f"> {c['quote']} [{c['source_id']}]" for c in item["evidence"]]
        if r.get("guidance"):
            lines += ["", "### What should I do next?", ""]
            for key, value in r["guidance"].items():
                if key != "destination":
                    lines.append(f"- {key.replace('_', ' ').capitalize()}: {value}")
        if r["review"]:
            lines += ["", "### Researcher interpretation", "", r["review"]["interpretation"]]
    return "\n".join(lines) + "\n"


def manuscript(study, run):
    if run["status"] != "complete" or "writer" not in run["outputs"]:
        raise KeyError("Draft not available.")
    lines = ["# " + study["title"] + " [^1]", "", run["question"]]
    if study["demo"] or any(source_provenance(src["provenance"]) == SYNTHETIC for src in run["sources"]):
        lines += ["", "This draft draws on synthetic material."]
    for item in run["outputs"]["writer"]["result"]["items"]:
        lines += ["", "## " + item["section"], "", item["draft"], ""]
        lines += [f"> {c['quote']} [{c['source_id']}]" for c in item["evidence"]]
    lines += [
        "",
        f"[^1]: The researcher selected analysis session {run['session']} and these sections for the Writing Agent to draft. Check the interpretation and citations against the source material.",
    ]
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


def browser_owner(environ):
    cookies = SimpleCookie()
    try:
        cookies.load(environ.get("HTTP_COOKIE", ""))
    except CookieError:
        cookies.clear()
    token = cookies["cq_browser"].value if "cq_browser" in cookies else ""
    new_cookie = None
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        token = secrets.token_hex(32)
        new_cookie = f"cq_browser={token}; Path=/; HttpOnly; SameSite=Strict"
        if os.getenv("RENDER") or environ.get("wsgi.url_scheme") == "https":
            new_cookie += "; Secure"
    return hashlib.sha256(token.encode()).hexdigest(), new_cookie


def save_source(s, data):
    if not isinstance(data, dict):
        raise ValueError("Provide valid source material.")
    title = field(data, "title", 140, False)
    body = field(data, "text", CORPUS_LIMIT)
    kind, provenance = source_metadata(data)
    context = field(data, "context", 600, False)
    request_id = field(data, "request_id", 64, required=False)
    if request_id and request_id in s.get("source_requests", {}):
        saved = s["sources"][s["source_requests"][request_id]]
        values = (title or saved["title"], body, kind, provenance, context)
        if values != (saved["title"], saved["text"], saved["kind"], saved["provenance"], saved["context"]):
            raise Conflict("This submission already saved a different source.")
        return saved
    if (
        sum(len(x["text"]) for x in s["sources"]) + len(body) > CORPUS_LIMIT
        or len(s["sources"]) >= SOURCE_LIMIT
    ):
        raise ValueError(
            "A study supports up to 24 sources and 18,000 characters of source text."
        )
    if request_id:
        s.setdefault("source_requests", {})[request_id] = len(s["sources"])
    title = title or f"{kind} {len(s['sources']) + 1}"
    return add_source(s, title, kind, context, body, provenance)


def save_material(study, data):
    if "sources" not in data:
        return save_source(study, data)
    sources = data["sources"]
    if not isinstance(sources, list) or not 1 <= len(sources) <= SOURCE_LIMIT:
        raise ValueError("Select between 1 and 24 sources.")
    return [save_source(study, source) for source in sources]


def evidence_study(data, owner, session_id):
    target = field(data, "agent", 24)
    if target not in {agent.id for agent in STEPS} and target != "induction":
        raise ValueError("Choose a research agent.")
    request_id = field(data, "request_id", 64)
    phenomenon = field(data, "phenomenon", 2000, required=target == "evidence")
    title = field(data, "study_title", 140, False) or phenomenon[:140]
    question = field(data, "question", 2000, False)
    role = data.get("researcher_role", ROLES[0])
    if role not in ROLES:
        raise ValueError("Choose a researcher role.")
    key = json.dumps([owner, session_id, request_id]).encode()
    study_id = hashlib.sha256(key).hexdigest()[:32]
    doc = new_study(title, question)
    if phenomenon:
        doc["phenomenon"] = phenomenon
    if data.get("planning") is True:
        if target not in ("designer", "theorist", "evidence") or not (question or phenomenon):
            raise ValueError("Enter a research question, phenomenon or finding.")
        title = title or question[:140]
    else:
        save_material(doc, data)
        title = title or field(data, "title", 140, False)
    doc["title"] = title
    if not title:
        doc["title"] = f"{BY_ID[target].name} ({doc['created'][:16].replace('T', ' ')} UTC)"
    doc.update(id="study-" + study_id, entry_agent=target, researcher_role=role)
    return doc


def word_text(environ):
    """Read paragraphs from a Word document without storing the uploaded file."""
    raw = read_body(environ, "application/vnd.openxmlformats-officedocument.wordprocessingml.document", 5_000_000)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entry = archive.getinfo("word/document.xml")
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError("Save the file as a standard Word document or paste the text.")
            if entry.file_size > 4_000_000:
                raise ValueError("This document is too large. Paste a shorter excerpt.")
            root = ET.fromstring(archive.read(entry))
    except (zipfile.BadZipFile, ET.ParseError, RuntimeError, zlib.error, LookupError, EOFError):
        raise ValueError("Cannot read this Word document. Paste the text instead.") from None
    parts = []
    for node in root.iter():
        tag = node.tag.split("}")[-1]
        if tag == "t":
            parts.append(node.text or "")
        elif tag in ("p", "br", "cr", "tab"):
            parts.append("\t" if tag == "tab" else "\n")
    return "".join(parts).strip()


class Workspace:
    def __init__(self, sessions, model):
        self.sessions = sessions
        self.model = model

    def __call__(self, environ, start_response):
        method = environ["REQUEST_METHOD"]
        path = environ.get("PATH_INFO", "/")
        cookie = None
        if path.startswith("/api/"):
            owner, cookie = browser_owner(environ)
        try:
            if path == "/healthz" and method in ("GET", "HEAD"):
                result = response(200, {"status": "ok"})
            elif path == "/api/word-text" and method == "POST":
                result = response(200, {"text": word_text(environ)})
            elif path == "/api/evidence" and method == "POST":
                session_id = environ.get("HTTP_X_CQ_SESSION", "")
                store = self.sessions.open(session_id, owner=owner) if session_id else None
                doc = evidence_study(read_json(environ), owner, session_id)
                store, doc = self.sessions.start_with_evidence(owner, store, doc)
                result = response(200, {
                    "session_id": store.session_id, "session_name": store.name, "study": public_study(doc)
                })
            elif path == "/api/sessions" and method == "POST":
                name = field(read_json(environ), "name", 80, required=False)
                result = response(201, {"id": self.sessions.create(name, owner=owner).session_id})
            elif path == "/api/sessions" and method in ("GET", "HEAD"):
                result = response(200, self.sessions.directory(owner))
            elif path == "/api/workspace" and method in ("GET", "HEAD") and not environ.get("HTTP_X_CQ_SESSION"):
                result = StudyAPI(None, self.model).get(path)
            elif path.startswith("/api/"):
                store = self.sessions.open(environ.get("HTTP_X_CQ_SESSION", ""), owner=owner)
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
        if cookie:
            headers.append(("Set-Cookie", cookie))
        start_response(f"{code} {HTTPStatus(code).phrase}", headers)
        return [b"" if method == "HEAD" else body]


def static_asset(path):
    asset = (STATIC / (path.strip("/") or "index.html")).resolve()
    if not asset.is_relative_to(STATIC.resolve()) or not asset.is_file():
        raise KeyError("Page not found.")
    mime = mimetypes.guess_type(str(asset))[0] or "application/octet-stream"
    return response(200, asset.read_bytes(), mime)


def read_body(environ, expected_type, max_size):
    content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0]
    if environ.get("HTTP_SEC_FETCH_SITE") == "cross-site" or content_type != expected_type:
        raise PermissionError("Use this workspace to submit changes.")
    length = int(environ.get("CONTENT_LENGTH") or "0")
    if not 0 < length <= max_size:
        raise ValueError("Request exceeds the supported size.")
    return environ["wsgi.input"].read(length)


def read_json(environ):
    data = json.loads(read_body(environ, "application/json", 200000))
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
                    "studies": [
                        {**summary(s), "question": s["question"]} for s in self.store.all()
                    ] if self.store else [],
                    "session_name": self.store.name if self.store else None,
                    "agents": [asdict(a) for a in STEPS],
                    "tools": [asdict(BY_ID[key]) for key in TOOLS],
                    "historical_agents": [
                        {key: getattr(a, key) for key in ("id", "name", "artifact", "heading", "body")}
                        for a in TEAM if a not in STEPS and a.id not in TOOLS
                    ],
                    "framework": FRAMEWORK,
                    "approaches": list(APPROACHES),
                    "progressions": PROGRESSIONS,
                    "methods": METHODS,
                    "roles": ROLES,
                    "sections": SECTIONS,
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
            if len(parts) == 6 and parts[3] == "runs" and parts[5] == "draft":
                run = run_by_id(s, parts[4])
                return response(
                    200, manuscript(s, run).encode(), "text/markdown; charset=utf-8", "contempqual-draft.md"
                )
            if parts[3:] == ["audit"]:
                return response(200, s, filename="contempqual-audit.json")
            if parts[3:] == ["report"]:
                return response(
                    200, report(s).encode(), "text/markdown; charset=utf-8", "contempqual-study.md"
                )
        raise KeyError("Unknown endpoint.")

    def action(self, path, data):
        store, engine = self.store, self.engine
        if path[:2] != ["api", "studies"]:
            raise KeyError("Unknown endpoint.")
        if len(path) == 2:
            doc = new_study(field(data, "title", 140), field(data, "question", 2000))
            role = data.get("researcher_role", ROLES[0])
            if role not in ROLES:
                raise ValueError("Choose a researcher role.")
            doc["researcher_role"] = role
            material = field(data, "material", CORPUS_LIMIT, False)
            if material:
                kind, provenance = source_metadata({"kind": "Document", "provenance": PROVENANCE[0], **data})
                add_source(doc, "Initial study material", kind, "Supplied at study creation", material, provenance)
            store.create(doc)
            return summary(doc)
        if len(path) < 4:
            raise KeyError("Unknown endpoint.")
        sid, operation = path[2], path[3:]
        if operation == ["open"]:
            return public_study(store.get(sid))
        if operation == ["role"]:
            role = field(data, "researcher_role", 60)
            if role not in ROLES:
                raise ValueError("Choose a researcher role.")
            with store.edit(sid) as study:
                study["researcher_role"] = role
                event(study, "Researcher", "Selected role " + role)
            return
        if operation == ["method"]:
            name = field(data, "name", 60)
            if name not in METHODS:
                raise ValueError("Select an abductive method.")
            lens = field(data, "lens", 1000) if name == METHODS[1] else ""
            with store.edit(sid) as study:
                study["method"] = {"name": name, "lens": lens}
                event(study, "Researcher", "Selected " + name + (f" ({lens})" if lens else ""))
            return
        if operation == ["question"]:
            question = field(data, "question", 2000)
            with store.edit(sid) as study:
                previous = study["question"]
                reason = field(data, "reason", 1500, required=bool(previous))
                study["question"] = question
                if not previous:
                    event(study, "Researcher", f"Set the question to “{question}”.")
                    return
                event(
                    study,
                    "Researcher",
                    f"Revised the question from “{previous}” to “{question}”. Rationale: {reason}",
                )
            return
        if operation == ["title"]:
            title = field(data, "title", 140)
            with store.edit(sid) as study:
                study["title"] = title
                event(study, "Researcher", f"Renamed the study to “{title}”.")
            return
        if operation == ["sources"]:
            with store.edit(sid) as study:
                if "phenomenon" in data:
                    study["phenomenon"] = field(data, "phenomenon", 2000)
                question = field(data, "question", 2000, False)
                if question and not study["question"]:
                    study["question"] = question
                    event(study, "Researcher", f"Set the question to “{question}”.")
                return save_material(study, data)
        if operation == ["runs"]:
            rid = engine.start(
                sid,
                field(data, "target", 24),
                field(data, "focus", 2000, False),
                session=data.get("session"),
                sections=data.get("sections"),
                source_id=data.get("source_id"),
                consent=data.get("consent"),
                direction=field(data, "direction", 20, False),
                lens=field(data, "lens", 1000, False) if "lens" in data else None,
                theory_mode=field(data, "theory_mode", 20, False),
                phenomenon=field(data, "phenomenon", 2000, False),
                question=field(data, "question", 2000, False),
                interpretation=field(data, "interpretation", 3000, False),
                search=data.get("search"),
                approach=field(data, "approach", 60, False) or "Exploratory analysis",
                progression=data.get("progression", []),
                previous_studies=data.get("previous_studies", []),
                source_ids=data.get("source_ids"),
                finding=data.get("finding"),
                explore=data.get("explore") is True,
                context=field(data, "context", 3000, False),
                request_id=field(data, "request_id", 64, False),
            )
            return {"id": rid}
        if len(operation) == 3 and operation[0] == "runs":
            rid, verb = operation[1:]
            if verb == "guidance":
                return engine.guidance(sid, rid)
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
                title = field(data, "title", 140, False) or plan["question"][:140]
                child = store.create_followup(sid, rid, index, new_study(title, plan["question"], parent))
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
