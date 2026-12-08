// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { cpSync, existsSync, mkdirSync, rmSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const webRoot = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
);
/**
 * Copy PDF.js decoders and character maps into Next's public asset tree.
 *
 * PDF.js loads these files at runtime. Next's standalone tracing leaves
 * them out of the release unless they are copied here.
 */
export function copyPdfjsAssets() {
  for (const folder of ["wasm", "cmaps"]) {
    const sourceDir = path.join(webRoot, "node_modules", "pdfjs-dist", folder);
    const targetDir = path.join(webRoot, "public", "pdfjs", folder);
    if (!existsSync(sourceDir)) {
      throw new Error(
        `Missing PDF.js assets at ${sourceDir}. Run npm install first.`,
      );
    }
    rmSync(targetDir, { recursive: true, force: true });
    mkdirSync(targetDir, { recursive: true });
    cpSync(sourceDir, targetDir, { recursive: true });
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  copyPdfjsAssets();
}
