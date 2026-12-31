// `npm run build:cloudflare`: the public demo (the same switches as .github/workflows/pages.yml, but at the top of its address, not under /Aetheris-EHR), made
// ready for Cloudflare in out/. Used by wrangler.jsonc at the top of the repository.
import { execSync } from "node:child_process";
import { rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { cut } from "./cut.mjs";

const WEB = join(dirname(fileURLToPath(import.meta.url)), ".."), OUT = join(WEB, "out");
rmSync(OUT, { recursive: true, force: true });
execSync("npm run build", { cwd: WEB, stdio: "inherit", env: { ...process.env, NEXT_PUBLIC_DEMO: "1", NEXT_PUBLIC_BASE_PATH: "", NEXT_PUBLIC_ENCOUNTER_WORKSPACE: "1", NEXT_PUBLIC_ASSISTANT: "1" } });
for (const f of cut(OUT)) console.log(`cloudflare: cut ${f}`);
// Cut off from other sites, as the app's own server says it (next.config.mjs): only then may the speech engine use several processor cores.
writeFileSync(join(OUT, "_headers"), "/*\n  Cross-Origin-Opener-Policy: same-origin\n  Cross-Origin-Embedder-Policy: require-corp\n");
