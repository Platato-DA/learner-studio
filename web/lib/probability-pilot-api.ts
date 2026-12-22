import { apiFetch, apiUrl } from "@/lib/api";
import type { PageKind } from "@/lib/course-materials-api";
import { ApiError, type AppErrorDetailValue } from "@/shared/api/errors";

/**
 * Local deterministic probability pilot.
 *
 * Every route lives under `/api/learner/courses/:id/probability-pilot` and is
 * workspace-scoped by the server. The client never grades an answer: it sends
 * the selected choice (or `uncertain`) with an idempotency key and renders the
 * state the server derives.
 */

export type PilotStatus =
  | "unverified"
  | "assisted_complete"
  | "independent_complete"
  | "delayed_retained"
  | "needs_review"
  | "disputed"
  | "revoked"
  | "correction"
  | "not_scored";

export type PilotRole = "diagnostic" | "followup" | "new" | "delayed";
export type PilotMode = "sample" | "material";
export type PilotRevealMode = "hint" | "answer";
export type PilotAdvanceAction = "skip" | "explain_done" | "retry_new" | "delayed" | "next_round";
export type PilotStage =
  | "diagnostic"
  | "followup"
  | "new"
  | "explain"
  | "explain_review"
  | "exhausted"
  | "waiting_delayed"
  | "done"
  | "delayed";

export interface PilotChoice {
  id?: string;
  text_en?: string;
  label: string;
  text: string;
}

export interface PilotCitation {
  status: "verified" | "stale" | "unavailable";
  reason?: string | null;
  scope?: string | null;
  token?: string | null;
  material_id?: string | null;
  version?: string | null;
  filename?: string | null;
  page_kind?: PageKind | null;
  page?: number | null;
  quote?: string | null;
  point_id?: string | null;
  title?: string | null;
  previous_material_id?: string | null;
  previous_version?: string | null;
}

export interface PilotItem {
  id: string;
  kind: "choice";
  role: PilotRole;
  concept_id?: string;
  group_id?: string;
  stem: string;
  stem_en?: string;
  version?: number;
  choices: PilotChoice[];
  allows_uncertain: boolean;
  hint: string | null;
  answer_revealed: boolean;
  hint_en?: string | null;
  explanation_en?: string | null;
  answer_text_en?: string | null;
  answer: string | null;
  answer_text: string | null;
  explanation?: string | null;
}

interface TranslatedFeedback {
  answer_text_en?: string | null;
  choice_feedback_en?: string | null;
  expected_answer_text_en?: string | null;
  grading_basis_en?: string | null;
  explanation_en?: string | null;
}

export interface PilotAttempt extends TranslatedFeedback {
  correction?: boolean;
  question_version?: number;
  retired?: boolean;
  attempt_id: string;
  round_id: string;
  concept_id: string;
  group_id: string;
  item_id: string;
  role: PilotRole;
  stage_before: PilotStage;
  answer: string;
  answer_text: string;
  verdict: "correct" | "incorrect" | "unverified";
  correct: boolean;
  assisted: boolean;
  assistance: PilotRevealMode | null;
  status: PilotStatus;
  recorded_at: string;
  grading_basis?: string;
  choice_feedback: string;
  disputed: boolean;
  dispute_resolution: string | null;
  dispute_note: string;
  revoked: boolean;
  scoring_paused: boolean;
  replayed: boolean;
  answer_withheld: boolean;
  citation: PilotCitation;
  expected_answer?: string;
  expected_answer_text?: string;
  explanation?: string;
  cause?: string | null;
}

export interface PilotExplanation extends TranslatedFeedback {
  attempt_id: string;
  cause: string | null;
  cause_label: string | null;
  stage_note: string;
  expected_answer: string;
  expected_answer_text: string;
  grading_basis: string;
  explanation: string;
  choice_feedback: string;
  citation: PilotCitation;
  dispute_available: boolean;
}

export interface PilotActive {
  round_id: string;
  concept_id: string;
  group_id: string;
  stage: PilotStage;
  role: string;
  item: PilotItem | null;
  can_answer: boolean;
  draft: string;
  presentation_id?: string;
  selected_choice?: string | null;
  draft_revision?: number;
  correction?: boolean;
  exhausted?: boolean;
  all_exhausted?: boolean;
  hint_mode: PilotRevealMode | null;
  hint: string | null;
  material_id: string;
  material_version: string;
  stale: boolean;
  stale_reason: "source_deleted" | "material_changed" | "material_not_readable" | "question_changed" | null;
  citation: PilotCitation;
  feedback: PilotAttempt | null;
  explanation: PilotExplanation | null;
  stage_note: string;
  open_disputes: PilotAttempt[];
  used_items: string[];
  actions: PilotAdvanceAction[];
}

export interface PilotDelayedInfo {
  eligible: boolean;
  seen?: boolean;
  first_independent_at: string | null;
  unlock_at: string | null;
  remaining_seconds: number;
  passed: boolean;
}

export interface PilotConceptSummary {
  concept_id: string;
  title_zh: string;
  title_en: string;
  summary_zh: string;
  summary_en: string;
  has_active: boolean;
  active_stage: PilotStage | null;
  latest_status: PilotStatus | null;
  statuses: PilotStatus[];
  independent_complete: boolean;
  first_independent_at: string | null;
  delayed: PilotDelayedInfo;
  manual: boolean;
}

export interface PilotMaterial {
  id: string;
  filename: string;
  version: string;
  page_count: number;
  page_kind: PageKind;
  status: string;
}

export interface PilotRevealed {
  mode: PilotRevealMode;
  item_id: string;
  hint: string | null;
  answer: string | null;
  answer_text: string | null;
  explanation?: string | null;
}

export interface PilotPayload {
  enabled: boolean;
  relevant?: boolean;
  course_id: string;
  course_name: string;
  concept_id: string;
  mode: PilotMode;
  available: boolean;
  reason: string | null;
  material: PilotMaterial | null;
  concepts: PilotConceptSummary[];
  active: PilotActive | null;
  delayed: PilotDelayedInfo;
  history: PilotAttempt[];
  dispute_available: boolean;
  delayed_seconds: number;
  attempt?: PilotAttempt;
  replayed?: boolean;
  revealed?: PilotRevealed;
  dispute_attempt?: PilotAttempt;
  resolved_attempt?: PilotAttempt;
}

export interface PilotDraftReceipt {
  draft_revision?: number;
  presentation_id?: string;
  selected_choice?: string | null;
  writer_id?: string | null;
  sequence?: number;
  saved: boolean;
  round_id: string;
  item_id: string;
  draft: string;
}

export interface PilotClearReceipt {
  cleared: boolean;
  course_id: string;
  concepts: string[];
  round_ids: string[];
}

const base = (courseId: string) =>
  `/api/learner/courses/${encodeURIComponent(courseId)}/probability-pilot`;

function objectDetails(raw: unknown): Record<string, AppErrorDetailValue> | undefined {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return undefined;
  const result: Record<string, AppErrorDetailValue> = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (
      value === null ||
      typeof value === "string" ||
      typeof value === "number" ||
      typeof value === "boolean"
    ) {
      result[key] = value;
    } else if (Array.isArray(value)) {
      result[key] = value.filter(
        (row): row is AppErrorDetailValue =>
          row === null ||
          typeof row === "string" ||
          typeof row === "number" ||
          typeof row === "boolean",
      );
    } else if (value && typeof value === "object") {
      result[key] = objectDetails(value) ?? {};
    }
  }
  return result;
}

async function expectPilotJson<T>(response: Response): Promise<T> {
  const payload = (await response.json().catch(() => null)) as
    | { detail?: unknown }
    | null;
  if (!response.ok) {
    const rawDetail = payload && typeof payload === "object" ? payload.detail : undefined;
    const structured =
      rawDetail && typeof rawDetail === "object" && !Array.isArray(rawDetail)
        ? (rawDetail as Record<string, unknown>)
        : null;
    const code =
      (structured ? String(structured.code ?? "").trim() : "") ||
      (typeof rawDetail === "string" ? rawDetail.trim() : "") ||
      `http_${response.status}`;
    const details = structured ? objectDetails(structured) : undefined;
    throw new ApiError({
      code,
      message: code,
      retryable:
        response.status === 408 ||
        response.status === 429 ||
        response.status >= 500,
      scope: "network",
      status: response.status,
      ...(details ? { details } : {}),
    });
  }
  if (!payload || typeof payload !== "object") {
    throw new ApiError({
      code: "invalid_response",
      message: "The server returned an invalid response",
      retryable: true,
      scope: "network",
      status: response.status,
    });
  }
  return payload as T;
}

export function getProbabilityPilotStatus(
  courseId: string,
  options: { materialId?: string; conceptId?: string; signal?: AbortSignal } = {},
): Promise<PilotPayload> {
  const query = new URLSearchParams();
  if (options.materialId) query.set("material_id", options.materialId);
  if (options.conceptId) query.set("concept_id", options.conceptId);
  const suffix = query.toString() ? `?${query.toString()}` : "";
  return apiFetch(apiUrl(`${base(courseId)}/status${suffix}`), {
    cache: "no-store",
    signal: options.signal,
  }).then((response) => expectPilotJson<PilotPayload>(response));
}

interface PilotRequest {
  conceptId: string;
  roundId: string;
  itemId?: string;
  materialId?: string;
  version?: string;
  presentationId?: string;
}

function position(input: Pick<PilotRequest, "materialId" | "version" | "presentationId">) {
  return {
    ...(input.materialId ? { material_id: input.materialId } : {}),
    ...(input.version ? { version: input.version } : {}),
    ...(input.presentationId ? { presentation_id: input.presentationId } : {}),
  };
}

function postPilot<T>(courseId: string, path: string, body: Record<string, unknown>, keepalive = false): Promise<T> {
  return apiFetch(apiUrl(`${base(courseId)}/${path}`), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    ...(keepalive ? { keepalive: true } : {}),
  }).then((response) => expectPilotJson<T>(response));
}

export function startProbabilityPilot(
  courseId: string,
  input: { conceptId?: string; materialId?: string; version?: string; newRound?: boolean; previousRoundId?: string } = {},
): Promise<PilotPayload> {
  return postPilot<PilotPayload>(courseId, "start", {
    ...(input.conceptId ? { concept_id: input.conceptId } : {}),
    ...position(input),
    ...(input.previousRoundId ? { previous_round_id: input.previousRoundId } : {}),
    new_round: Boolean(input.newRound),
  });
}

export function submitProbabilityPilotAnswer(
  courseId: string,
  input: PilotRequest & { attemptId: string; answer: string; optionId?: string; draftRevision?: number },
): Promise<PilotPayload> {
  return postPilot<PilotPayload>(courseId, "answer", {
    concept_id: input.conceptId,
    round_id: input.roundId,
    item_id: input.itemId,
    answer: input.answer,
    attempt_id: input.attemptId,
    ...(input.optionId ? { option_id: input.optionId } : {}),
    ...(input.draftRevision !== undefined ? { draft_revision: input.draftRevision } : {}),
    ...position(input),
  });
}

export function revealProbabilityPilot(
  courseId: string,
  input: PilotRequest & { mode: PilotRevealMode },
): Promise<PilotPayload> {
  return postPilot<PilotPayload>(courseId, "reveal", {
    concept_id: input.conceptId,
    round_id: input.roundId,
    item_id: input.itemId,
    mode: input.mode,
    ...position(input),
  });
}

export function saveProbabilityPilotDraft(
  courseId: string,
  input: PilotRequest & {
    draft: string;
    selectedChoice?: string | null;
    baseRevision?: number;
    writerId?: string;
    sequence?: number;
  },
): Promise<PilotDraftReceipt> {
  return postPilot<PilotDraftReceipt>(
    courseId,
    "draft",
    {
      concept_id: input.conceptId,
      round_id: input.roundId,
      item_id: input.itemId,
      draft: input.draft,
      ...position(input),
      ...(input.writerId ? {
        selected_choice: input.selectedChoice ?? null,
        base_revision: input.baseRevision,
        writer_id: input.writerId,
        sequence: input.sequence,
      } : {}),
    },
    true,
  );
}

export function advanceProbabilityPilot(
  courseId: string,
  input: PilotRequest & { action: Exclude<PilotAdvanceAction, "next_round"> },
): Promise<PilotPayload> {
  return postPilot<PilotPayload>(courseId, "advance", {
    concept_id: input.conceptId,
    round_id: input.roundId,
    action: input.action,
    ...position(input),
  });
}

export function disputeProbabilityPilot(
  courseId: string,
  input: PilotRequest & { attemptId: string; note?: string },
): Promise<PilotPayload> {
  return postPilot<PilotPayload>(courseId, "dispute", {
    concept_id: input.conceptId,
    round_id: input.roundId,
    item_id: input.itemId,
    attempt_id: input.attemptId,
    note: input.note ?? "",
  });
}

export function resolveProbabilityPilotDispute(
  courseId: string,
  input: PilotRequest & { attemptId: string; action: "accept" | "revoke" },
): Promise<PilotPayload> {
  return postPilot<PilotPayload>(courseId, "dispute/resolve", {
    concept_id: input.conceptId,
    round_id: input.roundId,
    item_id: input.itemId,
    attempt_id: input.attemptId,
    action: input.action,
  });
}

export function clearProbabilityPilot(
  courseId: string,
  input: { conceptId?: string; confirm: boolean },
): Promise<PilotClearReceipt> {
  return postPilot<PilotClearReceipt>(courseId, "clear", {
    ...(input.conceptId ? { concept_id: input.conceptId } : {}),
    confirm: input.confirm,
  });
}

/** Whether an error's details carry the delayed unlock time from `delayed_locked`. */
export function pilotDelayedLock(
  error: unknown,
): { unlock_at: string | null; remaining_seconds: number | null } | null {
  if (!(error instanceof ApiError) || error.code !== "delayed_locked") return null;
  const unlock = error.details?.unlock_at;
  const remaining = error.details?.remaining_seconds;
  return {
    unlock_at: typeof unlock === "string" ? unlock : null,
    remaining_seconds: typeof remaining === "number" ? remaining : null,
  };
}

// Keep the accepted titles and exclusions aligned with ProbabilityPilotStore.
const negativeTitle = /(?:非|不是|并非|不含|不涉及|无关|不讲|不学|不属于)\s*概率|与\s*概率(?:论)?\s*无关|(?:^|[^a-z0-9])(?:not\s+(?:a\s+)?|non\s*|no\s+|without\s+)probability(?![a-z0-9])/i
const probabilityTitle = /概率(?:论|课程|课件|讲义|基础|入门|教程|与统计)|^(?:intro(?:duction)? to |(?:applied|basic|elementary|advanced) )?probability$|(?:^|[^a-z0-9])probability\s+(?:theory|course|handout|lectures?|notes|basics|class|(?:and|&) statistics|\d+)(?![a-z0-9])/i

function pilotTitle(value: string): string {
  return value.replace(/\.[a-zA-Z]{2,5}$/, "").replace(/[\s_.-]+/g, " ").trim()
}

export function probabilityPilotEligible(input: {
  subjectFamily?: string
  courseName?: string
  registeredSample?: boolean
  materialFilename?: string
  materialFilenames?: string[]
}): boolean {
  if (input.registeredSample) return true
  const title = pilotTitle(input.courseName ?? "")
  if (input.subjectFamily === "humanities" || negativeTitle.test(title)) return false
  if (probabilityTitle.test(title)) return true
  return (input.materialFilenames ?? [input.materialFilename ?? ""]).some(value => {
    const filename = pilotTitle(value)
    return !negativeTitle.test(filename) && probabilityTitle.test(filename)
  })
}
