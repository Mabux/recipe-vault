"""MCP server (Streamable HTTP, JSON responses, no SSE) for the recipe vault.

Served by the importer's HTTP API at POST /mcp. Lets Claude (Claude Code, Claude
Desktop, an MCP gateway …) add recipes from a link, pasted text or a file and look up
existing recipes, without going through the web app.

Imports run through the same queue and pipeline as "+ Rezept" in the app; the
tools wait until the job is finished (MCP_WAIT_SECONDS, default 240) and fall
back to returning the job id for get_import_status.
"""
import base64
import binascii
import json
import os
import re
import time
import unicodedata
from pathlib import Path

import yaml

VERSION = "1.0.0"
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
WAIT = int(os.environ.get("MCP_WAIT_SECONDS", "240"))
APP_URL = os.environ.get("APP_URL", "").rstrip("/")  # optional: links to the recipe in the app

INSTRUCTIONS = """Recipe Vault: a private recipe collection (Markdown files in Git, shown by a web app).
Add recipes with add_recipe_from_url (recipe websites, YouTube/TikTok), add_recipe_from_text
(pasted recipe text) or add_recipe_from_file (PDF, photo, DOCX, XLSX, TXT, MD as base64).
The importer formats the recipe with Claude, translates non-German recipes into German with
metric units (original units in parentheses), finds a photo, and commits it. Duplicates are
skipped. Use search_recipes / get_recipe to look up what is already there."""

TOOLS = [
    {
        "name": "add_recipe_from_url",
        "title": "Rezept per Link hinzufügen",
        "description": "Import a recipe from a web page (recipe site, YouTube or TikTok video with the recipe in the "
                       "description). Waits until the import is finished and returns the new recipe(s).",
        "inputSchema": {"type": "object", "properties": {
            "url": {"type": "string", "description": "Full http(s) link to the recipe"}},
            "required": ["url"], "additionalProperties": False},
    },
    {
        "name": "add_recipe_from_text",
        "title": "Rezept aus Text hinzufügen",
        "description": "Import a recipe from plain text (title, ingredients, steps; any language). Pass the source text "
                       "as faithfully as possible; the importer does the formatting and translation. Waits until done.",
        "inputSchema": {"type": "object", "properties": {
            "text": {"type": "string", "description": "The recipe text"},
            "title": {"type": "string", "description": "Optional title, used for the file name in the commit"}},
            "required": ["text"], "additionalProperties": False},
    },
    {
        "name": "add_recipe_from_file",
        "title": "Rezept aus Datei hinzufügen",
        "description": "Import a recipe file: PDF, photo (jpg, png, webp, heic, gif), docx, xlsx, txt or md, "
                       "base64-encoded (max 30 MB). Collection PDFs are split into single recipes. Waits until done.",
        "inputSchema": {"type": "object", "properties": {
            "filename": {"type": "string", "description": "File name with extension, e.g. lasagne.pdf"},
            "content_base64": {"type": "string", "description": "File content, base64"}},
            "required": ["filename", "content_base64"], "additionalProperties": False},
    },
    {
        "name": "get_import_status",
        "title": "Import-Status",
        "description": "Status of an import job (queued, running, done, skipped, failed) and the recipes it created.",
        "inputSchema": {"type": "object", "properties": {
            "job_id": {"type": "string"},
            "wait": {"type": "boolean", "description": "Wait until the job is finished (default true)"}},
            "required": ["job_id"], "additionalProperties": False},
    },
    {
        "name": "search_recipes",
        "title": "Rezepte suchen",
        "description": "Search the existing recipes by text (title, keywords, ingredients) and/or category. "
                       "Without a query it lists the newest recipes.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string"},
            "category": {"type": "string", "enum": ["breakfast", "main", "side", "salad", "soup", "snack", "sauce",
                                                     "bread", "baking", "dessert", "ice-cream", "drink"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 20}},
            "additionalProperties": False},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "get_recipe",
        "title": "Rezept lesen",
        "description": "The full Markdown file of one recipe, by path (recipes/YYYY/…md) or slug.",
        "inputSchema": {"type": "object", "properties": {
            "recipe": {"type": "string", "description": "Path from search_recipes, or the slug"}},
            "required": ["recipe"], "additionalProperties": False},
        "annotations": {"readOnlyHint": True},
    },
]
for t in TOOLS[:3]:
    t["annotations"] = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True,
                        "openWorldHint": True}


class ToolError(Exception):
    pass


def handle(imp, state: dict, msg) -> dict | None:
    """One JSON-RPC message -> response dict (None for notifications)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "Invalid Request"}}
    if "id" not in msg:
        return None  # notification (initialized, cancelled …)
    mid, method, params = msg["id"], msg["method"], msg.get("params") or {}
    ok = lambda result: {"jsonrpc": "2.0", "id": mid, "result": result}
    if method == "initialize":
        asked = str(params.get("protocolVersion", ""))
        return ok({"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                   "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": "recipe-vault", "title": "Recipe Vault", "version": VERSION},
                   "instructions": INSTRUCTIONS})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        try:
            data = call(imp, state, name, args)
            text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1)
            res = {"content": [{"type": "text", "text": text}], "isError": False}
            if isinstance(data, dict):
                res["structuredContent"] = data
            return ok(res)
        except ToolError as e:
            return ok({"content": [{"type": "text", "text": str(e)}], "isError": True})
        except Exception as e:  # keep the server alive, report the problem to the model
            imp.log.exception("mcp tool %s failed", name)
            return ok({"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def call(imp, state: dict, name: str, args: dict):
    if name == "add_recipe_from_url":
        return submitted(imp, *imp.submit_url(state, str(args.get("url", "")), via="api"))
    if name == "add_recipe_from_text":
        return submitted(imp, *imp.submit_text(state, str(args.get("text", "")), str(args.get("title") or ""), via="api"))
    if name == "add_recipe_from_file":
        try:
            data = base64.b64decode(str(args.get("content_base64", "")), validate=False)
        except (binascii.Error, ValueError) as e:
            raise ToolError(f"content_base64 ist kein gültiges Base64: {e}")
        return submitted(imp, *imp.submit_file(state, str(args.get("filename", "")), data, via="api"))
    if name == "get_import_status":
        job = imp.JOBS.get(str(args.get("job_id", "")))
        if not job:
            raise ToolError("Unbekannter Auftrag (Aufträge gehen beim Neustart des Importers verloren)")
        return result(imp, wait(job) if args.get("wait", True) else job)
    if name == "search_recipes":
        return search(imp, str(args.get("query") or ""), args.get("category"), int(args.get("limit") or 20))
    if name == "get_recipe":
        return {"path": (p := find(imp, str(args.get("recipe", "")))).relative_to(imp.REPO).as_posix(),
                "markdown": p.read_text(encoding="utf-8")}
    raise ToolError(f"Unbekanntes Tool: {name}")


def submitted(imp, code: int, body: dict):
    if code >= 400:
        raise ToolError(body.get("message", f"Fehler {code}"))
    if not body.get("id"):  # answered right away, e.g. already imported
        return result(imp, body)
    return result(imp, wait(imp.JOBS[body["id"]]))


def wait(job: dict) -> dict:
    end = time.time() + WAIT
    while job["status"] in ("queued", "running") and time.time() < end:
        time.sleep(1)
    return job


def result(imp, job: dict) -> dict:
    out = imp.public(job) if "kind" in job else dict(job)
    if job.get("status") in ("queued", "running"):
        out["hint"] = "Läuft noch – später get_import_status mit dieser id aufrufen."
    if APP_URL:
        for r in out.get("recipes", []):
            r["url"] = f"{APP_URL}/#/r/{r['slug']}"
    return out


def norm(s: str) -> str:
    s = s.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode())


def recipes(imp):
    for f in sorted((imp.REPO / "recipes").rglob("*.md"), reverse=True):  # newest first (date prefix)
        text = f.read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
        try:
            meta = yaml.safe_load(m[1]) if m else {}
        except yaml.YAMLError:
            meta = {}
        yield f, (meta if isinstance(meta, dict) else {}), text


def search(imp, query: str, category, limit: int) -> dict:
    words = [w for w in norm(query).split() if w]
    hits = []
    for f, meta, text in recipes(imp):
        if category and meta.get("category") != category:
            continue
        hay = norm(text)
        if not all(w in hay for w in words):
            continue
        title_hay = norm(str(meta.get("title", "")) + " " + str(meta.get("original_title", "")))
        score = sum(w in title_hay for w in words)
        hits.append((score, {"title": meta.get("title"), "path": f.relative_to(imp.REPO).as_posix(),
                             "slug": meta.get("slug"), "category": meta.get("category"),
                             "language": meta.get("language"), "has_image": bool(meta.get("image")),
                             **({"url": f"{APP_URL}/#/r/{meta.get('slug')}"} if APP_URL else {})}))
    hits.sort(key=lambda h: -h[0])  # stable: title matches first, otherwise newest first
    return {"count": len(hits), "recipes": [h for _, h in hits[:max(1, min(limit, 200))]]}


def find(imp, ref: str) -> Path:
    ref = ref.strip()
    if imp.RECIPE_PATH.fullmatch(ref) and (imp.REPO / ref).is_file():
        return imp.REPO / ref
    for f, meta, _ in recipes(imp):
        if meta.get("slug") == ref or f.stem.split("-", 3)[-1] == ref:
            return f
    raise ToolError(f"Rezept nicht gefunden: {ref}")
