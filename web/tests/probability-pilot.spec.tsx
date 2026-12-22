import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError } from "@/shared/api/errors";
import { ProbabilityPilot } from "@/features/learner-studio/ProbabilityPilot";
import type {
  PilotActive,
  PilotAttempt,
  PilotCitation,
  PilotConceptSummary,
  PilotDelayedInfo,
  PilotExplanation,
  PilotItem,
  PilotPayload,
} from "@/lib/probability-pilot-api";
import { mockMaterialPdf } from "./setup/material-pdf";

const fixture = vi.hoisted(() => ({
  getProbabilityPilotStatus: vi.fn(),
  startProbabilityPilot: vi.fn(),
  submitProbabilityPilotAnswer: vi.fn(),
  revealProbabilityPilot: vi.fn(),
  saveProbabilityPilotDraft: vi.fn(),
  advanceProbabilityPilot: vi.fn(),
  disputeProbabilityPilot: vi.fn(),
  resolveProbabilityPilotDispute: vi.fn(),
  clearProbabilityPilot: vi.fn(),
  readPointEvidence: vi.fn(),
  getMaterialPage: vi.fn(),
  language: "en",
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, unknown>) =>
      Object.entries(values ?? {}).reduce(
        (text, [name, value]) => text.replaceAll(`{{${name}}}`, String(value)),
        key,
      ),
    i18n: { language: fixture.language, resolvedLanguage: fixture.language },
  }),
}));

vi.mock("@/lib/probability-pilot-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/probability-pilot-api")>();
  return {
    ...actual,
    getProbabilityPilotStatus: fixture.getProbabilityPilotStatus,
    startProbabilityPilot: fixture.startProbabilityPilot,
    submitProbabilityPilotAnswer: fixture.submitProbabilityPilotAnswer,
    revealProbabilityPilot: fixture.revealProbabilityPilot,
    saveProbabilityPilotDraft: fixture.saveProbabilityPilotDraft,
    advanceProbabilityPilot: fixture.advanceProbabilityPilot,
    disputeProbabilityPilot: fixture.disputeProbabilityPilot,
    resolveProbabilityPilotDispute: fixture.resolveProbabilityPilotDispute,
    clearProbabilityPilot: fixture.clearProbabilityPilot,
  };
});

vi.mock("@/lib/course-materials-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/course-materials-api")>();
  return {
    ...actual,
    readPointEvidence: fixture.readPointEvidence,
    getMaterialPage: fixture.getMaterialPage,
  };
});

const QUOTE = "「条件概率」把样本空间缩小到满足已知条件的结果。";
const STAGE_NOTE_FOLLOWUP = "先别急着下结论：确认题目给的条件范围。";
const EXPLANATION_TEXT = "已知是社团成员，候选范围只剩 16 人；其中 10 人也打球，所以 10/16 = 5/8。";
const CHOICE_FEEDBACK_A = "10/40 是把全班当作候选范围；先确认题目给的条件是什么。";

function citation(overrides: Partial<PilotCitation> = {}): PilotCitation {
  return {
    status: "verified",
    reason: null,
    scope: "example",
    token: "10/16",
    material_id: "cm_1",
    version: "v1",
    filename: "probability.pdf",
    page: 4,
    page_kind: "page",
    quote: QUOTE,
    point_id: "kp_cond",
    title: "条件概率",
    ...overrides,
  };
}

function diagnosticItem(overrides: Partial<PilotItem> = {}): PilotItem {
  return {
    id: "c1-g1-first",
    kind: "choice",
    role: "diagnostic",
    stem: "40 人中 16 人参加社团，10 人既参加社团又打球。从社团成员中随机选一人，打球概率是多少？",
    choices: [
      { label: "A", text: "10/40 = 1/4" },
      { label: "B", text: "10/16 = 5/8" },
      { label: "C", text: "6/16 = 3/8" },
      { label: "D", text: "16/40 = 2/5" },
    ],
    allows_uncertain: true,
    hint: null,
    answer_revealed: false,
    answer: null,
    answer_text: null,
    explanation: null,
    ...overrides,
  };
}

function followupItem(overrides: Partial<PilotItem> = {}): PilotItem {
  return {
    id: "c1-g1-followup",
    kind: "choice",
    role: "followup",
    stem: "这次从全班抽，还是从社团成员里抽？",
    choices: [
      { label: "A", text: "从全班 40 人中抽" },
      { label: "B", text: "从社团成员 16 人中抽" },
    ],
    allows_uncertain: true,
    hint: null,
    answer_revealed: false,
    answer: null,
    answer_text: null,
    ...overrides,
  };
}

function newItem(overrides: Partial<PilotItem> = {}): PilotItem {
  return {
    id: "c1-g1-new",
    kind: "choice",
    role: "new",
    stem: "50 份作业中 20 份用英文写，12 份获优秀，其中 8 份既获优秀又用英文写。已知某份作业获优秀，它用英文写的概率是多少？",
    choices: [
      { label: "A", text: "8/20 = 2/5" },
      { label: "B", text: "8/12 = 2/3" },
      { label: "C", text: "12/50 = 6/25" },
      { label: "D", text: "8/50 = 4/25" },
    ],
    allows_uncertain: true,
    hint: null,
    answer_revealed: false,
    answer: null,
    answer_text: null,
    explanation: null,
    ...overrides,
  };
}

function delayedItem(overrides: Partial<PilotItem> = {}): PilotItem {
  return {
    id: "c1-g1-delayed",
    kind: "choice",
    role: "delayed",
    stem: "表格：某班 60 名学生中，参加社团的 24 人（其中打球 15 人、不打球 9 人）……已知随机选到的学生打球，他参加社团的概率是多少？",
    choices: [
      { label: "A", text: "15/24 = 5/8" },
      { label: "B", text: "15/60 = 1/4" },
      { label: "C", text: "24/60 = 2/5" },
      { label: "D", text: "9/24 = 3/8" },
    ],
    allows_uncertain: true,
    hint: null,
    answer_revealed: false,
    answer: null,
    answer_text: null,
    explanation: null,
    ...overrides,
  };
}

function delayedInfo(overrides: Partial<PilotDelayedInfo> = {}): PilotDelayedInfo {
  return {
    eligible: false,
    first_independent_at: null,
    unlock_at: null,
    remaining_seconds: 86400,
    passed: false,
    ...overrides,
  };
}

function concept(cid: string, overrides: Partial<PilotConceptSummary> = {}): PilotConceptSummary {
  const conditional = cid === "conditional_denominator";
  return {
    concept_id: cid,
    title_zh: conditional ? "条件概率：分母由已知条件决定" : "独立与互斥不是一回事",
    title_en: conditional ? "Conditional probability: the condition sets the denominator" : "Independence is not mutual exclusivity",
    summary_zh: conditional ? "已知某条件发生时，候选范围缩小到条件内的结果；分母不是无条件总数。" : "独立看 P(A∩B)=P(A)P(B)；互斥看 P(A∩B)=0。",
    summary_en: conditional ? "Once a condition holds, the candidates shrink to the outcomes inside it; the denominator is not the unconditional total." : "Independence compares P(A∩B) with P(A)P(B); mutual exclusivity is P(A∩B)=0.",
    has_active: false,
    active_stage: null,
    latest_status: null,
    statuses: [],
    independent_complete: false,
    first_independent_at: null,
    delayed: delayedInfo(),
    manual: false,
    ...overrides,
  };
}

function payload(overrides: Partial<PilotPayload> = {}): PilotPayload {
  return {
    enabled: true,
    course_id: "course-1",
    course_name: "示例 · 概率论入门",
    concept_id: "conditional_denominator",
    mode: "sample",
    available: true,
    reason: null,
    material: {
      id: "cm_1",
      filename: "probability.pdf",
      version: "v1",
      page_count: 4,
      page_kind: "page",
      status: "ready",
    },
    concepts: [concept("conditional_denominator"), concept("independence_mutually_exclusive")],
    active: null,
    delayed: delayedInfo(),
    history: [],
    dispute_available: false,
    delayed_seconds: 86400,
    ...overrides,
  };
}

function active(overrides: Partial<PilotActive> = {}): PilotActive {
  return {
    round_id: "pr_1",
    concept_id: "conditional_denominator",
    group_id: "c1-g1",
    stage: "diagnostic",
    role: "diagnostic",
    item: diagnosticItem(),
    can_answer: true,
    draft: "",
    hint_mode: null,
    hint: null,
    material_id: "cm_1",
    material_version: "v1",
    stale: false,
    stale_reason: null,
    citation: citation(),
    feedback: null,
    explanation: null,
    stage_note: "",
    open_disputes: [],
    used_items: ["c1-g1-first"],
    actions: [],
    ...overrides,
  };
}

function attempt(overrides: Partial<PilotAttempt> = {}): PilotAttempt {
  return {
    attempt_id: "pa_1",
    round_id: "pr_1",
    concept_id: "conditional_denominator",
    group_id: "c1-g1",
    item_id: "c1-g1-first",
    role: "diagnostic",
    stage_before: "diagnostic",
    answer: "A",
    answer_text: "10/40 = 1/4",
    verdict: "incorrect",
    correct: false,
    assisted: false,
    assistance: null,
    status: "not_scored",
    recorded_at: "2026-12-15T10:00:00Z",
    grading_basis: "正确选项 B：10/16 = 5/8",
    choice_feedback: CHOICE_FEEDBACK_A,
    disputed: false,
    dispute_resolution: null,
    dispute_note: "",
    revoked: false,
    scoring_paused: false,
    replayed: false,
    answer_withheld: false,
    citation: citation(),
    expected_answer: "B",
    expected_answer_text: "10/16 = 5/8",
    explanation: EXPLANATION_TEXT,
    ...overrides,
  };
}

function explanation(overrides: Partial<PilotExplanation> = {}): PilotExplanation {
  return {
    attempt_id: "pa_1",
    cause: "concept",
    cause_label: "概念误解",
    stage_note: "",
    expected_answer: "B",
    expected_answer_text: "10/16 = 5/8",
    grading_basis: "正确选项 B：10/16 = 5/8",
    explanation: EXPLANATION_TEXT,
    choice_feedback: "",
    citation: citation(),
    dispute_available: true,
    ...overrides,
  };
}

function activePayload(activeOverrides: Partial<PilotActive> = {}, payloadOverrides: Partial<PilotPayload> = {}): PilotPayload {
  const nextActive = active(activeOverrides);
  const nextConcepts = nextActive
    ? [
        concept(nextActive.concept_id, { has_active: true, active_stage: nextActive.stage }),
        concept(nextActive.concept_id === "conditional_denominator" ? "independence_mutually_exclusive" : "conditional_denominator"),
      ]
    : undefined;
  return payload({
    active: nextActive,
    ...(nextConcepts ? { concepts: nextConcepts } : {}),
    ...payloadOverrides,
  });
}

function renderPilot(props: Partial<Parameters<typeof ProbabilityPilot>[0]> = {}) {
  return render(
    <ProbabilityPilot
      courseId="course-1"
      subjectFamily="stem"
      courseName="概率论基础"
      workspace="ws-1"
      {...props}
    />,
  );
}

function evidenceFor(citationValue: PilotCitation = citation()) {
  return {
    point_id: citationValue.point_id ?? "kp_cond",
    title: citationValue.title ?? "条件概率",
    material_id: citationValue.material_id ?? "cm_1",
    filename: citationValue.filename ?? "probability.pdf",
    version: citationValue.version ?? "v1",
    status: "confirmed",
    page: citationValue.page ?? 4,
    quote: citationValue.quote ?? QUOTE,
    evidence: [],
    reason: "ok",
    stale: false,
  };
}

function pageFor(citationValue: PilotCitation = citation(), version = "v1") {
  return {
    version,
    page: {
      number: citationValue.page ?? 4,
      status: "available",
      reason: "",
      text: `条件概率讲义\n${citationValue.quote ?? QUOTE}\n已知条件决定分母。`,
      visual_text: "",
      visual_read: false,
      images: 0,
      ocr: false,
      characters: 120,
    },
  };
}

beforeEach(() => {
  fixture.language = "en";
  for (const spy of Object.values(fixture)) {
    if (typeof spy === "function" && "mockReset" in spy) spy.mockReset();
  }
  fixture.saveProbabilityPilotDraft.mockResolvedValue({
    saved: true,
    round_id: "pr_1",
    item_id: "c1-g1-first",
    draft: "",
  });
  fixture.readPointEvidence.mockResolvedValue(evidenceFor());
  fixture.getMaterialPage.mockResolvedValue(pageFor());
});

it("opens the sample entry, labels it as no-model fixed teaching, and hides answers before submission", async () => {
  const user = userEvent.setup();
  fixture.getProbabilityPilotStatus.mockResolvedValue(payload());
  renderPilot();

  expect(await screen.findByText("Probability · local pilot")).toBeVisible();
  expect(screen.getByText("Original example · no model · fixed teaching branch")).toBeVisible();
  const back = screen.getByRole("link", { name: "Back to free exploration" });
  expect(back).toHaveAttribute("href", expect.stringContaining("/studio"));
  expect(screen.getByRole("group", { name: "Choose a probability concept" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Start a demo round" })).toBeVisible();
  expect(screen.queryByText(/Answer shown/)).toBeNull();

  fixture.startProbabilityPilot.mockResolvedValue(activePayload({ stage: "diagnostic" }));
  await user.click(screen.getByRole("button", { name: "Start a demo round" }));

  expect(await screen.findByText(/40 人中 16 人参加社团/)).toBeVisible();
  expect(fixture.startProbabilityPilot).toHaveBeenCalledWith("course-1", {
    conceptId: "conditional_denominator",
    materialId: "cm_1",
    version: "v1",
    newRound: true,
  });
  expect(screen.getByRole("radio", { name: /10\/40 = 1\/4/ })).toBeVisible();
  expect(screen.getByRole("button", { name: "Submit answer" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Not sure" })).toBeEnabled();
  expect(screen.queryByText(/Answer shown/)).toBeNull();
  expect(screen.queryByText(/Fixed teaching note/)).toBeNull();
  expect(screen.queryByText(new RegExp(EXPLANATION_TEXT))).toBeNull();
});

it("does not conclude a concept error on a wrong diagnostic, then explains a follow-up and opens the real original page", async () => {
  const user = userEvent.setup();
  fixture.getProbabilityPilotStatus.mockResolvedValue(activePayload({ stage: "diagnostic" }));
  fixture.submitProbabilityPilotAnswer.mockResolvedValueOnce(
    activePayload(
      {
        stage: "followup",
        role: "followup",
        item: followupItem(),
        stage_note: STAGE_NOTE_FOLLOWUP,
        feedback: attempt({
          answer_withheld: true,
          expected_answer: undefined,
          expected_answer_text: undefined,
          explanation: undefined,
        }),
      },
      { history: [attempt({ answer_withheld: true })] },
    ),
  );
  renderPilot();

  await screen.findByText(/40 人中 16 人参加社团/);
  await user.click(screen.getByRole("radio", { name: /10\/40 = 1\/4/ }));
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  expect(await screen.findByText("这次从全班抽，还是从社团成员里抽？")).toBeVisible();
  expect(screen.getByText("Hold off on a conclusion: confirm which group the question gives as the condition.")).toBeVisible();
  expect(screen.getByText(CHOICE_FEEDBACK_A)).toBeVisible();
  expect(screen.queryByText(/Concept misunderstanding|Review the concept|[Ll]ast time the denominator/)).toBeNull();
  expect(screen.queryByText(/Correct answer:/)).toBeNull();
  expect(fixture.submitProbabilityPilotAnswer).toHaveBeenLastCalledWith("course-1", {
    conceptId: "conditional_denominator",
    roundId: "pr_1",
    itemId: "c1-g1-first",
    attemptId: expect.any(String),
    answer: "A",
    materialId: "cm_1",
    version: "v1",
  });

  const followupAttempt = attempt({
    attempt_id: "pa_2",
    item_id: "c1-g1-followup",
    role: "followup",
    stage_before: "followup",
    answer: "B",
    answer_text: "从社团成员 16 人中抽",
    verdict: "correct",
    correct: true,
    choice_feedback: "",
  });
  const explained = explanation({ attempt_id: "pa_2" });
  const explainedAttempt = attempt({
    ...followupAttempt,
    explanation: EXPLANATION_TEXT,
    expected_answer: "B",
    expected_answer_text: "10/16 = 5/8",
  });
  fixture.submitProbabilityPilotAnswer.mockResolvedValueOnce(
    activePayload(
      {
        stage: "explain",
        role: "followup",
        item: null,
        can_answer: false,
        actions: ["explain_done"],
        feedback: explainedAttempt,
        explanation: explained,
      },
      { history: [attempt({ answer_withheld: true }), explainedAttempt] },
    ),
  );

  await user.click(screen.getByRole("radio", { name: /从社团成员 16 人中抽/ }));
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  expect(await screen.findByText("Fixed teaching note (not model-generated)")).toBeVisible();
  expect(screen.getByText("Focus: Review the concept")).toBeVisible();
  expect(screen.getByText(/Correct answer:/)).toBeVisible();
  expect(screen.getAllByText(EXPLANATION_TEXT).length).toBeGreaterThan(0);
  const viewOriginal = screen.getByRole("button", { name: "View original page" });
  const source = screen.getByText("Worked example in the handout");
  expect(source).toBeVisible();
  expect(within(source).getByText("probability.pdf")).toBeVisible();
  expect(within(source).getByText("Page 4")).toBeVisible();

  mockMaterialPdf();
  await user.click(viewOriginal);
  expect(fixture.readPointEvidence).toHaveBeenCalledWith("course-1", "kp_cond", { version: "v1" });
  expect(await screen.findByRole("dialog", { name: "Original page" })).toBeVisible();
  expect(fixture.getMaterialPage).toHaveBeenCalledWith("course-1", "cm_1", 4);
  await user.keyboard("{Escape}");
  await waitFor(() => expect(viewOriginal).toHaveFocus());

  const disputedAttempt = attempt({
    ...explainedAttempt,
    disputed: true,
    scoring_paused: true,
    status: "disputed",
    dispute_note: "",
  });
  fixture.disputeProbabilityPilot.mockResolvedValueOnce(
    activePayload(
      {
        stage: "explain",
        role: "followup",
        item: null,
        can_answer: false,
        actions: ["explain_done"],
        feedback: disputedAttempt,
        explanation: explained,
        open_disputes: [disputedAttempt],
      },
      { history: [attempt({ answer_withheld: true }), disputedAttempt] },
    ),
  );
  await user.click(screen.getByRole("button", { name: "I disagree" }));
  expect(fixture.disputeProbabilityPilot).toHaveBeenCalledWith("course-1", {
    conceptId: "conditional_denominator",
    roundId: "pr_1",
    itemId: "c1-g1-followup",
    attemptId: "pa_2",
  });
  expect((await screen.findAllByText("Disputed · scoring paused")).length).toBeGreaterThan(0);
  expect(screen.getAllByText(/Grading basis: 正确选项 B/).length).toBeGreaterThan(0);

  const revokedAttempt = attempt({
    ...followupAttempt,
    revoked: true,
    dispute_resolution: "revoke",
  });
  fixture.resolveProbabilityPilotDispute.mockResolvedValueOnce(
    activePayload(
      {
        stage: "followup",
        role: "followup",
        item: followupItem(),
        can_answer: true,
        stage_note: "已撤销该次判断，可以重新作答。",
        feedback: revokedAttempt,
        open_disputes: [],
      },
      { history: [attempt({ answer_withheld: true }), revokedAttempt] },
    ),
  );
  await user.click(screen.getByRole("button", { name: "Revoke and answer again" }));
  expect(fixture.resolveProbabilityPilotDispute).toHaveBeenCalledWith("course-1", {
    conceptId: "conditional_denominator",
    roundId: "pr_1",
    itemId: "c1-g1-followup",
    attemptId: "pa_2",
    action: "revoke",
  });
  expect((await screen.findAllByText("That verdict was revoked; you can answer again.")).length).toBeGreaterThan(0);
  expect(screen.getByText("这次从全班抽，还是从社团成员里抽？")).toBeVisible();
  expect(screen.getByRole("radio", { name: /从社团成员 16 人中抽/ })).toBeEnabled();
});

it("reveals hints and answers before submission, marks assisted completion, and distinguishes unverified uncertainty", async () => {
  const user = userEvent.setup();
  fixture.getProbabilityPilotStatus.mockResolvedValue(
    activePayload({ stage: "new", role: "new", item: newItem() }),
  );
  fixture.revealProbabilityPilot
    .mockResolvedValueOnce(
      activePayload({
        stage: "new",
        role: "new",
        item: newItem({ hint: "先圈出「已知……」里的那一组，它才是分母。" }),
        hint_mode: "hint",
        hint: "先圈出「已知……」里的那一组，它才是分母。",
      }),
    )
    .mockResolvedValueOnce(
      activePayload({
        stage: "new",
        role: "new",
        item: newItem({
          hint: "先圈出「已知……」里的那一组，它才是分母。",
          answer_revealed: true,
          answer: "B",
          answer_text: "8/12 = 2/3",
          explanation: "已知获优秀，候选人是 12 份优秀作业；其中 8 份用英文写，所以 8/12 = 2/3。",
        }),
        hint_mode: "answer",
        hint: "先圈出「已知……」里的那一组，它才是分母。",
      }),
    );
  renderPilot();

  await screen.findByText(/50 份作业中 20 份用英文写/);
  await user.click(screen.getByRole("button", { name: "View hint" }));
  expect(await screen.findByText("先圈出「已知……」里的那一组，它才是分母。")).toBeVisible();
  expect(screen.getByText(/Hint viewed. Nothing has been submitted. This question cannot count as independent/)).toBeVisible();
  expect(screen.queryByText(/Answer shown/)).toBeNull();

  await user.click(screen.getByRole("button", { name: "Show answer" }));
  expect(await screen.findByText("Answer shown")).toBeVisible();
  expect(screen.getByText("Unverified (not submitted yet)")).toBeVisible();
  expect(screen.getByText("B · 8/12 = 2/3")).toBeVisible();
  expect(fixture.revealProbabilityPilot).toHaveBeenNthCalledWith(1, "course-1", expect.objectContaining({ mode: "hint" }));
  expect(fixture.revealProbabilityPilot).toHaveBeenNthCalledWith(2, "course-1", expect.objectContaining({ mode: "answer" }));

  const assisted = attempt({
    attempt_id: "pa_new",
    item_id: "c1-g1-new",
    role: "new",
    stage_before: "new",
    answer: "B",
    answer_text: "8/12 = 2/3",
    verdict: "correct",
    correct: true,
    assisted: true,
    assistance: "answer",
    status: "assisted_complete",
    choice_feedback: "",
    explanation: "已知获优秀，候选人是 12 份优秀作业；其中 8 份用英文写，所以 8/12 = 2/3。",
    expected_answer: "B",
    expected_answer_text: "8/12 = 2/3",
  });
  fixture.submitProbabilityPilotAnswer.mockResolvedValueOnce(
    activePayload(
      {
        stage: "done",
        role: "new",
        item: null,
        can_answer: false,
        actions: ["retry_new", "next_round"],
        feedback: assisted,
        explanation: explanation({
          attempt_id: "pa_new",
          cause: "assistance",
          cause_label: "使用了提示或答案",
          explanation: "已知获优秀，候选人是 12 份优秀作业；其中 8 份用英文写，所以 8/12 = 2/3。",
          expected_answer_text: "8/12 = 2/3",
        }),
      },
      { history: [assisted] },
    ),
  );
  await user.click(screen.getByRole("radio", { name: /8\/12 = 2\/3/ }));
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  expect((await screen.findAllByText("Completed with hint or answer")).length).toBeGreaterThan(0);
  expect(screen.getByText(/Submitted after viewing the answer: completed with help, not independent/)).toBeVisible();
  expect(screen.queryByText("Independent this time")).toBeNull();
  expect(screen.getByRole("button", { name: "Try another independent question" })).toBeVisible();
});

it("shows uncertainty as unverified without a mastery claim", async () => {
  const user = userEvent.setup();
  fixture.getProbabilityPilotStatus.mockResolvedValue(activePayload({ stage: "diagnostic" }));
  const uncertain = attempt({
    attempt_id: "pa_u",
    answer: "uncertain",
    answer_text: "不确定",
    verdict: "unverified",
    correct: false,
    choice_feedback: "",
  });
  fixture.submitProbabilityPilotAnswer.mockResolvedValueOnce(
    activePayload(
      {
        stage: "explain",
        item: null,
        can_answer: false,
        actions: ["explain_done"],
        feedback: uncertain,
        explanation: explanation({
          attempt_id: "pa_u",
          cause: "unverified",
          cause_label: "未确定",
          explanation: "先看关键点，再独立试一道新题。",
        }),
      },
      { history: [uncertain] },
    ),
  );
  renderPilot();

  await screen.findByText(/40 人中 16 人参加社团/);
  await user.click(screen.getByRole("button", { name: "Not sure" }));
  expect(fixture.submitProbabilityPilotAnswer).toHaveBeenCalledWith(
    "course-1",
    expect.objectContaining({ answer: "uncertain", itemId: "c1-g1-first" }),
  );
  expect(await screen.findByText("Marked uncertain")).toBeVisible();
  expect(screen.getAllByText("Unverified").length).toBeGreaterThan(0);
  expect(screen.getByText("Focus: Not sure yet")).toBeVisible();
  expect(document.body.textContent ?? "").not.toMatch(/mastery|mastered|掌握/);
});

it("records an independent new success and waits 24 hours before counting the delayed retest", async () => {
  const user = userEvent.setup();
  fixture.getProbabilityPilotStatus.mockResolvedValue(
    activePayload({ stage: "new", role: "new", item: newItem() }),
  );
  const independent = attempt({
    attempt_id: "pa_ind",
    item_id: "c1-g1-new",
    role: "new",
    stage_before: "new",
    answer: "B",
    answer_text: "8/12 = 2/3",
    verdict: "correct",
    correct: true,
    status: "independent_complete",
    choice_feedback: "",
    explanation: "已知获优秀，候选人是 12 份优秀作业；其中 8 份用英文写，所以 8/12 = 2/3。",
    expected_answer: "B",
    expected_answer_text: "8/12 = 2/3",
  });
  const waitingDelayed = delayedInfo({
    eligible: false,
    first_independent_at: "2026-12-15T10:00:00Z",
    unlock_at: "2026-12-16T10:00:00Z",
    remaining_seconds: 86400,
    passed: false,
  });
  fixture.submitProbabilityPilotAnswer.mockResolvedValueOnce(
    activePayload(
      {
        stage: "waiting_delayed",
        role: "new",
        item: null,
        can_answer: false,
        actions: ["next_round"],
        stage_note: "你已独立做对一道新题。下次再试一次。",
        feedback: independent,
        explanation: null,
      },
      {
        history: [independent],
        delayed: waitingDelayed,
        concepts: [
          concept("conditional_denominator", {
            has_active: true,
            active_stage: "waiting_delayed",
            independent_complete: true,
            first_independent_at: "2026-12-15T10:00:00Z",
            delayed: waitingDelayed,
          }),
          concept("independence_mutually_exclusive"),
        ],
      },
    ),
  );
  renderPilot();

  await screen.findByText(/50 份作业中 20 份用英文写/);
  await user.click(screen.getByRole("radio", { name: /8\/12 = 2\/3/ }));
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  expect((await screen.findAllByText("Independent this time")).length).toBeGreaterThan(0);
  expect(screen.queryByText("Completed with hint or answer")).toBeNull();
  expect(screen.getByText(/Next-day re-check unlocks at/)).toBeVisible();
  expect(document.querySelector("time[datetime='2026-12-16T10:00:00Z']")).not.toBeNull();
  expect(screen.queryByRole("button", { name: "Start next-day re-check" })).toBeNull();
  expect(screen.getByRole("button", { name: "Try another set" })).toBeVisible();
  expect(document.body.textContent ?? "").not.toMatch(/%|mastery/i);
});

it("unlocks the delayed retest from server time and records retained next-day completion", async () => {
  const user = userEvent.setup();
  const unlocked = delayedInfo({
    eligible: true,
    first_independent_at: "2026-12-14T10:00:00Z",
    unlock_at: "2026-12-15T10:00:00Z",
    remaining_seconds: 0,
    passed: false,
  });
  fixture.getProbabilityPilotStatus.mockResolvedValue(
    activePayload(
      {
        stage: "waiting_delayed",
        role: "new",
        item: null,
        can_answer: false,
        actions: ["delayed", "next_round"],
        stage_note: "你已独立做对一道新题。下次再试一次。",
        feedback: attempt({
          attempt_id: "pa_ind",
          item_id: "c1-g1-new",
          role: "new",
          stage_before: "new",
          verdict: "correct",
          correct: true,
          answer: "B",
          answer_text: "8/12 = 2/3",
          status: "independent_complete",
          choice_feedback: "",
          explanation: undefined,
        }),
      },
      {
        delayed: unlocked,
        concepts: [
          concept("conditional_denominator", {
            has_active: true,
            active_stage: "waiting_delayed",
            independent_complete: true,
            first_independent_at: "2026-12-14T10:00:00Z",
            delayed: unlocked,
          }),
          concept("independence_mutually_exclusive"),
        ],
      },
    ),
  );
  fixture.advanceProbabilityPilot.mockResolvedValueOnce(
    activePayload({
      stage: "delayed",
      role: "delayed",
      item: delayedItem(),
      can_answer: true,
      actions: [],
    }),
  );
  renderPilot();

  expect(await screen.findByText(/24 hours have passed; the next-day re-check is ready/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Start next-day re-check" }));
  expect(fixture.advanceProbabilityPilot).toHaveBeenCalledWith("course-1", {
    conceptId: "conditional_denominator",
    roundId: "pr_1",
    action: "delayed",
    materialId: "cm_1",
    version: "v1",
  });
  expect(await screen.findByText(/已知随机选到的学生打球，他参加社团的概率是多少/)).toBeVisible();

  const retained = attempt({
    attempt_id: "pa_delayed",
    item_id: "c1-g1-delayed",
    role: "delayed",
    stage_before: "delayed",
    answer: "A",
    answer_text: "15/24 = 5/8",
    verdict: "correct",
    correct: true,
    status: "delayed_retained",
    choice_feedback: "",
    explanation: "已知选到的学生打球：共 24 人；其中参加社团的 15 人，所以 15/24 = 5/8。",
    expected_answer: "A",
    expected_answer_text: "15/24 = 5/8",
  });
  fixture.submitProbabilityPilotAnswer.mockResolvedValueOnce(
    activePayload(
      {
        stage: "done",
        role: "delayed",
        item: null,
        can_answer: false,
        actions: ["retry_new", "next_round"],
        feedback: retained,
        explanation: explanation({
          attempt_id: "pa_delayed",
          cause: null,
          cause_label: null,
          expected_answer: "A",
          expected_answer_text: "15/24 = 5/8",
          explanation: "已知选到的学生打球：共 24 人；其中参加社团的 15 人，所以 15/24 = 5/8。",
        }),
      },
      {
        history: [retained],
        delayed: { ...unlocked, passed: true },
      },
    ),
  );
  await user.click(screen.getByRole("radio", { name: /15\/24 = 5\/8/ }));
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  expect((await screen.findAllByText("Retained on next-day re-check")).length).toBeGreaterThan(0);
  expect(screen.getByText(/Fixed teaching note/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Try another independent question" })).toBeVisible();
});

it("restores and saves drafts on the local workspace and never lets a late save overwrite newer typing", async () => {
  const user = userEvent.setup();
  fixture.getProbabilityPilotStatus.mockResolvedValue(activePayload({ draft: "10/40" }));
  let resolveSave!: (value: { saved: boolean; round_id: string; item_id: string; draft: string }) => void;
  fixture.saveProbabilityPilotDraft.mockReturnValueOnce(new Promise((resolve) => { resolveSave = resolve; }));
  const { unmount } = renderPilot();

  const draftBox = await screen.findByLabelText(/Calculation or scratchpad/);
  await waitFor(() => expect(draftBox).toHaveValue("10/40"));
  await user.clear(draftBox);
  await user.type(draftBox, "10/16");
  await user.tab();
  await waitFor(() => expect(fixture.saveProbabilityPilotDraft).toHaveBeenCalledWith("course-1", {
    conceptId: "conditional_denominator",
    roundId: "pr_1",
    itemId: "c1-g1-first",
    draft: "10/16",
  }));

  await user.click(draftBox);
  await user.type(draftBox, " + 1");
  expect(draftBox).toHaveValue("10/16 + 1");
  await act(async () => {
    resolveSave({ saved: true, round_id: "pr_1", item_id: "c1-g1-first", draft: "10/16" });
  });
  expect(draftBox).toHaveValue("10/16 + 1");
  expect(draftBox).toHaveFocus();
  expect(screen.queryByText("Draft saved")).toBeNull();

  fixture.saveProbabilityPilotDraft.mockResolvedValue({
    saved: true,
    round_id: "pr_1",
    item_id: "c1-g1-first",
    draft: "10/16 + 1",
  });
  await waitFor(() => expect(screen.getByText("Draft saved")).toBeVisible());
  await user.click(screen.getByRole("button", { name: "Exit for now" }));
  expect(await screen.findByRole("button", { name: "Continue where you left off" })).toBeVisible();

  unmount();
  fixture.getProbabilityPilotStatus.mockResolvedValue(activePayload({ draft: "10/16 + 1" }));
  renderPilot();
  const reloadedDraft = await screen.findByLabelText(/Calculation or scratchpad/);
  await waitFor(() => expect(reloadedDraft).toHaveValue("10/16 + 1"));
});

it("opens a current example in one step, uses English content and skips without recording an answer", async () => {
  const user = userEvent.setup();
  const item = diagnosticItem({
    stem_en: "Choose a club member uniformly. What is the probability they play ball?",
    choices: diagnosticItem().choices.map((option) => ({ ...option, text_en: "Ratio " + option.text })),
  });
  fixture.getProbabilityPilotStatus.mockResolvedValue(payload({ relevant: true }));
  fixture.startProbabilityPilot.mockResolvedValue(activePayload({
    item, draft_revision: 0, presentation_id: "first-open",
  }));
  fixture.advanceProbabilityPilot.mockResolvedValue(activePayload({
    stage: "new", item: newItem({ stem_en: "How many papers qualify?" }), presentation_id: "after-skip",
  }));
  renderPilot({ materialId: "cm_1", materialVersion: "v1" });
  expect(await screen.findByText(/Choose a club member uniformly/)).toBeVisible();
  expect(screen.getByRole("radio", { name: /Ratio 10\/16/ })).toBeVisible();
  expect(screen.queryByText(/40 人中 16 人/)).toBeNull();
  expect(screen.getByRole("button", { name: "Explain now and show answer" })).toBeEnabled();
  expect(fixture.startProbabilityPilot).toHaveBeenCalledExactlyOnceWith("course-1", {
    conceptId: "conditional_denominator", materialId: "cm_1", version: "v1", newRound: false,
  });
  await user.click(screen.getByRole("button", { name: "Skip without recording an answer" }));
  expect(await screen.findByText("How many papers qualify?")).toBeVisible();
  expect(fixture.advanceProbabilityPilot).toHaveBeenCalledWith("course-1", expect.objectContaining({
    presentationId: "first-open", action: "skip",
  }));
  expect(fixture.submitProbabilityPilotAnswer).not.toHaveBeenCalled();
  expect(fixture.revealProbabilityPilot).not.toHaveBeenCalled();
});

it("awaits the radio-only receipt before submitting that exact option and revision", async () => {
  const user = userEvent.setup();
  const saved = Promise.withResolvers<unknown>();
  const item = diagnosticItem({
    choices: diagnosticItem().choices.map((choice, index) => ({ ...choice, id: "pick-" + (3 - index) })),
  });
  fixture.getProbabilityPilotStatus.mockResolvedValue(activePayload({
    item, presentation_id: "present-2", selected_choice: "A", draft_revision: 7, draft: "10/16",
  }));
  fixture.saveProbabilityPilotDraft.mockReturnValue(saved.promise);
  fixture.submitProbabilityPilotAnswer.mockResolvedValue(activePayload({
    stage: "new", item: newItem(), presentation_id: "present-3", draft_revision: 0,
  }));
  renderPilot();
  expect(await screen.findByRole("radio", { name: /10\/40/ })).toBeChecked();
  await user.click(screen.getByRole("radio", { name: /10\/16/ }));
  await user.click(screen.getByRole("button", { name: "Submit answer" }));
  expect(fixture.submitProbabilityPilotAnswer).not.toHaveBeenCalled();
  expect(fixture.saveProbabilityPilotDraft).toHaveBeenCalledExactlyOnceWith("course-1", expect.objectContaining({
    itemId: item.id, materialId: "cm_1", version: "v1", presentationId: "present-2",
    draft: "10/16", selectedChoice: "B", baseRevision: 7, sequence: 1, writerId: expect.any(String),
  }));
  const input = fixture.saveProbabilityPilotDraft.mock.calls[0][1];
  await act(async () => saved.resolve({
    saved: true, draft_revision: 8, draft: input.draft, selected_choice: input.selectedChoice,
    item_id: input.itemId, round_id: input.roundId, presentation_id: input.presentationId,
    sequence: input.sequence, writer_id: input.writerId,
  }));
  expect(fixture.submitProbabilityPilotAnswer).toHaveBeenCalledExactlyOnceWith("course-1", expect.objectContaining({
    answer: "B", optionId: "pick-2", draftRevision: 8, presentationId: "present-2", itemId: item.id,
  }));
  expect(await screen.findByText(/50 份作业中/)).toBeVisible();
  expect(screen.getByLabelText(/Calculation or scratchpad/)).toHaveValue("");
  expect(screen.queryByRole("radio", { checked: true })).toBeNull();
});

it("centres offscreen feedback inside the course without scrolling the page or navigation", async () => {
  const user = userEvent.setup();
  fixture.getProbabilityPilotStatus.mockResolvedValue(activePayload({ selected_choice: "A" }));
  fixture.submitProbabilityPilotAnswer.mockResolvedValue(activePayload({
    stage: "explain_review", item: null, can_answer: false,
    feedback: attempt({ role: "new", status: "needs_review" }),
  }));

  const { container } = render(
    <main className="dt-page-surface">
      <ProbabilityPilot courseId="course-1" subjectFamily="stem" courseName="概率论基础" />
    </main>,
  );
  const scroller = container.querySelector<HTMLElement>("main")!;
  scroller.scrollTop = 610;
  const rect = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    if (this === scroller) return new DOMRect(0, 60, 375, 680);
    if (this.matches('[role="status"][tabindex="-1"]')) return new DOMRect(32, -85, 312, 98);
    return new DOMRect();
  });
  try {
    const submit = await screen.findByRole("button", { name: "Submit answer" });
    submit.focus();
    await user.keyboard("{Enter}");
    expect((await screen.findByText("Not this one yet")).closest('[role="status"]')).toHaveFocus();
    expect(scroller.scrollTop).toBe(174);
    expect(document.documentElement.scrollTop).toBe(0);
    expect(document.body.scrollTop).toBe(0);
  } finally {
    rect.mockRestore();
  }
});

it("keeps a failed radio edit on pagehide, retries online and rejects a wrong receipt", async () => {
  const user = userEvent.setup();
  fixture.getProbabilityPilotStatus.mockResolvedValue(activePayload({
    presentation_id: "lost-receipt", draft_revision: 4, selected_choice: "D", draft: "kept",
  }));
  fixture.saveProbabilityPilotDraft.mockRejectedValueOnce(new Error("offline"))
    .mockImplementationOnce(async (_course, input) => ({
      saved: true, draft_revision: 5, draft: input.draft, selected_choice: "D",
      item_id: input.itemId, round_id: input.roundId, presentation_id: input.presentationId,
      sequence: input.sequence, writer_id: input.writerId,
    }));
  renderPilot();
  await user.click(await screen.findByRole("radio", { name: /10\/16/ }));
  await act(async () => { window.dispatchEvent(new Event("pagehide")); });
  expect(await screen.findByRole("button", { name: "Retry saving draft" })).toBeEnabled();
  expect(screen.getByRole("radio", { name: /10\/16/ })).toBeChecked();
  await act(async () => { window.dispatchEvent(new Event("online")); });
  expect(await screen.findByText(/This question changed elsewhere/)).toBeVisible();
  expect(fixture.saveProbabilityPilotDraft.mock.calls[1]).toEqual(fixture.saveProbabilityPilotDraft.mock.calls[0]);
  expect(screen.queryByText("Draft saved")).toBeNull();
  expect(screen.getByRole("button", { name: "Submit answer" })).toBeDisabled();
  expect(fixture.submitProbabilityPilotAnswer).not.toHaveBeenCalled();
  fixture.getProbabilityPilotStatus.mockResolvedValue(activePayload({
    presentation_id: "lost-receipt", draft_revision: 6, selected_choice: "A", draft: "authoritative",
  }));
  await user.click(screen.getByRole("button", { name: "Load latest work" }));
  expect(await screen.findByDisplayValue("authoritative")).toBeVisible();
  expect(screen.getByRole("radio", { name: /10\/40/ })).toBeChecked();
});

it("drops a delayed status response for a handout that is no longer mounted", async () => {
  const delayed = Promise.withResolvers<PilotPayload>();
  fixture.getProbabilityPilotStatus.mockReturnValueOnce(delayed.promise)
    .mockResolvedValue(activePayload({ draft: "second file", material_id: "cm_2" }, {
      mode: "material", material: { ...payload().material!, id: "cm_2", filename: "second.pdf" },
    }));
  const { unmount } = renderPilot({ materialId: "cm_1", materialVersion: "v1" });
  unmount();
  renderPilot({ materialId: "cm_2", materialVersion: "v1" });
  expect(await screen.findByDisplayValue("second file")).toBeVisible();
  await act(async () => delayed.resolve(activePayload({ draft: "wrong file" })));
  expect(screen.getByLabelText(/Calculation or scratchpad/)).toHaveValue("second file");
  expect(screen.queryByDisplayValue("wrong file")).toBeNull();
  expect(fixture.startProbabilityPilot).not.toHaveBeenCalled();
});

it("keeps stale-version quotes out of current evidence and preserves records after source deletion", async () => {
  const user = userEvent.setup();
  const staleCitation = citation({
    status: "stale",
    reason: "material_version_changed",
    quote: null,
    page: null,
    version: "v2",
    previous_version: "v1",
    token: null,
  });
  fixture.getProbabilityPilotStatus.mockResolvedValueOnce(
    activePayload(
      {
        stage: "explain",
        item: null,
        can_answer: false,
        stale: true,
        stale_reason: "material_changed",
        citation: staleCitation,
        actions: [],
        materials: undefined,
        feedback: null,
        explanation: null,
      } as Partial<PilotActive>,
      {
        mode: "material",
        material: { id: "cm_1", filename: "probability.pdf", version: "v2", page_count: 4, page_kind: "page", status: "ready" },
        history: [attempt({ status: "needs_review", explanation: EXPLANATION_TEXT })],
      },
    ),
  );
  fixture.startProbabilityPilot.mockResolvedValueOnce(
    activePayload(
      {
        stage: "diagnostic",
        material_version: "v2",
        citation: citation({ version: "v2" }),
      },
      {
        mode: "material",
        material: { id: "cm_1", filename: "probability.pdf", version: "v2", page_count: 4, page_kind: "page", status: "ready" },
      },
    ),
  );
  const first = renderPilot();
  expect(await screen.findByText(/handout version changed; this saved position cites an older version/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Start again on the current version" }));
  expect(fixture.startProbabilityPilot).toHaveBeenCalledWith("course-1", {
    conceptId: "conditional_denominator",
    materialId: "cm_1",
    version: "v2",
    previousRoundId: "pr_1",
    newRound: true,
  });
  expect(await screen.findByText(/40 人中 16 人参加社团/)).toBeVisible();
  expect(screen.queryByText("View original page")).toBeNull();
  first.unmount();

  fixture.getProbabilityPilotStatus.mockResolvedValueOnce(
    payload({
      mode: "material",
      available: true,
      material: null,
      active: active({
        stage: "explain",
        item: null,
        can_answer: false,
        stale: true,
        stale_reason: "source_deleted",
        citation: { status: "unavailable", reason: "source_deleted", quote: null, page: null },
        actions: [],
        feedback: null,
        explanation: null,
      }),
      history: [attempt({ status: "needs_review" })],
    }),
  );
  renderPilot();
  expect(await screen.findByText(/original handout was deleted, so old quotes cannot be used/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Start again on the current version" })).toBeNull();
  await user.click(screen.getByText(/Practice records \(1\)/));
  expect(screen.getByText("Needs another look")).toBeVisible();
});

it("refreshes citation state when course materials announce a replacement or removal", async () => {
  const staleCitation = citation({
    status: "stale",
    reason: "material_version_changed",
    quote: null,
    page: null,
    version: "v2",
    previous_version: "v1",
    token: null,
  });
  fixture.getProbabilityPilotStatus
    .mockResolvedValueOnce(
      activePayload(
        {
          stage: "explain",
          item: null,
          can_answer: false,
          actions: ["retry_new"],
          feedback: attempt(),
          explanation: explanation(),
          citation: citation(),
        },
        { mode: "material" },
      ),
    )
    .mockResolvedValueOnce(
      activePayload(
        {
          stage: "explain",
          item: null,
          can_answer: false,
          stale: true,
          stale_reason: "material_changed",
          citation: staleCitation,
          actions: [],
          feedback: null,
          explanation: null,
        },
        {
          mode: "material",
          material: { id: "cm_1", filename: "probability.pdf", version: "v2", page_count: 4, page_kind: "page", status: "ready" },
          history: [attempt({ status: "needs_review" })],
        },
      ),
    );
  renderPilot();

  await screen.findByText("View original page");
  await act(async () => {
    window.dispatchEvent(new Event("learner-studio:course-materials-changed"));
  });

  expect(await screen.findByText(/handout version changed; this saved position cites an older version/)).toBeVisible();
  expect(fixture.getProbabilityPilotStatus).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("button", { name: "View original page" })).toBeNull();
});

it("shows material mode without model calls and states when no evidence is found", async () => {
  const user = userEvent.setup();
  const cited = citation({
    status: "unavailable",
    reason: "no_evidence",
    point_id: null,
    page: null,
    quote: null,
    token: null,
  });
  const wrongNew = attempt({
    attempt_id: "pa_no",
    item_id: "c1-g1-new",
    role: "new",
    stage_before: "new",
    answer: "A",
    answer_text: "8/20 = 2/5",
    status: "needs_review",
    answer_withheld: false,
  });
  fixture.getProbabilityPilotStatus.mockResolvedValue(
    payload({
      mode: "material",
      material: { id: "cm_1", filename: "my_probability.pdf", version: "v1", page_count: 2, page_kind: "page", status: "ready" },
      active: active({
        stage: "explain_review",
        role: "new",
        item: null,
        can_answer: false,
        actions: ["retry_new"],
        feedback: wrongNew,
        explanation: explanation({ attempt_id: "pa_no", citation: cited }),
      }),
      history: [wrongNew],
    }),
  );
  renderPilot();

  expect(await screen.findByText("My material · local handout · deterministic grading (no cloud model)")).toBeVisible();
  expect(screen.queryByText(/Original example/)).toBeNull();
  expect(screen.queryByRole("link", { name: "Back to free exploration" })).toBeNull();
  expect(screen.getByText("Fixed teaching note (not model-generated)")).toBeVisible();
  expect(screen.getByText(/No matching passage was found in the current handout/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "View original page" })).toBeNull();
  expect(screen.getByRole("button", { name: "Try another independent question" })).toBeVisible();
});

it("opens a page-level verified quote through the real material page API", async () => {
  const user = userEvent.setup();
  mockMaterialPdf();
  const pageCitation = citation({
    point_id: null,
    page: 4,
    filename: "probability.pdf",
  });
  fixture.getProbabilityPilotStatus.mockResolvedValue(
    activePayload({
      stage: "explain",
      item: null,
      can_answer: false,
      actions: ["explain_done"],
      feedback: attempt({ status: "needs_review" }),
      explanation: explanation({ citation: pageCitation }),
    }),
  );
  fixture.getMaterialPage.mockResolvedValueOnce(pageFor(pageCitation));
  renderPilot();

  await screen.findByText(/Fixed teaching note/);
  await user.click(screen.getByRole("button", { name: "View original page" }));
  expect(fixture.getMaterialPage).toHaveBeenCalledWith("course-1", "cm_1", 4);
  expect(await screen.findByRole("dialog", { name: "View original page" })).toBeVisible();
  expect(screen.getByText(QUOTE)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Extracted text" }));
  expect(await screen.findByTestId("pilot-page-text")).toHaveTextContent("已知条件决定分母");
});

it("labels every attempt status strictly and never prints a mastery percentage", async () => {
  fixture.language = "en";
  const rows = [
    attempt({ attempt_id: "r1", status: "unverified", verdict: "unverified", role: "new", item_id: "n1" }),
    attempt({ attempt_id: "r2", status: "assisted_complete", assisted: true, assistance: "hint", role: "new", item_id: "n2" }),
    attempt({ attempt_id: "r3", status: "independent_complete", verdict: "correct", correct: true, role: "new", item_id: "n3" }),
    attempt({ attempt_id: "r4", status: "delayed_retained", verdict: "correct", correct: true, role: "delayed", item_id: "d1" }),
    attempt({ attempt_id: "r5", status: "needs_review", role: "new", item_id: "n4" }),
    attempt({ attempt_id: "r6", status: "disputed", disputed: true, role: "new", item_id: "n5" }),
    attempt({ attempt_id: "r7", status: "revoked", revoked: true, dispute_resolution: "revoke", role: "new", item_id: "n6" }),
    attempt({ attempt_id: "r8", status: "not_scored", role: "diagnostic", item_id: "d0" }),
  ];
  fixture.getProbabilityPilotStatus.mockResolvedValue(payload({ history: rows }));
  renderPilot();

  await screen.findByText("Probability · local pilot");
  await userEvent.setup().click(screen.getByText(/Practice records \(8\)/));
  for (const label of [
    "Unverified",
    "Completed with hint or answer",
    "Independent this time",
    "Retained on next-day re-check",
    "Needs another look",
    "Disputed · scoring paused",
    "Revoked",
    "Not scored",
  ]) {
    expect(screen.getAllByText(label).length).toBeGreaterThan(0);
  }
  expect(document.body.textContent ?? "").not.toMatch(/%|mastery/i);
});

it("renders Chinese interface copy when the locale is Chinese", async () => {
  fixture.language = "zh";
  fixture.getProbabilityPilotStatus.mockResolvedValue(payload());
  renderPilot();
  expect(await screen.findByText("概率论 · 本地试点")).toBeVisible();
  expect(screen.getByText("原创示例 · 无需模型 · 固定教学分支")).toBeVisible();
  expect(screen.getByRole("button", { name: "开始一轮示范" })).toBeVisible();
  expect(screen.getByRole("link", { name: "返回自由探索" })).toBeVisible();
});

it("clears records only after confirmation and refreshes the empty state", async () => {
  const user = userEvent.setup();
  const wrong = attempt({ status: "needs_review" });
  fixture.getProbabilityPilotStatus
    .mockResolvedValueOnce(activePayload({ stage: "explain_review", item: null, can_answer: false, actions: ["retry_new"], feedback: wrong, explanation: explanation() }, { history: [wrong] }))
    .mockResolvedValueOnce(payload());
  fixture.clearProbabilityPilot.mockResolvedValueOnce({
    cleared: true,
    course_id: "course-1",
    concepts: ["conditional_denominator", "independence_mutually_exclusive"],
    round_ids: ["pr_1"],
  });
  renderPilot();

  await screen.findByText(/Fixed teaching note/);
  await user.click(screen.getByRole("button", { name: "Clear records" }));
  const dialog = await screen.findByRole("alertdialog");
  expect(within(dialog).getByText(/cannot be restored/)).toBeVisible();
  await user.click(within(dialog).getByRole("radio", { name: "All probability concepts in this course" }));
  await user.click(within(dialog).getByRole("button", { name: "Clear" }));

  expect(fixture.clearProbabilityPilot).toHaveBeenCalledWith("course-1", { confirm: true });
  expect(await screen.findByText("Saved probability practice records were cleared.")).toBeVisible();
  expect(await screen.findByRole("button", { name: "Start a demo round" })).toBeVisible();
  expect(fixture.getProbabilityPilotStatus).toHaveBeenCalledTimes(2);
});

it("keeps the cleared confirmation visible when the last record was the only remaining pilot content", async () => {
  const user = userEvent.setup();
  const wrong = attempt({ status: "needs_review" });
  fixture.getProbabilityPilotStatus
    .mockResolvedValueOnce(payload({ mode: "material", available: false, material: null, active: null, history: [wrong] }))
    .mockResolvedValueOnce(payload({ mode: "material", available: false, material: null, active: null, history: [] }));
  fixture.clearProbabilityPilot.mockResolvedValueOnce({
    cleared: true,
    course_id: "course-1",
    concepts: ["conditional_denominator"],
    round_ids: ["pr_1"],
  });
  renderPilot();

  await screen.findByText("Probability · local pilot");
  await user.click(screen.getByRole("button", { name: "Clear records" }));
  const dialog = await screen.findByRole("alertdialog");
  await user.click(within(dialog).getByRole("button", { name: "Clear" }));

  expect(await screen.findByText("Saved probability practice records were cleared.")).toBeVisible();
  expect(screen.getByText("No readable handout is ready, so a new practice cannot start; existing records are kept.")).toBeVisible();
});

it("hides the pilot on humanities spaces and when the feature route is disabled", async () => {
  fixture.getProbabilityPilotStatus.mockResolvedValue(payload());
  const hiddenSpace = renderPilot({ subjectFamily: "humanities" });
  expect(screen.queryByText("Probability · local pilot")).toBeNull();
  expect(fixture.getProbabilityPilotStatus).not.toHaveBeenCalled();
  hiddenSpace.unmount();

  fixture.getProbabilityPilotStatus.mockRejectedValueOnce(new ApiError({
    code: "probability_pilot_disabled", status: 404, message: "disabled", retryable: false, scope: "network",
  }));
  renderPilot();
  await waitFor(() => expect(fixture.getProbabilityPilotStatus).toHaveBeenCalledTimes(1));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  expect(screen.queryByText("Probability · local pilot")).toBeNull();
});

it("keeps a retired draft readable without inviting a submission against the replacement", async () => {
  fixture.language = "en";
  fixture.getProbabilityPilotStatus.mockResolvedValue(activePayload({
    stale: true,
    stale_reason: "question_changed",
    item: null,
    can_answer: false,
    draft: "my old calculation 12/18",
  }));
  renderPilot();
  expect(await screen.findByText("my old calculation 12/18")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Submit answer" })).toBeNull();
  expect(screen.getByRole("button", { name: "Start again on the current version" })).toBeVisible();
});

it("shows the next-day re-check unlock time only to the minute, without seconds or microseconds", async () => {
  const lock = delayedInfo({
    eligible: false,
    first_independent_at: "2026-12-15T10:00:00.886320Z",
    unlock_at: "2026-12-16T10:00:00.886320Z",
    remaining_seconds: 86400,
    passed: false,
  });
  fixture.getProbabilityPilotStatus.mockResolvedValue(
    activePayload(
      {
        stage: "waiting_delayed",
        role: "new",
        item: null,
        can_answer: false,
        actions: ["next_round"],
        feedback: attempt({
          attempt_id: "pa_ind",
          role: "new",
          stage_before: "new",
          verdict: "correct",
          correct: true,
          status: "independent_complete",
          explanation: undefined,
        }),
      },
      {
        delayed: lock,
        concepts: [
          concept("conditional_denominator", {
            has_active: true,
            active_stage: "waiting_delayed",
            first_independent_at: "2026-12-15T10:00:00.886320Z",
            delayed: lock,
          }),
          concept("independence_mutually_exclusive"),
        ],
      },
    ),
  );
  renderPilot();

  const time = await waitFor(() => {
    const element = document.querySelector("time[datetime='2026-12-16T10:00:00.886320Z']");
    if (!element) throw new Error("delayed unlock time not rendered yet");
    return element;
  });
  expect(time.textContent).toMatch(/\d{1,2}:\d{2}/);
  expect(time.textContent).not.toMatch(/:\d{2}:\d{2}|\.\d{3,}/);
  expect(document.body.textContent).not.toContain(".886320");
});

it("does not fetch or render for a non-probability course while the probability example still mounts", async () => {
  fixture.getProbabilityPilotStatus.mockResolvedValue(payload());
  const contract = renderPilot({
    courseName: "Contract Law Foundations",
    materialFilename: "contract-law.pdf",
  });
  expect(screen.queryByText("Probability · local pilot")).toBeNull();
  expect(fixture.getProbabilityPilotStatus).not.toHaveBeenCalled();
  contract.unmount();

  renderPilot({
    courseName: "示例 · 概率论入门 / Introduction to Probability",
    materialFilename: "sample-introduction-to-probability.pdf",
  });
  expect(await screen.findByText("Probability · local pilot")).toBeVisible();
  expect(fixture.getProbabilityPilotStatus).toHaveBeenCalledTimes(1);
});

it("hides the pilot when the server marks the course as not eligible", async () => {
  fixture.getProbabilityPilotStatus.mockRejectedValueOnce(
    new ApiError({
      code: "probability_pilot_not_eligible",
      status: 404,
      message: "not eligible",
      retryable: false,
      scope: "network",
    }),
  );
  renderPilot({ courseName: "示例 · 概率论入门 / Introduction to Probability" });
  await waitFor(() => expect(fixture.getProbabilityPilotStatus).toHaveBeenCalledTimes(1));
  expect(screen.queryByText("Probability · local pilot")).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
});

it.each([
  ["Low Probability", "lecture.pdf"],
  ["课程", "non-probability-handout.pdf"],
  ["课程", "不是概率论.pdf"],
  ["课程", "improbability.pdf"],
  ["课程", "中奖概率分析.pdf"],
  ["非概率论", "probability-handout.pdf"],
  ["不含概率论", "lecture.pdf"],
  ["不涉及概率论", "lecture.pdf"],
  ["无关概率论", "lecture.pdf"],
  ["Not a probability course", "lecture.pdf"],
  ["Nonprobability Theory", "lecture.pdf"],
  ["", ""],
])("does not request a pilot for %s / %s", (courseName, materialFilename) => {
  renderPilot({ courseName, materialFilename });
  expect(fixture.getProbabilityPilotStatus).not.toHaveBeenCalled();
  expect(screen.queryByText("Probability · local pilot")).toBeNull();
});

it.each([
  ["概率论基础", "lecture.pdf", false],
  ["Probability Theory", "lecture.pdf", false],
  ["Introduction to Probability", "lecture.pdf", false],
  ["课程", "概率论 第1讲.pdf", false],
  ["课程", "probability-handout.pdf", false],
  ["改名后的示例", "lecture.pdf", true],
])("mounts an eligible pilot for %s / %s", async (courseName, materialFilename, registeredSample) => {
  fixture.getProbabilityPilotStatus.mockResolvedValue(payload());
  renderPilot({ courseName, materialFilename, registeredSample });
  expect(await screen.findByText("Probability · local pilot")).toBeVisible();
  expect(fixture.getProbabilityPilotStatus).toHaveBeenCalledTimes(1);
});
