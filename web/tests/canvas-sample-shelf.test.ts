import assert from "node:assert/strict";
import test from "node:test";

import { sampleShelfState } from "../features/learner-studio/canvas/canvas-store";
import type { SampleSpace } from "../lib/sample-spaces-api";

const probability = (courseId: string | null = null): SampleSpace => ({
  key: "probability",
  subject_family: "stem",
  title: { zh: "概率论入门", en: "Introduction to Probability" },
  description: { zh: "概率", en: "Probability" },
  course_id: courseId,
});
const contract = (courseId: string | null = null): SampleSpace => ({
  key: "contract-law",
  subject_family: "humanities",
  title: { zh: "合同法基础", en: "Contract Law Foundations" },
  description: { zh: "合同法", en: "Contract law" },
  course_id: courseId,
});

test("keeps the unopened example card after only the sibling example was opened", () => {
  const state = sampleShelfState([probability("course_p"), contract(null)], ["course_p"]);
  assert.equal(state.show, true);
  assert.deepEqual([...state.openedKeys], ["probability"]);
  assert.deepEqual(state.unopenedKeys, ["contract-law"]);
});

test("retires the example shelf once every example is open, a real course exists, or the learner collapsed it", () => {
  assert.equal(sampleShelfState([probability("course_p"), contract("course_c")], ["course_p", "course_c"]).show, false);
  assert.equal(sampleShelfState([probability("course_p"), contract(null)], ["course_p", "course_own"]).show, false);
  assert.equal(sampleShelfState([probability("course_p"), contract(null)], ["course_p"], true).show, false);
});

test("shows both examples on an empty workspace and does not treat sample courses as owned courses", () => {
  const fresh = sampleShelfState([probability(), contract()], []);
  assert.equal(fresh.show, true);
  assert.deepEqual(fresh.unopenedKeys, ["probability", "contract-law"]);
  assert.equal(fresh.openedKeys.size, 0);
  assert.equal(sampleShelfState([probability(), contract()], ["course_a"]).show, false);
});
