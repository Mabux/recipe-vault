"""Bring! export: signed public recipe links and the schema.org page Bring! reads."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bring  # noqa: E402

SECRET = b"k" * 32
REL = "recipes/2026/2026-11-29-buttermilch-pancakes.md"

MD = """---
title: "Buttermilch-Pancakes"
slug: buttermilch-pancakes
servings: 4
image: images/buttermilch-pancakes-1a2b3c4d.webp
---

# Buttermilch-Pancakes

Fluffige Pancakes.

## Zutaten

- 250 g Weizenmehl (2 cups)
- 2 EL **Zucker**
- 0,5 Dose Kichererbsen (425 g; 15-ounce), abgetropft
- 1 Prise Salz (optional)
- 1 TL [Backpulver](https://example.com/backpulver)

### Topping

- 100 g Heidelbeeren (½ cup)

## Zubereitung

1. Alles verrühren.
"""


def test_signed_path_round_trip():
    path = bring.public_path(SECRET, REL)
    assert re.fullmatch(r"/bring/[0-9a-f]{32}/2026/2026-11-29-buttermilch-pancakes", path)
    assert bring.resolve(SECRET, path) == REL


def test_wrong_signature_or_secret_is_rejected():
    path = bring.public_path(SECRET, REL)
    sig = path.split("/")[2]
    assert bring.resolve(SECRET, path.replace(sig, "0" * 32)) is None
    assert bring.resolve(b"x" * 32, path) is None
    # the signature belongs to one recipe only
    assert bring.resolve(SECRET, path.replace("pancakes", "waffeln")) is None


def test_malformed_paths_are_rejected():
    for bad in ["/bring/", "/bring/abc/2026/x", "/bring/" + "0" * 32 + "/2026/../../etc", "/api/import/health",
                "/bring/" + "0" * 32 + "/2026/x?y=1"]:
        assert bring.resolve(SECRET, bad) is None


def test_ingredients_plain_text_without_us_units_and_markdown():
    assert bring.ingredients(MD) == [
        "250 g Weizenmehl",
        "2 EL Zucker",
        "0,5 Dose Kichererbsen (425 g; 15-ounce), abgetropft",
        "1 Prise Salz (optional)",
        "1 TL Backpulver",
        "100 g Heidelbeeren",
    ]


def test_us_unit_note_without_metric_value_is_removed_but_metric_kept():
    md = MD.replace("- 0,5 Dose Kichererbsen (425 g; 15-ounce), abgetropft", "- 30 g Sellerie (1/4 cup), gewürfelt")
    assert "30 g Sellerie, gewürfelt" in bring.ingredients(md)


def test_english_heading():
    md = MD.replace("## Zutaten", "## Ingredients")
    assert bring.ingredients(md)[0] == "250 g Weizenmehl"


def test_page_has_schema_org_recipe():
    html = bring.page(MD)
    data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)[1])
    assert data["@type"] == "Recipe"
    assert data["name"] == "Buttermilch-Pancakes"
    assert data["recipeYield"] == "4"
    assert data["recipeIngredient"][0] == "250 g Weizenmehl"
    assert "noindex" in html
    assert "<li>250 g Weizenmehl</li>" in html


def test_page_escapes_html_and_script_breakout():
    md = MD.replace('title: "Buttermilch-Pancakes"', 'title: "A </script><b>x</b>"')
    html = bring.page(md)
    assert "</script><b>" not in html
    assert "&lt;b&gt;" in html


def test_secret_is_created_once(tmp_path):
    f = tmp_path / "bring_secret"
    first = bring.load_secret(f)
    assert len(first) >= 32
    assert bring.load_secret(f) == first
