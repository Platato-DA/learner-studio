import { createServer } from "node:http";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { beforeEach, expect, it, vi } from "vitest";
import StudyPageWorkspace, { latestStudyPage } from "@/features/learner-studio/StudyPageWorkspace";
import { updateRecoveryPrincipal } from "@/lib/recovery-principal";
import type { StudyPage } from "@/lib/studio-study-api";

const test = vi.hoisted(() => ({
  query: new URLSearchParams(), open: vi.fn(), create: vi.fn(), generate: vi.fn(),
  cancel: vi.fn(), answer: vi.fn(), save: vi.fn(), replace: vi.fn(),
}));
vi.mock("@/lib/studio-setup-api", async original => ({
  ...await original<typeof import("@/lib/studio-setup-api")>(),
  getModelSetup: async () => ({ status: "verified" }),
}));
vi.mock("next/navigation", () => ({ useSearchParams: () => test.query, useRouter: () => ({ replace: test.replace }) }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key, i18n: { language: "en" } }) }));
vi.mock("@/components/common/MarkdownRenderer", () => ({ default: ({ content }: { content: string }) => <p>{content}</p> }));
vi.mock("@/features/learner-studio/StudyDoubtStatus", () => ({
  StudyDoubtStatus: ({ courseId, doubtId, workspace }: { courseId: string; doubtId: string; workspace: string }) =>
    <span>{`${courseId}/${doubtId}/${workspace}`}</span>,
}));
vi.mock("@/lib/studio-study-api", async (original) => ({
  ...await original<typeof import("@/lib/studio-study-api")>(),
  getStudyPage: test.open, createStudyPage: test.create, generateStudyPageSection: test.generate,
  cancelStudyPageSection: test.cancel, answerStudyPageQuestion: test.answer, saveStudyPage: test.save,
}));

const pending = () => ({ status: "pending" as const, attempt: 0 });
function page(overrides: Partial<StudyPage> = {}): StudyPage {
  return {
    id: "lesson-1", session_id: "session-1", course_id: "probability", revision: 1,
    title: "Conditional probability", source: { kind: "doubt", doubt_id: "doubt-1" },
    knowledge_basis: "grounded", estimated_model_calls: 4,
    blocks: { explanation: pending(), sources: pending(), example: pending(), self_test: pending(), recall: pending() },
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  test.query = new URLSearchParams("course=probability&doubt=doubt-1&dt_workspace=study");
  updateRecoveryPrincipal({ enabled: false, authenticated: false });
});

it("opens from a scoped doubt and serially requests all five blocks only after the click", async () => {
  const initial = page();
  test.create.mockResolvedValue(initial);
  test.generate.mockResolvedValue(initial);
  render(<StudyPageWorkspace />);

  expect(screen.getByText(/Up to 4 model requests/i)).toBeVisible();
  expect(test.create).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Generate study page" }));
  await waitFor(() => expect(test.generate).toHaveBeenCalledTimes(5));
  expect(test.create).toHaveBeenCalledWith(expect.objectContaining({
    course_id: "probability", source: { kind: "doubt", doubt_id: "doubt-1" }, language: "en",
  }), "study");
  expect(test.generate).toHaveBeenCalledWith("lesson-1", "sources", 0, "study");
  expect(test.replace).toHaveBeenCalledWith("/studio/study?course=probability&lesson=lesson-1&doubt=doubt-1&dt_workspace=study");
});

it("keeps at most one block generation in flight", async () => {
  const initial = page();
  test.create.mockResolvedValue(initial);
  const finishes: ((value: StudyPage) => void)[] = [];
  let active = 0;
  let maxActive = 0;
  test.generate.mockImplementation(() => new Promise<StudyPage>(resolve => {
    active += 1;
    maxActive = Math.max(maxActive, active);
    finishes.push(value => { active -= 1; resolve(value); });
  }));
  render(<StudyPageWorkspace />);

  fireEvent.click(screen.getByRole("button", { name: "Generate study page" }));
  await waitFor(() => expect(test.generate).toHaveBeenCalledTimes(1));
  expect(test.generate).toHaveBeenLastCalledWith("lesson-1", "explanation", 0, "study");
  expect(active).toBe(1);
  expect(screen.getAllByText("Queued; waiting for the previous section").length).toBeGreaterThan(0);

  finishes[0](initial);
  await waitFor(() => expect(test.generate).toHaveBeenCalledTimes(2));
  expect(test.generate).toHaveBeenLastCalledWith("lesson-1", "sources", 0, "study");
  expect(active).toBe(1);
  expect(maxActive).toBe(1);
});

it("cancels one queued block without cancelling the serial queue", async () => {
  const initial = page();
  test.create.mockResolvedValue(initial);
  const finishes: ((value: StudyPage) => void)[] = [];
  test.generate.mockImplementation(() => new Promise<StudyPage>(resolve => {
    finishes.push(resolve);
  }));
  render(<StudyPageWorkspace />);

  fireEvent.click(screen.getByRole("button", { name: "Generate study page" }));
  await waitFor(() => expect(test.generate).toHaveBeenCalledTimes(1));
  fireEvent.click(screen.getAllByRole("button", { name: "Cancel" })[1]);

  expect(await screen.findByText(/Generation cancelled\. No new section content was written/)).toBeVisible();
  finishes[0](initial);
  await waitFor(() => expect(test.generate).toHaveBeenCalledTimes(2));
  expect(test.generate).toHaveBeenLastCalledWith("lesson-1", "example", 0, "study");
  expect(test.cancel).not.toHaveBeenCalled();
});

it("waits for the active provider exchange after a single-block cancellation", async () => {
  const initial = page();
  const cancelled = page({ revision: 2, blocks: {
    ...initial.blocks,
    explanation: { status: "failed", attempt: 1, error: "study_block_cancelled" },
  } });
  const late = page({ revision: 99, blocks: {
    ...initial.blocks,
    explanation: { status: "ready", attempt: 1, content: { text: "Late explanation" } },
  } });
  const timeline: string[] = [];
  let release!: () => void;
  const firstCall = new Promise<void>(resolve => { release = resolve; });
  const provider = createServer(async (request, response) => {
    const section = request.url?.slice(1);
    timeline.push(`start:${section}`);
    if (section === "explanation") await firstCall;
    timeline.push(`end:${section}`);
    response.setHeader("Content-Type", "application/json");
    response.end(JSON.stringify(section === "explanation" ? late : cancelled));
  });
  await new Promise<void>(resolve => provider.listen(0, "127.0.0.1", resolve));
  try {
    const address = provider.address();
    if (!address || typeof address === "string") throw new Error("Loopback port unavailable");
    test.create.mockResolvedValue(initial);
    test.cancel.mockResolvedValue(cancelled);
    test.generate.mockImplementation(async (_id, section, _attempt, _workspace, signal?: AbortSignal) => {
      const response = await fetch(`http://127.0.0.1:${address.port}/${section}`, { signal });
      return response.json();
    });
    render(<StudyPageWorkspace />);

    fireEvent.click(screen.getByRole("button", { name: "Generate study page" }));
    await waitFor(() => expect(timeline).toEqual(["start:explanation"]));
    fireEvent.click(screen.getAllByRole("button", { name: "Cancel" })[0]);
    await waitFor(() => expect(test.cancel).toHaveBeenCalledExactlyOnceWith("lesson-1", "explanation", null, "study"));
    expect(await screen.findByText(/Generation cancelled\. No new section content was written/)).toBeVisible();
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 40)); });
    expect(timeline).toEqual(["start:explanation"]);
    expect(test.generate).toHaveBeenCalledTimes(1);

    release();
    await waitFor(() => expect(timeline).toEqual(
      ["explanation", "sources", "example", "self_test", "recall"].flatMap(section => [`start:${section}`, `end:${section}`])
    ));
    expect(screen.queryByText("Late explanation")).not.toBeInTheDocument();
    expect(screen.getByText(/Generation cancelled\. No new section content was written/)).toBeVisible();
  } finally {
    release();
    provider.closeAllConnections();
    await new Promise<void>((resolve, reject) => provider.close(error => error ? reject(error) : resolve()));
  }
});

it("keeps completed blocks visible on other failures, hides each answer, and writes only on confirmation", async () => {
  test.query.set("lesson", "lesson-1");
  const completed = page({ revision: 4, blocks: {
    ...page().blocks,
    explanation: { status: "ready", attempt: 1, content: { text: "Filter the eligible outcomes." } },
    example: { status: "failed", attempt: 1, error: "study_block_timeout" },
    self_test: { status: "ready", attempt: 1, content: { questions: [{ id: "q1", prompt: "What changes after conditioning?" }] } },
  } });
  test.open.mockResolvedValue(completed);
  test.generate.mockResolvedValue(completed);
  test.answer.mockResolvedValue({ item_id: "q1", expected: "The set of eligible outcomes.", correct: true, feedback: "See page 2." });
  test.save.mockResolvedValue({ ...completed, revision: 5, notebook_record_id: "note-1" });
  render(<StudyPageWorkspace />);

  expect(await screen.findByText("Filter the eligible outcomes.")).toBeVisible();
  expect(screen.getByText("probability/doubt-1/study")).toBeVisible();
  expect(screen.getByText("The model took too long. You can retry this section on its own.")).toBeVisible();
  expect(screen.queryByText("The set of eligible outcomes.")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(test.generate).toHaveBeenCalledExactlyOnceWith("lesson-1", "example", 1, "study"));

  fireEvent.change(screen.getByRole("textbox", { name: "Your answer" }), { target: { value: "The eligible outcomes" } });
  fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));
  expect(await screen.findByText("The set of eligible outcomes.")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Save as a note" }));
  expect(test.save).not.toHaveBeenCalled();
  fireEvent.click(within(screen.getByRole("alertdialog", { name: "Save study note" })).getByRole("button", { name: "Confirm" }));
  await waitFor(() => expect(test.save).toHaveBeenCalledExactlyOnceWith("lesson-1", "note", "study"));
});

it("drops older responses from parallel section requests", () => {
  const latest = page({ revision: 13 });
  expect(latestStudyPage(latest, page({ revision: 12 }))).toBe(latest);
});

it.each([
  ["/chat/session-1?scope=course%3Aprobability&answer=3&dt_workspace=other", "/chat/session-1?scope=course%3Aprobability&answer=3&dt_workspace=study"],
  ["/studio?conversation=session-1&scope=course%3Aprobability&answer=3", "/studio?conversation=session-1&scope=course%3Aprobability&answer=3&dt_workspace=study"],
  ["//external.example/chat/session-1?answer=3", "/courses/probability?dt_workspace=study"],
  ["/studio?answer=3", "/courses/probability?dt_workspace=study"],
  [null, "/courses/probability?dt_workspace=study"],
])("returns to a validated origin in the reading page workspace (%s)", (returnTo, href) => {
  test.query.delete("doubt");
  if (returnTo) test.query.set("return", returnTo);
  render(<StudyPageWorkspace />);
  expect(screen.getByRole("link", { name: "Back to study space" })).toHaveAttribute("href", href);
});

it("shows tri-state feedback, keeps the retry form, and stops at the shared limit", async () => {
  test.query.set("lesson", "lesson-1");
  const completed = page({ revision: 4, blocks: {
    ...page().blocks,
    self_test: { status: "ready", attempt: 1, content: { questions: [{ id: "q1", prompt: "What ordering is required?" }] } },
  } });
  test.open.mockResolvedValue(completed);
  test.answer
    .mockResolvedValueOnce({
      item_id: "q1", expected: "sorted array", feedback: "Some key points are present; check or add: array.",
      correct: false, result: "partial", attempt_count: 1, max_attempts: 3, attempts_remaining: 2, can_retry: true,
    })
    .mockResolvedValueOnce({
      item_id: "q1", expected: "sorted array", feedback: "The key points are missing.",
      correct: false, result: "wrong", attempt_count: 3, max_attempts: 3, attempts_remaining: 0, can_retry: false,
    });
  render(<StudyPageWorkspace />);

  expect(await screen.findByText("What ordering is required?")).toBeVisible();
  expect(screen.getByText("Up to 3 submissions")).toBeVisible();
  fireEvent.change(screen.getByRole("textbox", { name: "Your answer" }), { target: { value: "sorted" } });
  fireEvent.click(screen.getByRole("button", { name: "Submit answer" }));

  expect(await screen.findByText("Partially correct")).toBeVisible();
  expect(screen.getByText(/check or add: array/)).toBeVisible();
  expect(screen.getByText("2 of 3 attempts left")).toBeVisible();
  expect(screen.getByRole("textbox", { name: "Your answer" })).toBeVisible();

  fireEvent.change(screen.getByRole("textbox", { name: "Your answer" }), { target: { value: "not sure" } });
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Answer needs work")).toBeVisible();
  expect(screen.getByText("Submission limit reached (3)")).toBeVisible();
  expect(screen.queryByRole("textbox", { name: "Your answer" })).toBeNull();
});

it("translates block failure codes into student-facing causes, clues, and actions", async () => {
  test.query.set("lesson", "lesson-1");
  const citation = { point_id: "kp_1", material_id: "cm_1", page: 7, filename: "lesson.pdf", page_kind: "page", version: "v1", quote: "quoted source" };
  const completed = page({ revision: 4, blocks: {
    ...page().blocks,
    sources: { status: "ready", attempt: 1, content: { citations: [citation] } },
    explanation: { status: "failed", attempt: 1, error: "study_block_model_failed" },
    example: { status: "failed", attempt: 1, error: "study_block_source_required" },
    self_test: { status: "failed", attempt: 2, error: "study_block_invalid_response", error_detail: {
      code: "study_block_invalid_response", repair_attempted: true, fields: ["items.0.expected:missing"], retryable: true,
    } },
    recall: { status: "failed", attempt: 1, error: "study_block_unverified", error_detail: {
      code: "study_block_unverified", reasons: ["uncited_claim"], paragraphs: [{ index: 2, reason: "uncited_claim" }], retryable: true,
    } },
  } });
  test.open.mockResolvedValue(completed);
  render(<StudyPageWorkspace />);

  expect(await screen.findByText(/did not respond successfully/)).toBeVisible();
  expect(screen.getAllByRole("link", { name: "Check or change model" })[0]).toHaveAttribute("href", "/settings/llm?dt_workspace=study");
  expect(screen.getByText(/response format was invalid/i)).toBeVisible();
  expect(screen.getByText(/Field clues: Question 1 expected answer \(items\.0\.expected:missing\)/)).toBeVisible();
  expect(screen.getByText(/One automatic repair was requested/)).toBeVisible();
  expect(screen.getByText(/did not pass source verification/)).toBeVisible();
  expect(screen.getByText(/Paragraph clues: Paragraph 2 missing a source citation.*uncited_claim/)).toBeVisible();
  expect(screen.getAllByRole("button", { name: "Retry" })).toHaveLength(3);
  expect(screen.getByRole("link", { name: "Return and choose again" })).toHaveAttribute("href", "/studio?doubt=doubt-1&dt_workspace=study#studio-doubts");
  const source = screen.getByRole("link", { name: "Open cited source" });
  expect(source).toHaveAttribute("href", expect.stringContaining("#page=7"));
});

it("reports a model permission failure as an account limit without a change-model link", async () => {
  test.query.set("lesson", "lesson-1");
  test.open.mockResolvedValue(page({ revision: 2, blocks: {
    ...page().blocks,
    explanation: { status: "failed", attempt: 1, error: "study_block_model_forbidden" },
  } }));
  render(<StudyPageWorkspace />);
  expect(
    await screen.findByText(/This is an account permission limit, not a missing key/)
  ).toBeVisible();
  expect(screen.queryByRole("link", { name: "Check or change model" })).not.toBeInTheDocument();
});
