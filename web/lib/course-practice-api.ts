import { apiFetch, apiUrl } from "@/lib/api";
import { ApiError } from "@/shared/api/errors";
import type { PageKind } from "@/lib/course-materials-api";

/**
 * Practice on one knowledge point.
 *
 * A card is bound to the version of the file it was cut from, so the server can
 * refuse a whole set: `stale_evidence` means the passage moved since the point
 * was read. That refusal is an outcome to show, not an error to swallow — the
 * cards it blocks must not be invented locally.
 */

export type PracticeVerdict = "correct" | "incorrect" | "needs_review";
export type PracticeItemKind = "recall" | "cloze" | "numeric";
export type PracticeGrading = "exact" | "needs_review" | "numeric";
export type PracticeSetState = "ready" | "stale";

export interface PracticeCitation {
  material_id: string;
  version: string;
  page: number;
  /**
   * The passage the card was cut from. Withheld until the card is submitted or
   * explicitly revealed, because for a cloze it contains the answer.
   */
  quote?: string;
}

export interface PracticeItem {
  item_id: string;
  kind: PracticeItemKind;
  prompt: string;
  citation: PracticeCitation;
  grading: PracticeGrading;
  requires_unit?: boolean;
  tolerance?: string | null;
}

export interface PracticeSource {
  filename: string;
  version: string;
  quote?: string;
}

export interface PracticeSet {
  point_id: string;
  material_id: string;
  /** Absent when the point itself could not be read. */
  title?: string;
  page: number;
  page_kind: PageKind;
  source: PracticeSource;
  items: PracticeItem[];
  /** Declared by the server when it refuses the set; absent when readable. */
  status?: PracticeSetState;
  /** Machine reason, e.g. `stale_evidence`. */
  reason?: string;
}

export interface PracticeAttemptResult {
  point_id: string;
  item_id: string;
  verdict: PracticeVerdict;
  /** The server's normalised reading of the answer, when it had one. */
  matched_answer: string | null;
  expected: string;
  attempt_at: string;
  mastery_evidence: boolean;
  /**
   * True only when the server recorded no answer or hint for this card and
   * version before the submission. Assisted practice never becomes mastery.
   */
  independent: boolean;
  assisted: boolean;
  assistance: "answer" | "hint" | null;
  material_id: string;
  version: string;
  citation: PracticeCitation;
  verification?: { status: "verified" | "unverified"; equivalent?: boolean; reason?: string };
  /** True when an `attempt_id` retry replayed an earlier receipt. */
  replayed: boolean;
  /** True on a row the learner graded by hand, not a graded answer. */
  review?: boolean;
  /** The client's review key, echoed so a retry replays one receipt. */
  review_id?: string | null;
  /** The needs_review row this review settled, when there was one. */
  supersedes?: { item_id: string; attempt_at: string } | null;
}

export interface PracticeReveal {
  point_id: string;
  item_id: string;
  material_id: string;
  version: string;
  mode: "answer" | "hint";
  revealed_at: string;
  citation: PracticeCitation;
  /** Present for `mode: "answer"`. */
  answer?: string;
  /** Present for `mode: "hint"`: first character and normalised length. */
  hint?: { first: string; length: number };
}

const base = (courseId: string) =>
  `/api/courses/${encodeURIComponent(courseId)}/practice`;

async function expectJson<T>(response: Response): Promise<T> {
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail =
      payload && typeof payload === "object"
        ? String((payload as { detail?: unknown }).detail ?? "").trim()
        : "";
    throw new ApiError({
      // Practice failures are named — `unknown_item`, `invalid_attempt`,
      // `unknown_point` — and those names are the only thing a caller can act
      // on, so they are the code. Transport failures keep the status form.
      code: detail || `http_${response.status}`,
      message: detail || `Request failed (${response.status})`,
      retryable:
        response.status === 408 ||
        response.status === 429 ||
        response.status >= 500,
      scope: "network",
      status: response.status,
    });
  }
  return payload as T;
}

export async function getPracticeSet(
  courseId: string,
  pointId: string,
  materialId = "",
  signal?: AbortSignal,
): Promise<PracticeSet> {
  const query = materialId
    ? `?material_id=${encodeURIComponent(materialId)}`
    : "";
  const response = await apiFetch(
    apiUrl(`${base(courseId)}/${encodeURIComponent(pointId)}${query}`),
    { cache: "no-store", signal },
  );
  return expectJson<PracticeSet>(response);
}

export async function submitPracticeAnswer(
  courseId: string,
  pointId: string,
  input: {
    itemId: string;
    answer: string;
    /** The version the card was issued from; a mismatch is `stale_item`. */
    materialId: string;
    version: string;
    /** Optional client key so a retried request replays one receipt. */
    attemptId?: string;
    /** Prior attempt whose answer was shown before the learner chose to redo. */
    retryOf?: string;
  },
): Promise<PracticeAttemptResult> {
  const response = await apiFetch(
    apiUrl(`${base(courseId)}/${encodeURIComponent(pointId)}/attempts`),
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        item_id: input.itemId,
        answer: input.answer,
        material_id: input.materialId,
        version: input.version,
        attempt_id: input.attemptId ?? "",
        ...(input.retryOf ? { retry_of: input.retryOf } : {}),
      }),
    },
  );
  return expectJson<PracticeAttemptResult>(response);
}

/**
 * Ask to see the card. The server writes the reveal before it answers, so any
 * submission that follows is recorded as assisted rather than independent.
 */
export async function revealPracticeItem(
  courseId: string,
  pointId: string,
  input: { itemId: string; materialId: string; version: string; mode?: "answer" | "hint" },
): Promise<PracticeReveal> {
  const response = await apiFetch(
    apiUrl(`${base(courseId)}/${encodeURIComponent(pointId)}/reveal`),
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        item_id: input.itemId,
        material_id: input.materialId,
        version: input.version,
        mode: input.mode ?? "answer",
      }),
    },
  );
  return expectJson<PracticeReveal>(response);
}

/**
 * Grade a queued answer by hand. Only a `needs_review` attempt can be reviewed;
 * `review_id` replays one receipt on retry.
 */
export async function reviewPracticeAttempt(
  courseId: string,
  pointId: string,
  itemId: string,
  input: { verdict: Exclude<PracticeVerdict, "needs_review">; reviewId?: string },
): Promise<PracticeAttemptResult> {
  const response = await apiFetch(
    apiUrl(
      `${base(courseId)}/${encodeURIComponent(pointId)}/attempts/${encodeURIComponent(itemId)}/review`,
    ),
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        verdict: input.verdict,
        review_id: input.reviewId ?? "",
      }),
    },
  );
  return expectJson<PracticeAttemptResult>(response);
}

/**
 * What a set can be trusted for. Anything the server would not stand behind —
 * a declared stale set, or one that arrived with no cards at all — is a gap;
 * there is nothing here worth guessing at.
 */
export function practiceSetState(set: PracticeSet): PracticeSetState {
  if (set.status === "stale") return "stale";
  if (set.reason === "stale_evidence") return "stale";
  if (!Array.isArray(set.items) || set.items.length === 0) return "stale";
  return "ready";
}
