// The demo on Cloudflare: a file that is too big for it is cut and comes back whole, byte for byte; a missing part is an error, never half a file. No browser, no network.
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { cut } from "../cloudflare/cut.mjs";
import worker from "../cloudflare/worker.mjs";

// Cloudflare's own stream: breaks off when fewer bytes came than were promised
globalThis.FixedLengthStream = class extends TransformStream { constructor(size) { let n = 0; super({ transform(b, c) { n += b.length; c.enqueue(b); }, flush() { if (n !== size) throw new Error("wrong length"); } }); } };
const dir = mkdtempSync(join(tmpdir(), "cut-")), most = 1000, ctx = { waitUntil() {} };
const env = { ASSETS: { async fetch(r) { const p = join(dir, new URL(r.url ?? r).pathname); return existsSync(p) && statSync(p).isFile() ? new Response(readFileSync(p)) : new Response("not found page", { status: 404 }); } } };
const get = (path, method = "GET") => worker.fetch(new Request("https://demo.example" + path, { method }), env, ctx);
try {
  mkdirSync(join(dir, "speech/onnx"), { recursive: true });
  const files = { "speech/onnx/a.onnx": 2500, "speech/b.wasm": 3000, "c.bin": 1001 };      // not a multiple, a multiple, one byte too many
  for (const f in files) writeFileSync(join(dir, f), files[f] = randomBytes(files[f]));
  writeFileSync(join(dir, "small.txt"), randomBytes(1000));
  assert.deepEqual(cut(dir, most).sort(), Object.keys(files).sort());
  assert.equal(statSync(join(dir, "small.txt")).size, 1000);
  for (const [f, was] of Object.entries(files)) {
    assert(!existsSync(join(dir, f)), f + " is still there in one piece");
    const r = await get("/" + f); assert.equal(r.status, 200); assert.equal(r.headers.get("content-length"), String(was.length)); assert.equal(r.headers.get("cross-origin-embedder-policy"), "require-corp");
    assert(Buffer.from(await r.arrayBuffer()).equals(was), f + " came back different");
    const h = await get("/" + f, "HEAD"); assert.equal(h.headers.get("content-length"), String(was.length)); assert.equal((await h.arrayBuffer()).byteLength, 0);
  }
  assert.equal((await get("/speech/b.wasm")).headers.get("content-type"), "application/wasm");
  assert.equal((await get("/nothing")).status, 404); assert.equal((await get("/c.bin", "POST")).status, 404);
  rmSync(join(dir, "speech/b.wasm.part1")); const broken = await get("/speech/b.wasm"); await assert.rejects(broken.arrayBuffer());
  console.log("cloudflare_unit: ok");
} finally { rmSync(dir, { recursive: true, force: true }); }
