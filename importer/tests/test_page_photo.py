"""images.from_url(): which photo of a web page belongs to a recipe.
Pages are served from memory (images._get is stubbed), so no network is needed."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import images  # noqa: E402

BASE = "https://cook.test/post/"

# Several recipes on one page, no og:image, author photo in JSON-LD (like chrisyoungcooks.com)
MULTI = """<html><head><title>Triple-Cooked Chips and Deep-Fried Steak</title>
<script type="application/ld+json">{"@graph":[
 {"@type":"Person","name":"Chris","image":"https://secure.gravatar.com/avatar/abc?s=512"},
 {"@type":"Article","headline":"Triple-Cooked Chips and Deep-Fried Steak"}]}</script></head><body>
<img src="https://cook.test/uploads/Head-Shot-Chris.jpg" alt="Photo of chef Chris Young.">
<h2>Deep-Fried Steak</h2><img src="https://cook.test/uploads/steak.jpg" alt="Steak with chips">
<h3>Hello there</h3><h3>Ingredients</h3>
<h2>The Fat Duck's Triple-Cooked Chips, Starting From Frozen</h2>
<img width="60" src="https://cook.test/uploads/tiny.jpg"><img src="https://cook.test/uploads/chips.jpg">
<h3>Ingredients</h3>
<h2>Bordelaise</h2><img data-src="/uploads/bordelaise.jpg" src="data:image/png;base64,AAAA">
<h3>Ingredients</h3></body></html>"""

SINGLE = """<html><head><title>Lasagne</title>
<meta property="og:image" content="https://cook.test/uploads/lasagne-hero.jpg">
<script type="application/ld+json">{"@type":"Recipe","name":"Lasagne","image":["https://cook.test/uploads/lasagne-ld.jpg"]}</script>
</head><body><h1>Lasagne</h1><img src="https://cook.test/uploads/ad-banner.jpg"></body></html>"""

ONLY_AUTHOR = """<html><head><script type="application/ld+json">
{"@type":"Person","image":"https://cook.test/uploads/author.jpg"}</script></head><body><h1>Soup</h1></body></html>"""

LD_ONLY = """<html><head><script type="application/ld+json">[
{"@type":"Recipe","name":"Pancakes","image":{"@type":"ImageObject","url":"https://cook.test/uploads/pancakes.jpg"}},
{"@type":"Recipe","name":"Waffles","image":"https://cook.test/uploads/waffles.jpg"}]</script></head><body></body></html>"""


@pytest.fixture
def serve(monkeypatch):
    pages = {}

    def get(url, limit=0, timeout=0):
        if url in pages:
            return pages[url].encode()
        if "/uploads/" in url:
            return b"IMG:" + url.encode()
        raise OSError("not found")

    monkeypatch.setattr(images, "_get", get)
    return pages


@pytest.mark.parametrize("title, photo", [
    ("Deep-Fried Steak", "steak.jpg"),
    ("Deep-fried hanger steak", "steak.jpg"),          # wording differs from the heading
    ("Triple-cooked chips", "chips.jpg"),              # skips the tiny image
    ("Sauce bordelaise", "bordelaise.jpg"),            # lazy-loaded (data-src)
])
def test_each_recipe_gets_its_own_photo(serve, title, photo):
    serve[BASE] = MULTI
    assert images.from_url(BASE, title)[1].endswith(photo)


def test_never_the_author_photo(serve):
    serve[BASE] = MULTI
    assert images.from_url(BASE, "Something else entirely") is None
    serve[BASE] = ONLY_AUTHOR
    assert images.from_url(BASE, "Soup") is None


def test_single_recipe_page_keeps_og_image(serve):
    serve[BASE] = SINGLE
    assert images.from_url(BASE, "Lasagne")[1].endswith("lasagne-hero.jpg")
    assert images.from_url(BASE)[1].endswith("lasagne-hero.jpg")


def test_jsonld_recipe_image_matching_the_title(serve):
    serve[BASE] = LD_ONLY
    assert images.from_url(BASE, "Waffles")[1].endswith("waffles.jpg")
    assert images.from_url(BASE, "Pancakes")[1].endswith("pancakes.jpg")
