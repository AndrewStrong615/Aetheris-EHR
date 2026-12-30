// The small reading model in the browser (reader/README.md; what it is for: reader.ts). It runs in WebAssembly in a thread of its own, on any computer or tablet; the words never leave the device.
// The model comes from this app itself (public/reader/, put there by reader_files.mjs) and stays in the browser's own store, so it is fetched once.
// In: { id, words? } (without words: only load it). Out: loading { progress: percent } / ready / line { id, line } / error { id, message }.
import * as lib from "@huggingface/transformers";
import { READER, READER_BYTES } from "./readerModel";

const root = process.env.NEXT_PUBLIC_BASE_PATH ?? "", engine = new URL(root + "/speech/", self.location.origin).href, wasm = lib.env.backends.onnx.wasm!;
lib.env.allowRemoteModels = false; lib.env.allowLocalModels = true; lib.env.localModelPath = root + "/reader/";
wasm.wasmPaths = { mjs: engine + "ort-wasm-simd-threaded.mjs", wasm: engine + "ort-wasm-simd-threaded.wasm" };      // the same engine as the dictation's
if (self.crossOriginIsolated) wasm.numThreads = Math.max(1, Math.min(4, (navigator.hardwareConcurrency || 2) - 1));
let have = 0;      // one percentage for all files, counted as they arrive (as in whisper.worker.ts)
lib.env.fetch = async (url: any, init?: any) => {
  const r = await fetch(url, init); if (!r.body) return r;
  const count = new TransformStream<Uint8Array, Uint8Array>({ transform(part, out) { have += part.length; self.postMessage({ type: "loading", progress: Math.min(99, (100 * have) / READER_BYTES) }); out.enqueue(part); } });
  return new Response(r.body.pipeThrough(count), { status: r.status, statusText: r.statusText, headers: r.headers });
};
let model: Promise<(words: string) => Promise<string>> | null = null;
const get = () => model ??= Promise.all([lib.AutoTokenizer.from_pretrained(READER), lib.AutoModelForSeq2SeqLM.from_pretrained(READER, { dtype: "q8", device: "wasm" })]).then(([tok, m]) => async (words: string) => {
  const out: any = await m.generate({ ...(tok(words, { truncation: true, max_length: 96 }) as any), max_new_tokens: 64, do_sample: false }); return tok.batch_decode(out, { skip_special_tokens: true })[0];
}).then((f) => { self.postMessage({ type: "ready" }); return f; }, (e) => { model = null; throw e; });

self.onmessage = async ({ data }: MessageEvent<{ id: number; words?: string }>) => {
  try { const read = await get(); if (data.words) self.postMessage({ type: "line", id: data.id, line: await read(data.words) }); } catch (e: any) { self.postMessage({ type: "error", id: data.id, message: String(e?.message ?? e) }); }
};
