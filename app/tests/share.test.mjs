// Run: node --test app/tests
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { findSharedLink, sharePayloadFromParams } = require("../share.js");

test("link in the url field", () => {
  assert.equal(findSharedLink({ url: "https://www.chefkoch.de/rezepte/123/x.html" }),
    "https://www.chefkoch.de/rezepte/123/x.html");
});

test("link inside the text field (Instagram, Chrome on Android)", () => {
  assert.equal(findSharedLink({ title: "Lasagne", text: "Schau mal: https://example.com/lasagne?ref=share toll!" }),
    "https://example.com/lasagne?ref=share");
});

test("url field wins over text", () => {
  assert.equal(findSharedLink({ url: "https://a.example/r", text: "https://b.example/r" }), "https://a.example/r");
});

test("trailing punctuation and closing brackets are not part of the link", () => {
  assert.equal(findSharedLink({ text: "(siehe https://example.com/rezept)." }), "https://example.com/rezept");
  assert.equal(findSharedLink({ text: "Link: https://example.com/a, danke" }), "https://example.com/a");
});

test("no link", () => {
  assert.equal(findSharedLink({ title: "Notiz", text: "200 g Mehl, 2 Eier" }), null);
  assert.equal(findSharedLink({}), null);
  assert.equal(findSharedLink({ text: "ftp://example.com/x" }), null);
});

test("payload from query parameters (iPhone shortcut)", () => {
  const p = sharePayloadFromParams(new URLSearchParams("url=https%3A%2F%2Fexample.com%2Fr&title=Suppe"));
  assert.deepEqual(p, { title: "Suppe", text: "", url: "https://example.com/r" });
});

test("no share parameters -> null", () => {
  assert.equal(sharePayloadFromParams(new URLSearchParams("")), null);
  assert.equal(sharePayloadFromParams(new URLSearchParams("foo=1")), null);
  assert.equal(sharePayloadFromParams(new URLSearchParams("url=&text=%20")), null);
});
