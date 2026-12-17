"""MCP server on /mcp and POST /api/import/text: requests go through the same queue as the app;
Claude, photo lookup and push are stubbed, commits land in a throwaway git repo."""
import base64
import importlib
import json
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

MD = """---
title: "Buttermilch-Pancakes"
slug: buttermilch-pancakes
captured_at: "2026-11-29T10:00:00+01:00"
language: de
original_language: en
original_title: "Buttermilk Pancakes"
extraction_method: ai-fallback
category: breakfast
keywords: [pancakes]
---

# Buttermilch-Pancakes

Fluffige Pancakes.

## Zutaten

- 250 g Weizenmehl (2 cups)

## Zubereitung

1. Pfanne auf 190 °C (375 °F) erhitzen.

## Quelle

importiert am 2026-11-29 per API (TXT)
"""

TEXT = "Buttermilk Pancakes\n2 cups flour\n2 cups buttermilk\nCook on a 375F griddle for 2 minutes per side."


@pytest.fixture
def api(tmp_path, monkeypatch):
    inbox, data = tmp_path / "inbox", tmp_path / "data"
    inbox.mkdir(), data.mkdir()
    repo = data / "repo"
    (repo / "recipes" / "2026").mkdir(parents=True)
    (repo / "recipes" / "2026" / "2026-10-04-bbq-chicken-wrap.md").write_text(
        '---\ntitle: "BBQ Chicken Wrap"\nslug: bbq-chicken-wrap\ncategory: main\nlanguage: en\n---\n\n'
        "# BBQ Chicken Wrap\n\n## Ingredients\n\n- 4 oz chicken breast\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
                   check=True)
    monkeypatch.setenv("INBOX", str(inbox))
    monkeypatch.setenv("DATA", str(data))
    monkeypatch.setenv("APP_URL", "http://app.test")
    monkeypatch.setenv("MCP_WAIT_SECONDS", "20")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    for name in ("importer", "mcp_server"):
        sys.modules.pop(name, None)
    mod = importlib.import_module("importer")
    mod.RECENT.clear()
    calls = []
    monkeypatch.setattr(mod, "sync_repo", lambda: None)
    monkeypatch.setattr(mod, "push", lambda: None)
    monkeypatch.setattr(mod, "find_image", lambda *a: None)
    monkeypatch.setattr(mod, "save_state", lambda s: None)
    monkeypatch.setattr(mod, "git", lambda *a, check=True: subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
        capture_output=True, text=True, check=check).stdout)

    def convert(client, blocks, info):
        calls.append(info)
        return {"decision": "import", "reason": "", "recipes": [{"slug": "buttermilch-pancakes", "markdown": MD}]}

    monkeypatch.setattr(mod, "convert", convert)
    state = {"files": {}}
    mod.Api.state = state
    server = ThreadingHTTPServer(("127.0.0.1", 0), mod.Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=mod.worker, args=(None, state), daemon=True).start()
    yield mod, f"http://127.0.0.1:{server.server_port}", calls, repo
    server.shutdown()


def post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        data = r.read()
        return r.status, json.loads(data) if data else None


def rpc(base, method, params=None, id=1):
    msg = {"jsonrpc": "2.0", "method": method}
    if id is not None:
        msg["id"] = id
    if params is not None:
        msg["params"] = params
    return post(base + "/mcp", msg)


def tool(base, name, args):
    return rpc(base, "tools/call", {"name": name, "arguments": args})[1]["result"]


def test_handshake_and_tools(api):
    _, base, _, _ = api
    code, init = rpc(base, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                          "clientInfo": {"name": "t", "version": "0"}})
    assert code == 200 and init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert rpc(base, "notifications/initialized", id=None) == (202, None)
    names = {t["name"] for t in rpc(base, "tools/list")[1]["result"]["tools"]}
    assert {"add_recipe_from_url", "add_recipe_from_text", "add_recipe_from_file", "get_import_status",
            "search_recipes", "get_recipe"} == names
    assert rpc(base, "nope")[1]["error"]["code"] == -32601


def test_add_text_waits_and_commits(api):
    mod, base, calls, repo = api
    res = tool(base, "add_recipe_from_text", {"text": TEXT, "title": "Buttermilk Pancakes"})
    assert not res["isError"]
    job = res["structuredContent"]
    assert job["status"] == "done"
    assert job["recipes"][0]["url"] == "http://app.test/#/r/buttermilch-pancakes"
    assert (repo / job["recipes"][0]["path"]).is_file()
    assert 'source_file: "API/Buttermilk Pancakes.txt"' in calls[0]
    assert 'Herkunft für die Quelle-Zeile: "per API (TXT)"' in calls[0]
    again = tool(base, "add_recipe_from_text", {"text": TEXT, "title": "Buttermilk Pancakes"})
    assert again["structuredContent"]["message"] == "Wurde bereits importiert."
    assert len(calls) == 1


def test_errors_are_tool_errors(api):
    _, base, calls, _ = api
    assert tool(base, "add_recipe_from_text", {"text": "zu kurz"})["isError"]
    bad = tool(base, "add_recipe_from_file", {"filename": "x.exe", "content_base64": base64.b64encode(b"x").decode()})
    assert bad["isError"] and "nicht unterstützt" in bad["content"][0]["text"]
    assert tool(base, "add_recipe_from_url", {"url": "kein-link"})["isError"]
    assert tool(base, "get_recipe", {"recipe": "gibt-es-nicht"})["isError"]
    assert calls == []


def test_search_and_get(api):
    _, base, _, _ = api
    found = tool(base, "search_recipes", {"query": "chicken"})["structuredContent"]
    assert found["count"] == 1 and found["recipes"][0]["slug"] == "bbq-chicken-wrap"
    assert tool(base, "search_recipes", {"query": "chicken", "category": "dessert"})["structuredContent"]["count"] == 0
    md = tool(base, "get_recipe", {"recipe": "bbq-chicken-wrap"})["structuredContent"]["markdown"]
    assert "4 oz chicken breast" in md


def test_rest_text_endpoint(api):
    _, base, calls, _ = api
    code, job = post(base + "/api/import/text", {"text": TEXT})
    assert code == 202 and job["kind"] == "file"
    for _ in range(50):
        if calls:
            break
        time.sleep(0.1)
    assert 'source_file: "App-Upload/Buttermilk Pancakes.txt"' in calls[0]


def test_token(api, monkeypatch):
    mod, base, _, _ = api
    monkeypatch.setattr(mod, "MCP_TOKEN", "s3cret")
    with pytest.raises(urllib.error.HTTPError) as e:
        rpc(base, "tools/list")
    assert e.value.code == 401
    req = urllib.request.Request(base + "/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer s3cret"})
    assert json.loads(urllib.request.urlopen(req).read())["result"] == {}


def get(url):
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, r.headers, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read().decode()


def test_bring_link_and_public_page(api):
    mod, base, calls, repo = api
    status, _, body = get(base + "/api/import/bring-link?path=recipes/2026/2026-10-04-bbq-chicken-wrap.md")
    assert status == 200
    path = json.loads(body)["path"]
    assert path.startswith("/bring/") and path.endswith("/2026/2026-10-04-bbq-chicken-wrap")
    status, headers, page = get(base + path)
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert '"recipeIngredient": ["4 oz chicken breast"]' in page
    assert get(base + path.replace(path.split("/")[2], "0" * 32))[0] == 404
    assert get(base + "/api/import/bring-link?path=recipes/2026/nope.md")[0] == 404
    assert get(base + "/api/import/bring-link?path=../state.json")[0] == 404
