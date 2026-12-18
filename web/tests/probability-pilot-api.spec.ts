import { beforeEach, expect, it, vi } from "vitest";

import {
  advanceProbabilityPilot,
  clearProbabilityPilot,
  disputeProbabilityPilot,
  getProbabilityPilotStatus,
  pilotDelayedLock,
  resolveProbabilityPilotDispute,
  revealProbabilityPilot,
  saveProbabilityPilotDraft,
  startProbabilityPilot,
  submitProbabilityPilotAnswer,
} from "@/lib/probability-pilot-api";
import { ApiError } from "@/shared/api/errors";

const fixture = vi.hoisted(() => ({ fetch: vi.fn() }));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return { ...actual, apiFetch: fixture.fetch };
});

const ok = (body: unknown, status = 200) =>
  ({ ok: true, status, json: async () => body }) as Response;
const failed = (status: number, body: unknown) =>
  ({ ok: false, status, json: async () => body }) as Response;

beforeEach(() => {
  fixture.fetch.mockReset();
});

it("fetches status with workspace-scoped apiUrl, filters, and no-store", async () => {
  fixture.fetch.mockResolvedValue(ok({ enabled: true }));
  const controller = new AbortController();
  await getProbabilityPilotStatus("course/1", {
    materialId: "cm 1",
    conceptId: "conditional_denominator",
    signal: controller.signal,
  });
  const [url, init] = fixture.fetch.mock.calls[0];
  expect(String(url)).toContain(
    "/api/learner/courses/course%2F1/probability-pilot/status?material_id=cm+1&concept_id=conditional_denominator",
  );
  expect(String(url)).toContain("dt_workspace=");
  expect(init).toMatchObject({ cache: "no-store", signal: controller.signal });

  fixture.fetch.mockClear();
  await getProbabilityPilotStatus("course-1");
  expect(String(fixture.fetch.mock.calls[0][0])).toMatch(/\/status\?dt_workspace=/);
});

it("posts start, answer, reveal, advance, dispute, resolve, and clear with the server contract", async () => {
  fixture.fetch.mockResolvedValue(ok({ enabled: true }));

  await startProbabilityPilot("course-1", {
    conceptId: "conditional_denominator",
    materialId: "cm_1",
    newRound: true,
  });
  let [url, init] = fixture.fetch.mock.calls.at(-1)!;
  expect(String(url)).toContain("/api/learner/courses/course-1/probability-pilot/start");
  expect(init.method).toBe("POST");
  expect(init.headers).toEqual({ "Content-Type": "application/json" });
  expect(JSON.parse(init.body)).toEqual({
    concept_id: "conditional_denominator",
    material_id: "cm_1",
    new_round: true,
  });

  await submitProbabilityPilotAnswer("course-1", {
    conceptId: "conditional_denominator",
    roundId: "pr_1",
    itemId: "c1-g1-first",
    attemptId: "pa_1",
    answer: "A",
    materialId: "cm_1",
    version: "v1",
  });
  [url, init] = fixture.fetch.mock.calls.at(-1)!;
  expect(String(url)).toContain("/answer");
  expect(JSON.parse(init.body)).toEqual({
    concept_id: "conditional_denominator",
    round_id: "pr_1",
    item_id: "c1-g1-first",
    answer: "A",
    attempt_id: "pa_1",
    material_id: "cm_1",
    version: "v1",
  });

  await revealProbabilityPilot("course-1", {
    conceptId: "conditional_denominator",
    roundId: "pr_1",
    itemId: "c1-g1-new",
    mode: "hint",
    materialId: "cm_1",
    version: "v1",
  });
  [url, init] = fixture.fetch.mock.calls.at(-1)!;
  expect(String(url)).toContain("/reveal");
  expect(JSON.parse(init.body)).toEqual({
    concept_id: "conditional_denominator",
    round_id: "pr_1",
    item_id: "c1-g1-new",
    mode: "hint",
    material_id: "cm_1",
    version: "v1",
  });

  await advanceProbabilityPilot("course-1", {
    conceptId: "conditional_denominator",
    roundId: "pr_1",
    action: "delayed",
    materialId: "cm_1",
  });
  [url, init] = fixture.fetch.mock.calls.at(-1)!;
  expect(String(url)).toContain("/advance");
  expect(JSON.parse(init.body)).toEqual({
    concept_id: "conditional_denominator",
    round_id: "pr_1",
    action: "delayed",
    material_id: "cm_1",
  });

  await disputeProbabilityPilot("course-1", {
    conceptId: "conditional_denominator",
    roundId: "pr_1",
    itemId: "c1-g1-followup",
    attemptId: "pa_2",
  });
  [url, init] = fixture.fetch.mock.calls.at(-1)!;
  expect(String(url)).toContain("/dispute");
  expect(JSON.parse(init.body)).toEqual({
    concept_id: "conditional_denominator",
    round_id: "pr_1",
    item_id: "c1-g1-followup",
    attempt_id: "pa_2",
    note: "",
  });

  await resolveProbabilityPilotDispute("course-1", {
    conceptId: "conditional_denominator",
    roundId: "pr_1",
    itemId: "c1-g1-followup",
    attemptId: "pa_2",
    action: "revoke",
  });
  [url, init] = fixture.fetch.mock.calls.at(-1)!;
  expect(String(url)).toContain("/dispute/resolve");
  expect(JSON.parse(init.body)).toMatchObject({ action: "revoke", attempt_id: "pa_2" });

  await clearProbabilityPilot("course-1", { confirm: true });
  [url, init] = fixture.fetch.mock.calls.at(-1)!;
  expect(String(url)).toContain("/clear");
  expect(JSON.parse(init.body)).toEqual({ confirm: true });

  await clearProbabilityPilot("course-1", { conceptId: "conditional_denominator", confirm: true });
  [url, init] = fixture.fetch.mock.calls.at(-1)!;
  expect(JSON.parse(init.body)).toEqual({
    concept_id: "conditional_denominator",
    confirm: true,
  });
});

it("sends drafts with keepalive so pagehide can flush the latest input", async () => {
  fixture.fetch.mockResolvedValue(
    ok({ saved: true, round_id: "pr_1", item_id: "c1-g1-first", draft: "10/16" }),
  );
  const receipt = await saveProbabilityPilotDraft("course-1", {
    conceptId: "conditional_denominator",
    roundId: "pr_1",
    itemId: "c1-g1-first",
    draft: "10/16",
  });
  expect(receipt.saved).toBe(true);
  const [url, init] = fixture.fetch.mock.calls[0];
  expect(String(url)).toContain("/draft");
  expect(init.keepalive).toBe(true);
  expect(init.method).toBe("POST");
  expect(JSON.parse(init.body)).toEqual({
    concept_id: "conditional_denominator",
    round_id: "pr_1",
    item_id: "c1-g1-first",
    draft: "10/16",
  });
});

it("turns structured and string error details into ApiError with codes and lock metadata", async () => {
  fixture.fetch.mockResolvedValueOnce(
    failed(409, {
      detail: {
        code: "delayed_locked",
        unlock_at: "2026-12-16T10:00:00Z",
        remaining_seconds: 3600,
      },
    }),
  );
  const locked = await getProbabilityPilotStatus("course-1").catch((error) => error);
  expect(locked).toBeInstanceOf(ApiError);
  expect(locked).toMatchObject({
    code: "delayed_locked",
    status: 409,
    retryable: false,
    details: { code: "delayed_locked", unlock_at: "2026-12-16T10:00:00Z", remaining_seconds: 3600 },
  });
  expect(pilotDelayedLock(locked)).toEqual({
    unlock_at: "2026-12-16T10:00:00Z",
    remaining_seconds: 3600,
  });

  fixture.fetch.mockResolvedValueOnce(failed(404, { detail: "probability_pilot_disabled" }));
  const disabled = await getProbabilityPilotStatus("course-1").catch((error) => error);
  expect(disabled).toBeInstanceOf(ApiError);
  expect(disabled).toMatchObject({ code: "probability_pilot_disabled", status: 404 });
  expect(disabled.details).toBeUndefined();
  expect(pilotDelayedLock(disabled)).toBeNull();
  expect(pilotDelayedLock(new Error("delayed_locked"))).toBeNull();

  fixture.fetch.mockResolvedValueOnce(failed(503, { detail: { code: "busy" } }));
  const busy = await getProbabilityPilotStatus("course-1").catch((error) => error);
  expect(busy).toMatchObject({ code: "busy", retryable: true, status: 503 });
});

it("rejects a non-JSON-success body as an invalid response", async () => {
  fixture.fetch.mockResolvedValueOnce(ok(null));
  const error = await getProbabilityPilotStatus("course-1").catch((reason) => reason);
  expect(error).toBeInstanceOf(ApiError);
  expect(error).toMatchObject({ code: "invalid_response", retryable: true });
});

it("reports delayed lock details for missing fields as nulls and works with ApiError-compatible shapes", () => {
  expect(
    pilotDelayedLock(
      new ApiError({
        code: "delayed_locked",
        message: "delayed_locked",
        retryable: false,
        scope: "network",
        status: 409,
        details: {},
      }),
    ),
  ).toEqual({ unlock_at: null, remaining_seconds: null });
});
