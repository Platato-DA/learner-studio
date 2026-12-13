import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

function readWebFile(...parts: string[]) {
  return fs.readFileSync(path.join(process.cwd(), ...parts), "utf8");
}

// Keyboard focus on a solid primary control must read twice: the outer ring
// (the global :focus-visible outline) plus a high-contrast inset edge in the
// on-primary colour, so the indication survives on the primary fill itself.
test("canvas primary controls keep an on-primary inset edge under keyboard focus", () => {
  const css = readWebFile("features", "learner-studio", "canvas", "canvas.module.css");
  assert.match(css, /\.root :focus-visible\s*\{[^}]*outline:\s*2px solid var\(--accent\)/);
  const edge = css.match(/:is\(([^)]+)\):focus-visible\s*\{\s*box-shadow:\s*inset 0 0 0 2px var\(--on-primary\)/);
  assert.ok(edge, "missing the inset on-primary focus edge rule");
  for (const selector of [".send", ".round.primary", ".primaryAction"]) {
    assert.ok(edge[1].split(",").map(part => part.trim()).includes(selector), `${selector} not covered`);
  }
});

test("the shared btn-primary path keeps a primary-foreground inset edge under keyboard focus", () => {
  const css = readWebFile("app", "globals.css");
  assert.match(css, /:focus-visible\s*\{[^}]*outline:\s*2px solid var\(--ring\)/);
  assert.match(css, /\.btn-primary:focus-visible,\n\.primary-solid:focus-visible\s*\{\s*box-shadow:\s*inset 0 0 0 2px var\(--primary-foreground\)/);
  // The glass glow is drawn with box-shadow too: focus must not clobber it.
  assert.match(
    css,
    /\.theme-glass \.btn-primary:focus-visible,\n\.theme-glass \.primary-solid:focus-visible\s*\{\s*box-shadow:\s*inset 0 0 0 2px var\(--primary-foreground\), 0 0 15px rgba\(157, 80, 187, 0\.4\)/,
  );
});

test("the learner-studio shared primary class carries the solid-primary focus marker", () => {
  const source = readWebFile("features", "learner-studio", "shared.tsx");
  const primary = source.match(/export const primaryClass = '([^']+)'/);
  assert.ok(primary, "primaryClass not found");
  assert.ok(primary[1].split(/\s+/).includes("primary-solid"));
  assert.match(primary[1], /bg-\[var\(--primary\)\]/);
  assert.match(primary[1], /text-\[var\(--primary-foreground\)\]/);
  assert.doesNotMatch(primary[1], /focus-visible:(?:outline-none|ring)/);
});
