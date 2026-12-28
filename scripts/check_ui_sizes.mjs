#!/usr/bin/env node
/**
 * check_frontend_size.mjs, once for upstream's app and once for ours. src/v2/ui.tsx loads each app's
 * own code separately, so for each the app itself is measured with its first page.
 */
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const STATIC_DIR = path.resolve(process.argv[2] || path.join(ROOT, "src/chavanni/web/static"));
const FIRST_PAGE = "src/pages/OverviewPage.tsx";
const APPS = {
  "Our app": ["src/v2/adapted/App.tsx", "src/v2/pages/SummaryV2.tsx"],
  "Upstream's app": ["src/v2/OriginalApp.tsx", FIRST_PAGE],
};

const manifestFile = path.join(STATIC_DIR, ".vite/manifest.json");
if (!fs.existsSync(manifestFile)) {
  console.error(`ERROR: missing ${manifestFile}; run pnpm --dir frontend build first.`);
  process.exit(1);
}
const manifest = JSON.parse(fs.readFileSync(manifestFile, "utf8"));

/** Vite gives a file that shares code with another one a name, not a source. */
function keyOf(source) {
  const name = path.basename(source, ".tsx");
  const found = Object.keys(manifest).filter((key) => manifest[key].src === source);
  const named = Object.keys(manifest).filter((key) => !manifest[key].src && manifest[key].name === name);
  const keys = found.length ? found : named;
  if (keys.length !== 1) {
    console.error(`ERROR: ${keys.length} files in the build for ${source}, not 1.`);
    process.exit(1);
  }
  return keys[0];
}

let failed = false;
for (const [app, sources] of Object.entries(APPS)) {
  console.log(`${app}:`);
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "chavanni-size-"));
  try {
    const keys = sources.map(keyOf);
    const page = manifest[keys[1]];
    // The size check looks for this page, so ours is measured in its place.
    const measured = { ...page, src: FIRST_PAGE, imports: [...(page.imports ?? []), keys[0]] };
    fs.mkdirSync(path.join(folder, ".vite"));
    fs.writeFileSync(
      path.join(folder, ".vite/manifest.json"),
      JSON.stringify({ ...manifest, [FIRST_PAGE]: measured })
    );
    fs.copyFileSync(path.join(STATIC_DIR, "index.html"), path.join(folder, "index.html"));
    fs.symlinkSync(path.join(STATIC_DIR, "assets"), path.join(folder, "assets"));
    const check = path.join(ROOT, "scripts/check_frontend_size.mjs");
    failed = spawnSync(process.execPath, [check, folder], { stdio: "inherit" }).status !== 0 || failed;
  } finally {
    fs.rmSync(folder, { recursive: true });
  }
}
process.exit(failed ? 1 : 0);
