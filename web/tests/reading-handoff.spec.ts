import { beforeEach, expect, it } from "vitest";
import { hasPendingReadingHandoff, setPendingReadingHandoff, takePendingReadingHandoff } from "@/lib/reading-handoff";
import { updateRecoveryPrincipal } from "@/lib/recovery-principal";

const target = "/learning/reading/chapter?course=course-a&dt_workspace=workspace-a";

function authenticate(userId: string) {
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: userId });
}

beforeEach(() => {
  authenticate("learner-a");
  history.replaceState(null, "", "/courses/course-a?dt_workspace=workspace-a");
  setPendingReadingHandoff("Private opening line", target);
});

it("delivers once, only to the intended collection, course, and content workspace", () => {
  for (const [href, collectionId] of [
    [target.replace("/chapter", "/another"), "another"],
    [target.replace("workspace-a", "workspace-b"), "chapter"],
    [target.replace("course-a", "course-b"), "chapter"],
    [target.replace("/chapter?", "/chapter/sessions/earlier?"), "chapter"],
  ]) {
    history.replaceState(null, "", href);
    expect(hasPendingReadingHandoff(collectionId)).toBe(false);
    expect(takePendingReadingHandoff(collectionId)).toBe("");
  }

  history.replaceState(null, "", target);
  expect(hasPendingReadingHandoff("chapter")).toBe(true);
  expect(takePendingReadingHandoff("chapter")).toBe("Private opening line");
  expect(takePendingReadingHandoff("chapter")).toBe("");
});

it("drops the hand-off across principal changes and a return to the same account", () => {
  authenticate("learner-b");
  history.replaceState(null, "", target);
  expect(takePendingReadingHandoff("chapter")).toBe("");

  authenticate("learner-a");
  setPendingReadingHandoff("Old session text", target);
  updateRecoveryPrincipal(null);
  authenticate("learner-a");
  expect(takePendingReadingHandoff("chapter")).toBe("");
});

it("never falls back to a generic reading prompt left in tab storage", () => {
  setPendingReadingHandoff("", target);
  sessionStorage.setItem("deeptutor.pendingPrompt.immersive_reading", "Old unscoped text");
  history.replaceState(null, "", target);
  expect(takePendingReadingHandoff("chapter")).toBe("");
});
