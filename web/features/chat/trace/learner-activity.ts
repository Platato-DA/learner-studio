import type { PageKind } from "@/lib/course-materials-api";
import type { StreamEvent } from "../model/protocol";
import { isCourseLabRef, type CourseLabRef } from "../model/start-turn";

export type ActivityStatus = "idle" | "submitting" | "running" | "stopping" |
  "cancelled" | "completed" | "failed" | "unconfirmed";

type Scope = {
  principalEpoch: number;
  workspaceId: string;
  sessionId: string | null;
  branchKey: string;
};

type ActivityEvent = Pick<StreamEvent, "type" | "turn_id" | "seq" | "session_id"> &
  Partial<Pick<StreamEvent, "stage" | "metadata">>;

// Stamp each slice at subscription/read time, not when projecting the current tab.
export type ActivitySlice = Scope & { events: readonly ActivityEvent[] };

export type LocalActivityState = Scope & {
  // The HTTP owner supplies only the current request's state. Aborting is local.
  state: "preparing" | "revealing" | "await_prediction" | "await_acceptance" |
    "no_witness" | "needs_binding" | "source_only" | "failed" | "aborted";
  source?: { filename?: string; page: number; pageKind: PageKind };
};

const steps = ["source_verified", "witness_checked", "no_witness", "needs_binding",
  "await_prediction", "failed"] as const;
type Step = (typeof steps)[number];
type Decision = { id: string; kind: "predict"; actions: ("predict" | "reveal" | "dismiss")[] };
type Summary = { page?: number; page_kind?: PageKind; checked?: number; comparable?: number };
type Action = {
  v: 1; run_id: string; rev: number; step: Step; sensitivity: "teaching";
  summary?: Summary; decision?: Decision; ref?: CourseLabRef;
};

// Copy is owned by the host, including localized counters and page/slide/block units.
export interface ActivityCopy {
  status: Record<Exclude<ActivityStatus, "idle">, string>;
  step: Record<Step, string>;
  local: Record<LocalActivityState["state"], string>;
  tool: string;
  checking: string;
  toolFinished: string;
  toolFailed: string;
  responding: string;
  checked: (count: number) => string;
  location: (page: number, kind: PageKind) => string;
}

export type ActivitySourceTag = { filename?: string; location: string; pointId?: string };

export interface ActivityRailViewModel {
  status: ActivityStatus;
  label: string;
  detail?: string;
  sourceTag?: ActivitySourceTag;
  canStop: boolean;
  isStopping: boolean;
  canExpand: boolean;
  expandedCount: number;
  decision?: Decision;
  activeLabRef?: CourseLabRef;
}

export type LearnerActivityInput = Scope & {
  activeTurnId: string | null;
  // Only feed terminal runtime states from an authoritative same-turn read.
  // A cancel ACK maps to stopping, a lost subscription to unconfirmed.
  runtime: ActivityStatus;
  stream?: ActivitySlice;
  persisted?: ActivitySlice;
  local?: LocalActivityState;
  copy: ActivityCopy;
};

function record(value: unknown, keys?: string[]): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value) &&
    (!keys || Object.keys(value).every(key => keys.includes(key)));
}

function positive(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

function identifier(value: unknown): value is string {
  return typeof value === "string" && /^[a-zA-Z0-9_.:-]{1,128}$/.test(value);
}

function pageKind(value: unknown): value is PageKind {
  return value === "page" || value === "slide" || value === "block";
}

function validSummary(value: unknown): value is Summary {
  if (!record(value, ["page", "page_kind", "checked", "comparable"])) return false;
  const { page, page_kind, checked, comparable } = value;
  return (!("page" in value) || positive(page)) &&
    (!("page_kind" in value) || (positive(page) && pageKind(page_kind))) &&
    (!("checked" in value) || checked === 0 || positive(checked)) &&
    (!("comparable" in value) || comparable === 0 || positive(comparable)) &&
    !(typeof checked === "number" && typeof comparable === "number" && comparable > checked);
}

function validDecision(value: unknown): value is Decision {
  if (!record(value, ["id", "kind", "actions"])) return false;
  const { id, kind, actions } = value;
  return identifier(id) && kind === "predict" && Array.isArray(actions) &&
    actions.length > 0 && new Set(actions).size === actions.length &&
    actions.every(action => action === "predict" || action === "reveal" || action === "dismiss");
}

function readAction(value: unknown, final: boolean): Action | undefined {
  if (!record(value, ["v", "run_id", "rev", "step", "sensitivity", "summary", "decision", "ref"]) ||
      value.v !== 1 || !identifier(value.run_id) || !positive(value.rev) ||
      !steps.some(step => step === value.step) || value.sensitivity !== "teaching" ||
      ("summary" in value && !validSummary(value.summary))) return;
  if ("decision" in value || "ref" in value) {
    if (!final || value.step !== "await_prediction" || !isCourseLabRef(value.ref) ||
        ("decision" in value && !validDecision(value.decision))) return;
  }
  return value as Action;
}

function sameScope(a: Scope, b: Scope) {
  return a.principalEpoch === b.principalEpoch && a.workspaceId === b.workspaceId &&
    a.sessionId === b.sessionId && a.branchKey === b.branchKey;
}

// Match settledCourseEvidence's envelope precedence, but require a literal
// page and unit here: legacy citation normalization can round or default them.
function settledSource(event: ActivityEvent, copy: ActivityCopy): ActivitySourceTag | undefined {
  const meta = event.metadata;
  const nested = record(meta?.metadata) ? meta.metadata.course_citations : undefined;
  const evidence = record(nested) ? nested : meta?.course_citations;
  if (!record(evidence) || !Array.isArray(evidence.citations)) return;
  for (const row of evidence.citations) {
    if (!record(row) || typeof row.point_id !== "string" || !row.point_id.trim() ||
        !positive(row.page) || !pageKind(row.page_kind)) continue;
    return {
      pointId: row.point_id.trim(),
      filename: typeof row.filename === "string" ? row.filename.trim() : undefined,
      location: copy.location(row.page, row.page_kind),
    };
  }
}

function visibleEvents(input: LearnerActivityInput) {
  const bySeq = new Map<number, ActivityEvent>();
  if (!input.activeTurnId) return [];
  for (const slice of [input.stream, input.persisted]) {
    if (!slice || !sameScope(slice, input)) continue;
    for (const event of slice.events) {
      const { seq, session_id, turn_id } = event;
      if (turn_id !== input.activeTurnId || (session_id !== undefined && session_id !== input.sessionId) ||
          seq === undefined || !Number.isSafeInteger(seq) || seq < 0) continue;
      bySeq.set(seq, event);
    }
  }
  return [...bySeq.entries()].sort(([a], [b]) => a - b);
}

function localActivity(local: LocalActivityState, copy: ActivityCopy): ActivityRailViewModel {
  const { state, source } = local;
  const pending = state === "preparing" || state === "revealing";
  const status = pending ? "running" : state === "failed" ? "failed" :
    state === "aborted" ? "idle" : "completed";
  const model: ActivityRailViewModel = {
    status, label: copy.local[state], canStop: false, isStopping: false,
    canExpand: false, expandedCount: 0,
  };
  if (status === "completed" && source && positive(source.page) && pageKind(source.pageKind)) {
    model.sourceTag = { filename: source.filename, location: copy.location(source.page, source.pageKind) };
  }
  return model;
}

export function projectLearnerActivity(input: LearnerActivityInput): ActivityRailViewModel {
  const { runtime, copy, local, activeTurnId } = input;
  if (!activeTurnId && runtime === "idle" && local && sameScope(local, input)) {
    return localActivity(local, copy);
  }

  const calls = new Map<string, "running" | "complete" | "error">();
  const revisions = new Map<string, number>();
  let status = runtime;
  let completed = false;
  let result: ActivityEvent | undefined;
  let action: Action | undefined;
  let phase = copy.status.running;

  for (const [, event] of visibleEvents(input)) {
    const { type, stage, metadata: meta = {} } = event;
    if (type === "done" || type === "error") {
      if (meta.status === "cancelled" || meta.status === "failed" ||
          (type === "done" && meta.status === "completed")) {
        status = meta.status;
        completed = status === "completed";
        break; // The first authoritative terminal seals the turn, even on replay.
      }
      continue;
    }
    if (type === "result") result = event;
    if (type === "result" || (type === "progress" && meta.learner_action !== undefined)) {
      const next = readAction(meta.learner_action, type === "result");
      if (type === "result") action = undefined; // Never fall back to a superseded verdict.
      if (next && next.rev >= (revisions.get(next.run_id) ?? 0)) {
        revisions.set(next.run_id, next.rev);
        if (!result || type === "result") action = next;
      }
      continue;
    }
    if (type === "stage_start") {
      if (!result) action = undefined;
      phase = stage === "responding" || stage === "writing" ? copy.responding : copy.status.running;
      continue;
    }
    if (type !== "tool_call" && type !== "tool_result" && type !== "progress") continue;
    const id = meta.call_id;
    if (typeof id !== "string" || !id.trim()) continue;
    if (type === "progress" && !calls.has(id) && !meta.tool_name && meta.trace_role !== "tool") continue;
    const previous = calls.get(id);
    if (previous === "error" || (previous === "complete" && meta.call_state !== "error")) continue;
    const state = meta.call_state === "error" ? "error" :
      type === "tool_result" || meta.call_state === "complete" ? "complete" : "running";
    calls.set(id, state);
    if (!result) action = undefined;
    phase = state === "error" ? copy.toolFailed : state === "complete" ? copy.toolFinished :
      meta.tool_name === "course_lookup" ? copy.checking : copy.tool;
  }

  const model: ActivityRailViewModel = {
    status,
    label: status === "idle" ? "" : status === "running" ? phase : copy.status[status],
    canStop: status === "submitting" || (status === "running" && !!activeTurnId),
    isStopping: status === "stopping",
    canExpand: calls.size > 0,
    expandedCount: calls.size,
  };
  if (status !== "running" && status !== "completed") return model;

  if (completed && result) {
    if (action?.ref) {
      model.activeLabRef = action.ref;
      if (action.decision) model.decision = action.decision;
    } else {
      const source = settledSource(result, copy);
      if (source) model.sourceTag = source;
    }
  }
  if (action && (status === "running" || (completed && result)) &&
      (action.step !== "await_prediction" || model.activeLabRef)) {
    model.label = copy.step[action.step];
    const summary = action.summary;
    if (summary?.checked !== undefined) model.detail = copy.checked(summary.checked);
    if (!model.activeLabRef && !model.sourceTag && summary?.page) {
      model.sourceTag = { location: copy.location(summary.page, summary.page_kind ?? "page") };
    }
  }
  return model;
}
