import fs from "node:fs";
import path from "node:path";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

/**
 * Upstream's own tests, run against our copies of the files they test (src/v2/adapted). So a fix
 * upstream tests must work in our copy too. A copy whose test differs has its own beside it.
 */
const SRC = path.resolve(import.meta.dirname, "src");
const ADAPTED = path.join(SRC, "v2/adapted");
const files = (folder: string) =>
  fs.readdirSync(folder, { recursive: true, encoding: "utf8" }).filter((name) => /\.tsx?$/.test(name));

const copies = new Set(files(ADAPTED));
const importsOf = (name: string) =>
  [...fs.readFileSync(path.join(SRC, name), "utf8").matchAll(/from "(\.[^"]+)"/g)].map((m) =>
    path.join(path.dirname(name), m[1])
  );
const tests = files(SRC).filter(
  (name) =>
    /\.test\.tsx?$/.test(name) &&
    !name.startsWith("v2/") &&
    !copies.has(name) &&
    importsOf(name).some((from) => copies.has(`${from}.tsx`) || copies.has(`${from}.ts`))
);

const useCopies: Plugin = {
  name: "use-adapted-copies",
  enforce: "pre",
  async resolveId(source, importer) {
    if (!importer || !tests.includes(path.relative(SRC, importer.split("?")[0]))) return null;
    const found = await this.resolve(source, importer, { skipSelf: true });
    const name = found && path.relative(SRC, found.id);
    return name && copies.has(name) ? path.join(ADAPTED, name) : null;
  },
};

export default defineConfig({
  plugins: [useCopies, react()],
  test: {
    environment: "jsdom",
    pool: "vmThreads",
    include: tests.map((name) => `src/${name}`),
    setupFiles: ["./src/test/setup.ts"],
  },
});
