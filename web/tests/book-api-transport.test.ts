// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";

const source = readFileSync(
  path.resolve(process.cwd(), "lib/book-api.ts"),
  "utf8",
);

test("saved book references use only the authenticated archive reader", () => {
  assert.match(source, /apiFetch\(apiUrl\(path\)/);
  assert.match(source, /\/api\/dashboard\/archived-books/);
  assert.match(source, /encodeURIComponent\(bookId\)/);
  assert.doesNotMatch(source, /WebSocket|POST|PATCH|DELETE|confirm_proposal|compile_page/);
});
