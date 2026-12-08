import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import test from "node:test";

import {
  N12_CORE_ROUTES,
  N12_DRAWER_STATIC_ENTRIES,
  N12_DRAWER_STATIC_LINK_LIMIT,
  N12_RETIRED_REDIRECTS,
} from "./n12-navigation-contract";

const root = process.cwd();
const productionRoots = [
  "app",
  "components",
  "context",
  "features",
  "hooks",
  "lib",
  "shared",
];

function walk(directory: string): string[] {
  return readdirSync(directory).flatMap((name) => {
    const absolute = path.join(directory, name);
    return statSync(absolute).isDirectory() ? walk(absolute) : [absolute];
  });
}

test("N12 core-route contract is exactly 20 unique canonical routes", () => {
  assert.equal(N12_CORE_ROUTES.length, 20);
  assert.equal(new Set(N12_CORE_ROUTES.map((route) => route.path)).size, 20);
  assert.ok(N12_CORE_ROUTES.every((route) => route.path.startsWith("/")));
  assert.equal(
    N12_CORE_ROUTES.filter((route) => route.nav === "settings").length,
    1,
  );
  assert.ok(N12_CORE_ROUTES.every((route) => ["primary", "drawer", "settings"].includes(route.nav)));
  assert.equal(N12_DRAWER_STATIC_LINK_LIMIT, 40);
  assert.equal(N12_DRAWER_STATIC_ENTRIES.length, 7);
  assert.equal(new Set(N12_DRAWER_STATIC_ENTRIES.map(([id]) => id)).size, N12_DRAWER_STATIC_ENTRIES.length);
  assert.equal(new Set(N12_DRAWER_STATIC_ENTRIES.map(([, href]) => href)).size, N12_DRAWER_STATIC_ENTRIES.length);
  assert.deepEqual(
    N12_RETIRED_REDIRECTS.map((route) => route.from),
    [
      "/study-desk",
      "/study-desk/course%3Acourse_n12?dt_workspace=study&x=1",
      "/learning/journal",
      "/learning/mastery",
      "/learning/books",
      "/co-writer",
      "/co-writer/doc_n12",
    ],
  );
});

test("legacy-studio-nav has zero production residue", () => {
  const offenders: string[] = [];
  for (const rootName of productionRoots) {
    for (const file of walk(path.join(root, rootName))) {
      if (!/\.(?:ts|tsx|js|jsx|css|mjs|cjs)$/.test(file)) continue;
      if (readFileSync(file, "utf8").includes("legacy-studio-nav")) {
        offenders.push(path.relative(root, file));
      }
    }
  }
  assert.deepEqual(offenders, []);
});
