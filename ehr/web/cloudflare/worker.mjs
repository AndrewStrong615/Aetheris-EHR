// Runs on Cloudflare, only for an address that is no file of the demo: a file that cut.mjs had to cut is put together again while it is sent; all else is the
// "not found" page. It keeps nothing and logs nothing.
export default {
  async fetch(request, env, ctx) {
    const part = (end) => env.ASSETS.fetch(new URL(new URL(request.url).pathname + end, request.url));
    const list = request.method === "GET" || request.method === "HEAD" ? await part(".cut") : null;
    if (!list?.ok) return env.ASSETS.fetch(request);
    const { size, parts } = await list.json(), { readable, writable } = new FixedLengthStream(size);
    const headers = new Headers({ "Content-Type": new URL(request.url).pathname.endsWith(".wasm") ? "application/wasm" : "application/octet-stream", "Content-Length": String(size),
      "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Embedder-Policy": "require-corp" });
    if (request.method === "HEAD") return new Response(null, { headers });
    const send = async () => {
      for (let i = 0; i < parts; i++) {
        const r = await part(`.part${i}`); if (!r.ok) throw new Error(`part ${i}: ${r.status}`);
        await r.body.pipeTo(writable, { preventClose: true });
      }
      await writable.close();
    };
    // A part that is missing breaks the answer off, so that the browser never takes half a file for a whole one.
    ctx.waitUntil(send().catch((e) => writable.abort(e).catch(() => {})));
    return new Response(readable, { headers });
  },
};
