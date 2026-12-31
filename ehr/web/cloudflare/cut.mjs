// Cloudflare takes no file over 25 MiB, and the speech and reading models have files of up to 72 MB. Each of these becomes name.part0, name.part1, ... and
// name.cut, which says how many and how long; worker.mjs gives them out as the one file they were, so the app itself knows nothing of it.
import { readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { join, relative } from "node:path";

export function cut(folder, most = 20 * 1024 * 1024) {
  const big = readdirSync(folder, { recursive: true, withFileTypes: true }).filter((f) => f.isFile()).map((f) => join(f.parentPath, f.name)).filter((f) => statSync(f).size > most);
  for (const f of big) {
    const all = readFileSync(f), parts = Math.ceil(all.length / most);
    for (let i = 0; i < parts; i++) writeFileSync(`${f}.part${i}`, all.subarray(i * most, (i + 1) * most));
    writeFileSync(`${f}.cut`, JSON.stringify({ size: all.length, parts }));
    rmSync(f);
  }
  return big.map((f) => relative(folder, f));
}
