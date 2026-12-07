import assert from "node:assert/strict";
import test from "node:test";
import { clampScale } from "../features/learner-studio/canvas/use-camera";

test("clampScale keeps zoom between 0.3 and 2.2", () => {
  assert.equal(clampScale(0.1), 0.3);
  assert.equal(clampScale(5), 2.2);
  assert.equal(clampScale(1.1), 1.1);
});
