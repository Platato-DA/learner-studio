import { apiFetch } from "@/shared/api/client";
import { scopedUrl } from "@/lib/workspace-scope";

export const studySections = ["explanation", "sources", "example", "self_test", "recall"] as const;
export type StudySection = typeof studySections[number];

export type StudyPageSource =
  | { kind: "course" }
  | { kind: "point"; point_id: string; material_id?: string; version?: string }
  | { kind: "page"; material_id: string; page: number; version?: string }
  | { kind: "doubt"; doubt_id: string }
  | { kind: "plan"; task_id: string };

export interface StudyPageCitation {
  point_id: string;
  material_id: string;
  page: number;
  filename: string;
  page_kind: string;
  version: string;
  quote: string;
}

export interface StudyPageQuestion {
  id: string;
  prompt: string;
  answer?: StudyPageAnswer | null;
}

export interface StudyPageBlockErrorDetail {
  code?: string;
  summary?: string;
  fields?: string[];
  reasons?: string[];
  paragraphs?: { index?: number; reason?: string }[];
  unknown_points?: string[];
  stale_points?: string[];
  repair_attempted?: boolean;
  retryable?: boolean;
  [key: string]: unknown;
}

export interface StudyPageBlock {
  status: "pending" | "running" | "ready" | "failed";
  attempt: number;
  error?: string | null;
  error_detail?: StudyPageBlockErrorDetail | null;
  content?: {
    text?: string;
    citations?: StudyPageCitation[];
    questions?: StudyPageQuestion[];
    cards?: StudyPageQuestion[];
  } | null;
}

export interface StudyPage {
  id: string;
  revision: number;
  session_id: string;
  course_id: string;
  title: string;
  source: StudyPageSource;
  knowledge_basis: "grounded" | "general" | "unavailable";
  content_language?: "zh" | "en";
  estimated_model_calls: number;
  blocks: Record<StudySection, StudyPageBlock>;
  notebook_record_id?: string | null;
  plan_task_id?: string | null;
}

export type StudyAnswerResult = "correct" | "partial" | "wrong";

export interface StudyPageAnswerFeedback {
  attempt: number;
  result?: StudyAnswerResult | null;
  correct?: boolean | null;
  feedback: string;
  submitted_at: number;
  revealed?: boolean;
}

export interface StudyPageAnswer {
  item_id: string;
  revision?: number;
  expected: string;
  feedback: string;
  correct: boolean | null;
  result?: StudyAnswerResult | null;
  attempt_count?: number;
  max_attempts?: number;
  attempts_remaining?: number;
  can_retry?: boolean;
  feedback_history?: StudyPageAnswerFeedback[];
  grading?: {
    result?: StudyAnswerResult;
    reason?: string;
    coverage?: number;
    matched_keywords?: string[];
    missing_keywords?: string[];
  } | null;
  citation?: StudyPageCitation | null;
}

export class StudyPageError extends Error {
  constructor(readonly status: number, readonly code?: string) {
    super(code || `Study page request failed (${status})`);
  }
}

const base = "/api/learner/study-pages";

async function call<T>(path: string, workspace: string, body?: object, signal?: AbortSignal): Promise<T> {
  const response = await apiFetch(scopedUrl(`${base}${path}`, workspace), body === undefined
    ? { cache: "no-store", signal }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });
  if (!response.ok) {
    let code: string | undefined;
    try {
      const payload = await response.json() as { detail?: unknown } | null;
      if (typeof payload?.detail === "string") code = payload.detail;
      else if (payload?.detail && typeof payload.detail === "object" && typeof (payload.detail as { code?: unknown }).code === "string") {
        code = (payload.detail as { code: string }).code;
      }
    } catch {
      // Keep the status-only error when the failure body is not JSON.
    }
    throw new StudyPageError(response.status, code);
  }
  return response.json() as Promise<T>;
}

export const createStudyPage = (input: {
  course_id: string; source: StudyPageSource; request_id: string; language: "zh" | "en";
}, workspace: string) => call<StudyPage>("", workspace, input);

export const getStudyPage = (id: string, workspace: string) =>
  call<StudyPage>(`/${encodeURIComponent(id)}`, workspace);

export const generateStudyPageSection = (
  id: string, section: StudySection, expectedAttempt: number, workspace: string, signal?: AbortSignal,
) => call<StudyPage>(`/${encodeURIComponent(id)}/blocks/${section}/generate`, workspace, { expected_attempt: expectedAttempt }, signal);

export const cancelStudyPageSection = (
  id: string, section: StudySection, expectedAttempt: number | null, workspace: string,
) => call<StudyPage>(`/${encodeURIComponent(id)}/blocks/${section}/cancel`, workspace, { expected_attempt: expectedAttempt });

export const answerStudyPageQuestion = (
  id: string, section: "self_test" | "recall", itemId: string, answer: string, workspace: string,
) => call<StudyPageAnswer>(`/${encodeURIComponent(id)}/blocks/${section}/answer`, workspace, { item_id: itemId, answer });

export const saveStudyPage = (id: string, action: "note" | "plan", workspace: string) =>
  call<StudyPage>(`/${encodeURIComponent(id)}/${action}`, workspace, { confirmed: true });
