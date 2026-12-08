import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";

const root = process.cwd();
const source = (file: string) => readFileSync(path.join(root, file), "utf8");

test("reading side panels stay sheets below xl instead of squeezing the reader", () => {
  const workspace = source("components/reading/workspace/ReadingWorkspace.tsx");
  const navigator = source("components/reading/workspace/SourceNavigator.tsx");
  const motion = source("components/reading/workspace/panel-motion.module.css");

  assert.match(workspace, /xl:grid-cols-/);
  assert.doesNotMatch(workspace, /lg:grid-cols-/);
  assert.match(workspace, /\(min-width: 1280px\)/);
  assert.doesNotMatch(workspace, /\(min-width: 1024px\)/);
  assert.match(navigator, /xl:static xl:w-auto xl:shadow-none/);
  assert.doesNotMatch(navigator, /lg:static|lg:w-auto|lg:shadow-none/);
  assert.match(motion, /@media \(width < 1280px\) \{\s*\.navigator/);
});

test("course study workbench uses the single-column switch through the 1024px range", () => {
  const workspace = source("features/chat/components/ChatWorkspace.tsx");

  assert.match(workspace, /xl:hidden/);
  assert.match(workspace, /xl:grid-cols-\[minmax\(0,1\.5fr\)_minmax\(280px,0\.8fr\)\]/);
  assert.match(workspace, /hidden xl:flex/);
  assert.match(workspace, /xl:block xl:border-l/);
  assert.doesNotMatch(workspace, /lg:grid-cols-\[minmax/);
});

test("empty course card rails collapse to a compact prompt strip", () => {
  const panel = source("features/learner-studio/CourseLearningPanel.tsx");

  assert.match(panel, /if \(!card\)/);
  assert.match(panel, /compact strip/);
  assert.match(panel, /border-dashed border-\[var\(--border\)\]/);
});

test("long source-name chips are width-capped and ellipsized", () => {
  const citations = source("features/chat/messages/CourseCitationCards.tsx");

  assert.match(citations, /max-w-\[min\(100%,22rem\)\]/);
  assert.match(citations, /min-w-0 truncate/);
});

test("the course detail rail is container-adaptive rather than viewport-lg forced", () => {
  const globals = source("app/globals.css");

  assert.match(globals, /\.dt-course-layout \{ display: grid; gap: 1rem; \}/);
  assert.match(globals, /@container feature-page \(min-width: 1024px\)/);
  assert.doesNotMatch(globals, /@media \(min-width: 1024px\)[\s\S]{0,120}\.dt-course-layout/);
});
