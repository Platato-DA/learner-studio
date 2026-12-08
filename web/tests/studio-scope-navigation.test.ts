import assert from "node:assert/strict";
import test from "node:test";

import {
  courseScope,
  planStudioScopeSwitch,
  shouldWriteStudioSessionUrl,
} from "../lib/studio-conversation";
import type { SessionSummary } from "../lib/session-api";

function session(id: string, courseId?: string): SessionSummary {
  return {
    id,
    session_id: id,
    title: id,
    created_at: 1,
    updated_at: 1,
    message_count: 1,
    last_message: "",
    preferences: courseId ? { course_id: courseId } : {},
  } as SessionSummary;
}

test("rapid A to B to A scope switches keep the final session binding", () => {
  const sessions = [session("session-a", "course-a"), session("session-b", "course-b")];
  const toB = planStudioScopeSwitch({
    workspace: "study",
    scope: courseScope("course-b"),
    sessions,
  });
  assert.equal(toB.sessionId, "session-b");
  assert.match(toB.href, /\/chat\/session-b/);
  assert.match(toB.href, /scope=course%3Acourse-b/);
  assert.equal(toB.draftConfiguration, null);

  const backToA = planStudioScopeSwitch({
    workspace: "study",
    scope: courseScope("course-a"),
    sessions,
  });
  assert.equal(backToA.sessionId, "session-a");
  assert.match(backToA.href, /\/chat\/session-a/);
  assert.match(backToA.href, /scope=course%3Acourse-a/);
});

test("a scope without a session is a fresh draft, never the old session", () => {
  const plan = planStudioScopeSwitch({
    workspace: "study",
    scope: courseScope("course-c"),
    sessions: [session("session-a", "course-a")],
  });
  assert.equal(plan.sessionId, null);
  assert.equal(plan.draftConfiguration?.courseId, "course-c");
  assert.doesNotMatch(plan.href, /\/chat\/session-a/);
  assert.match(plan.href, /\/chat\?/);
  assert.match(plan.href, /course=course-c/);
});

test("the URL writer cannot bounce a target scope back to the stale session", () => {
  assert.equal(
    shouldWriteStudioSessionUrl({
      studioChat: true,
      stateSessionId: "session-a",
      routeSessionId: null,
      entrySessionId: null,
      stateScope: courseScope("course-a"),
      requestedScope: courseScope("course-b"),
      currentRouteDraft: false,
    }),
    false,
  );
  assert.equal(
    shouldWriteStudioSessionUrl({
      studioChat: true,
      stateSessionId: "session-new",
      routeSessionId: null,
      entrySessionId: null,
      stateScope: courseScope("course-b"),
      requestedScope: courseScope("course-b"),
      currentRouteDraft: false,
    }),
    true,
  );
  assert.equal(
    shouldWriteStudioSessionUrl({
      studioChat: true,
      stateSessionId: "session-new",
      routeSessionId: null,
      entrySessionId: null,
      stateScope: "general",
      requestedScope: courseScope("course-b"),
      currentRouteDraft: true,
    }),
    true,
  );
});
