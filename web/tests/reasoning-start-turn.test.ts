import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";

import { buildStartTurnInput } from "../features/chat/controllers/buildStartTurnInput";
import type { CourseLabInput } from "../features/chat/model/start-turn";
import { ApiError } from "../shared/api/errors";

const plain = { content: "继续", courseId: "c1", sessionId: "s1", clientSubmissionId: "retry-1" };
const lab: CourseLabInput = {
  origin: { kind: "pack", id: "ride.home", rev: 1 },
  change: "home", rule: null, locale: "zh-CN",
};

test("ordinary course turns and retries preserve the pre-lab wire bytes", () => {
  for (const input of [plain, { ...plain, courseLab: undefined }]) {
    const wire = buildStartTurnInput(input);
    assert.equal("course_lab" in wire, false);
    assert.equal(wire.client_submission_id, "retry-1");
    // JSON.stringify of this fixture on the P0 baseline (019f348c).
    assert.equal(createHash("sha256").update(JSON.stringify(wire)).digest("hex"),
      "418fc467b01e82f04d6fcf7da1f152288fa4a7166b162b3a2fd85d08175e933c"); // pragma: allowlist secret
  }
});

test("a single explicit command carries only the public pack input, never inherited by follow-ups", () => {
  const examples: CourseLabInput[] = [
    lab,
    { ...lab, change: "equal_time", rule: "total_rate" },
    { origin: { ...lab.origin, id: "books.blue" }, change: "swap_given", rule: "given", locale: "en" },
    { origin: { ...lab.origin, id: "logic.badge" }, change: "stay_out", rule: "iff", locale: "en" },
  ];
  for (const courseLab of examples) {
    const wire = buildStartTurnInput({ ...plain, courseLab });
    assert.ok("course_lab" in wire);
    const { course_lab, ...rest } = wire;
    assert.deepEqual(course_lab, courseLab);
    assert.notEqual(course_lab?.origin, courseLab.origin);
    assert.deepEqual(rest, buildStartTurnInput(plain));
  }
});

test("reject malformed, extra, hidden and cross-pack inputs before serialization", () => {
  const invalid = (error: unknown) => error instanceof ApiError && error.code === "invalid_turn_input";
  for (const courseLab of [
    null, {}, { ...lab, locale: "fr" }, { ...lab, rule: undefined },
    { ...lab, change: "swap_given" }, { ...lab, rule: "reverse" },
    { ...lab, request_id: "q" }, { ...lab, answer: 15 }, { ...lab, allowed: true },
    ...[{ kind: "page" }, { id: "unknown" }, { rev: 0 }, { rev: 1.1 }, { page: 1 }]
      .map(extra => ({ ...lab, origin: { ...lab.origin, ...extra } })),
  ]) {
    assert.throws(() => buildStartTurnInput({ ...plain, courseLab: courseLab as CourseLabInput }), invalid);
  }
  for (const capabilityConfig of [{ course_lab: lab }, { courseLab: lab }]) {
    assert.throws(() => buildStartTurnInput({ ...plain, capabilityConfig }), invalid);
  }
});
