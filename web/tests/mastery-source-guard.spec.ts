import { expect, it } from "vitest";
import { hasPendingMasteryQuestion } from "@/lib/mastery-question";
import type { StreamEvent } from "@/features/chat/model/protocol";

const event = (payload: Record<string, unknown>): StreamEvent => ({
  type: "tool_result", source: "mastery_path", stage: "responding", content: "", timestamp: 1,
  metadata: { tool_metadata: payload },
});
const question = event({ mastery_question: { question_id: "q1", prompt: "Explain the rule.", question_type: "short" } });
const grade = (extra: Record<string, unknown> = {}) => event({ mastery_grade: { result: {
  question_id: "q1", is_correct: true, learner_answer: "10 days", ...extra,
} } });

it("blocks old source cards for a question in another message until its final verdict", () => {
  const history = [{ events: [{ type: "sources", source: "mastery_path", stage: "responding", content: "", timestamp: 1, metadata: { sources: [] } } as StreamEvent] }, { events: [question] }];
  expect(hasPendingMasteryQuestion(history)).toBe(true);
  expect(hasPendingMasteryQuestion([...history, { events: [grade({ final: false, needs_clarification: true })] }])).toBe(true);
  expect(hasPendingMasteryQuestion([...history, { events: [grade()] }])).toBe(false);
});

it("allows browsing after a recorded skip and keeps incomplete question groups blocked", () => {
  expect(hasPendingMasteryQuestion([{ events: [question] }, { events: [event({ mastery_skip_question: { skipped: true, question_id: "q1" } })] }])).toBe(false);
  expect(hasPendingMasteryQuestion([{ events: [question, grade({ complete: false })] }])).toBe(true);
  expect(hasPendingMasteryQuestion([{ events: [] }])).toBe(false);
});
