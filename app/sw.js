/* Service worker: only receives "Teilen" from Android (Web Share Target, see
   manifest.webmanifest). The share arrives as POST /share; it is parked in
   Cache Storage and the app picks it up after the redirect to /?share=pending.
   All other requests go to the network untouched (no offline cache). */
const SHARE_CACHE = "rv-share";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));

self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (event.request.method !== "POST" || url.origin !== self.location.origin || url.pathname !== "/share") return;
  event.respondWith(stashShare(event.request));
});

async function stashShare(request) {
  try {
    const form = await request.formData();
    const file = form.getAll("file").find(f => f instanceof File && f.size > 0) || null;
    const meta = {
      title: String(form.get("title") || ""),
      text: String(form.get("text") || ""),
      url: String(form.get("url") || ""),
      file: file && { name: file.name || "Geteilte Datei", type: file.type || "application/octet-stream" },
    };
    const cache = await caches.open(SHARE_CACHE);
    await cache.put("/share/meta", new Response(JSON.stringify(meta), { headers: { "Content-Type": "application/json" } }));
    if (file) await cache.put("/share/file", new Response(file, { headers: { "Content-Type": meta.file.type } }));
    return Response.redirect("/?share=pending", 303);
  } catch (err) {
    console.error("share target: could not read the shared data", err);
    return Response.redirect("/?share=failed", 303);
  }
}
