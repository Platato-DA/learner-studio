// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";

const quizViewer = readFileSync(
  path.resolve(process.cwd(), "components/quiz/QuizViewer.tsx"),
  "utf8",
);

test("fill-in-the-blank questions expose the existing image answer flow", () => {
  assert.match(
    quizViewer,
    /const canAttachImage = isFillBlank \|\| !isGradable;?/,
  );
  assert.match(quizViewer, /\{canAttachImage && \(/);
  assert.match(
    quizViewer,
    /if \(canAttachImage && ans\.images\.length > 0\) return false;?/,
  );
});

test("image-only fill-in-the-blank submissions can reveal the reference and self-assess", () => {
  assert.match(quizViewer, /if \(!isAutoGradable\(question\) \|\| !userAnswer\) return null/);
  assert.match(quizViewer, /needsSelfAssessment = !isGradable \|\| \(isFillBlank && !ans\.typed\.trim\(\) && ans\.images\.length > 0\)/);
  assert.match(quizViewer, /ans\.submitted && needsSelfAssessment && \(/);
});
