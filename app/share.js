/* Shared-content helpers for "Teilen" from the phone (Android share target,
   iPhone shortcut). Classic script: in the browser it sets window.RecipeShare,
   in Node (tests) it is loaded with require(). */
(function (root) {
  // http(s) link up to the next whitespace; trailing punctuation is stripped below
  const LINK = /https?:\/\/[^\s<>"]+/i;
  // characters that end a sentence or close a bracket rather than belong to the link
  const TRAILING = /[.,;:!?)\]}'»“”]+$/;

  /* First http(s) link in the shared fields. Apps differ: some fill `url`,
     many (Instagram, Chrome on Android) put the link into `text`. */
  function findSharedLink({ url = "", text = "", title = "" } = {}) {
    for (const field of [url, text, title]) {
      const m = String(field || "").match(LINK);
      if (m) return m[0].replace(TRAILING, "");
    }
    return null;
  }

  /* title/text/url from the page's query string, or null if nothing was shared */
  function sharePayloadFromParams(params) {
    const p = { title: "", text: "", url: "" };
    for (const k of Object.keys(p)) p[k] = (params.get(k) || "").trim();
    return p.title || p.text || p.url ? p : null;
  }

  const api = { findSharedLink, sharePayloadFromParams };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.RecipeShare = api;
})(typeof self !== "undefined" ? self : this);
