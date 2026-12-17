"""Bring! export ("In Bring!" in the recipe app).

Bring! imports a recipe from a URL: its server loads the page and reads the
schema.org Recipe (JSON-LD). The app is behind a login, so each recipe gets a
public page under an unguessable signed path, /bring/<hmac>/<year>/<slug>,
that shows only title, servings and ingredients.
"""
import hashlib
import hmac
import html
import json
import re
import secrets
from pathlib import Path

import yaml

PUBLIC = re.compile(r"/bring/([0-9a-f]{32})/(\d{4})/([a-z0-9-]+)")
INGREDIENT_HEADINGS = "Zutaten|Ingredients"
# A note in brackets with US units only, e.g. "(2 cups)", "(1/4 cup)": Bring!
# would read a second amount. Notes that also give a metric value stay.
US_UNIT = re.compile(r"\b(?:cups?|oz|ounces?|pounds?|lbs?|tbsp|tsp|tablespoons?|teaspoons?|quarts?|pints?|sticks?)\b|°F", re.I)
METRIC = re.compile(r"\d\s*(?:g|kg|ml|l|cl|dl)\b")
BRACKET = re.compile(r"\s*\(([^()]*)\)")


def load_secret(path: Path) -> bytes:
    """Signing key, created on first use; deleting the file invalidates all links."""
    if not path.is_file():
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip().encode()


def sign(secret: bytes, rel: str) -> str:
    return hmac.new(secret, rel.encode(), hashlib.sha256).hexdigest()[:32]


def public_path(secret: bytes, rel: str) -> str:
    """recipes/<year>/<slug>.md -> /bring/<sig>/<year>/<slug>"""
    year_slug = rel.removeprefix("recipes/").removesuffix(".md")
    return f"/bring/{sign(secret, rel)}/{year_slug}"


def resolve(secret: bytes, path: str) -> str | None:
    """Recipe path for a valid signed public path, else None."""
    m = PUBLIC.fullmatch(path)
    if not m:
        return None
    rel = f"recipes/{m[2]}/{m[3]}.md"
    return rel if hmac.compare_digest(m[1], sign(secret, rel)) else None


def _split(md: str) -> tuple[dict, str]:
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", md.replace("\r\n", "\n"), re.S)
    if not m:
        return {}, md
    meta = yaml.safe_load(m[1])
    return (meta if isinstance(meta, dict) else {}), m[2]


def _plain(text: str) -> str:
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # [label](url) -> label
    text = re.sub(r"[*_`]+", "", text)
    text = BRACKET.sub(lambda b: "" if US_UNIT.search(b[1]) and not METRIC.search(b[1]) else b[0], text)
    return re.sub(r"\s+", " ", text).strip(" ,")


def ingredients(md: str) -> list[str]:
    """List items of the ingredients section (group headings dropped), as plain text."""
    body = _split(md)[1]
    m = re.search(rf"^## (?:{INGREDIENT_HEADINGS})\s*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    if not m:
        return []
    items = [re.sub(r"^\s*[-*]\s+", "", line) for line in m[1].splitlines() if re.match(r"^\s*[-*]\s+", line)]
    return [t for t in (_plain(i) for i in items) if t]


def page(md: str) -> str:
    meta, body = _split(md)
    title = str(meta.get("title") or (re.search(r"^# (.+)$", body, re.M) or [None, "Rezept"])[1])
    items = ingredients(md)
    recipe = {"@context": "https://schema.org", "@type": "Recipe", "name": title, "recipeIngredient": items}
    if meta.get("servings"):
        recipe["recipeYield"] = str(meta["servings"])
    # "</" inside JSON would end the script element early
    ld = json.dumps(recipe, ensure_ascii=False).replace("</", "<\\/")
    esc = html.escape
    lis = "".join(f"<li>{esc(i)}</li>" for i in items)
    servings = f"<p>{esc(str(meta['servings']))} Portionen</p>" if meta.get("servings") else ""
    return f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{esc(title)}</title>
<script type="application/ld+json">{ld}</script>
</head><body>
<h1>{esc(title)}</h1>{servings}
<h2>Zutaten</h2><ul>{lis}</ul>
</body></html>
"""
