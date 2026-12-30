// Puts the small reading model next to the app (public/reader/, not in git), for the builds that read free wording on the device itself: the public demo, or NEXT_PUBLIC_READER=device.
// The model is our own (../reader/README.md) and lies as files at this repository's releases; every file is checked against its fingerprint, and a build that cannot get them fails.
// Every other build leaves it out: the real EHR asks a server of the clinic (docs/ASSISTANT_SERVER.md) or nobody.
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url)), NAME = "reader-1", OUT = join(HERE, "public/reader", NAME);
const FILES = {
};
if ((process.env.NEXT_PUBLIC_READER || (process.env.NEXT_PUBLIC_DEMO === "1" ? "device" : "")) !== "device" && !process.argv.includes("--always")) { rmSync(join(HERE, "public/reader"), { recursive: true, force: true }); process.exit(0); }
const right = (path, sum) => existsSync(path) && createHash("sha256").update(readFileSync(path)).digest("hex") === sum;
for (const [name, sum] of Object.entries(FILES)) {
  const to = join(OUT, name); if (right(to, sum)) continue; mkdirSync(dirname(to), { recursive: true });
  for (let go = 1; ; go++) try {
    const r = await fetch(`https://github.com/AndrewStrong615/Aetheris-EHR/releases/download/${NAME}/${name.replace("/", ".")}`); if (!r.ok) throw new Error(`${r.status}`);
    writeFileSync(to + ".part", Buffer.from(await r.arrayBuffer())); if (!right(to + ".part", sum)) throw new Error("not the expected file");
    renameSync(to + ".part", to); console.log(`reading model: ${name}`); break;
  } catch (e) { rmSync(to + ".part", { force: true }); if (go === 3) { console.error(`reading model: ${name} could not be fetched (${e.message})`); process.exit(1); } await new Promise((ok) => setTimeout(ok, 2000 * go)); }
}
const all = Object.keys(FILES).reduce((n, f) => n + statSync(join(OUT, f)).size, 0), said = readFileSync(join(HERE, "lib/assistant/readerModel.ts"), "utf8");
if (!said.includes(`READER_BYTES = ${all};`) || !said.includes(`READER = "${NAME}"`)) { console.error(`reading model: ${NAME}, ${all} bytes, but lib/assistant/readerModel.ts says something else`); process.exit(1); }
console.log("reading model: ready");
