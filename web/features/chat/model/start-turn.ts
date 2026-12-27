// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import type {
  BookReference,
  LLMSelection,
  MasteryCardAnswer,
  MasteryCardSkip,
  MemoryReferences,
  NotebookReference,
  OutgoingAttachment,
  ReadingReference,
  ReadingViewport,
  TimedMediaViewport,
} from "@/contracts/generated/turn-protocol";

// Both the outgoing command and the public result ref use this closed pack vocabulary.
const packs = {
  "ride.home": { changes: ["home", "equal_time"], rules: ["simple_mean", "fixed_time", "total_rate"] },
  "books.blue": { changes: ["grow_blue", "swap_given"], rules: ["reverse", "given"] },
  "logic.badge": { changes: ["stay_out", "enter_without_badge"], rules: ["converse", "necessary", "iff"] },
} as const;

type PackId = keyof typeof packs;
export type CourseLabRef = {
  origin: { kind: "pack"; id: PackId; rev: number };
  change: (typeof packs)[PackId]["changes"][number];
  rule: (typeof packs)[PackId]["rules"][number] | null;
};

export type CourseLabInput = CourseLabRef & { locale: "zh-CN" | "en" };

function exactFields(value: unknown, fields: string[]): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value) &&
    Object.keys(value).length === fields.length && fields.every(key => Object.hasOwn(value, key));
}

export function isCourseLabRef(value: unknown): value is CourseLabRef {
  if (!exactFields(value, ["origin", "change", "rule"])) return false;
  const { origin, change, rule } = value;
  if (!exactFields(origin, ["kind", "id", "rev"]) || origin.kind !== "pack" ||
      origin.rev !== 1 || typeof origin.id !== "string" || !Object.hasOwn(packs, origin.id)) return false;
  const pack = packs[origin.id as PackId];
  return pack.changes.some(item => item === change) &&
    (rule === null || pack.rules.some(item => item === rule));
}

export function isCourseLabInput(value: unknown): value is CourseLabInput {
  if (!exactFields(value, ["origin", "change", "rule", "locale"])) return false;
  const { locale, ...ref } = value;
  return (locale === "zh-CN" || locale === "en") && isCourseLabRef(ref);
}

export interface StartTurnInput {
  workspaceId?: string | null;
  content: string;
  clientSubmissionId?: string | null;
  capability?: string | null;
  sessionId?: string | null;
  tools?: string[] | null;
  knowledgeBases?: string[];
  language?: string | null;
  /** Omit to preserve the session's selector; null explicitly clears it. */
  replyLanguageOverride?: string | null;
  capabilityConfig?: Record<string, unknown>;
  allowedCapabilityConfigKeys?: readonly string[];
  attachments?: OutgoingAttachment[];
  notebookReferences?: NotebookReference[];
  historyReferences?: string[];
  partnerGroupReferences?: Array<Record<string, unknown>>;
  questionNotebookReferences?: number[];
  bookReferences?: BookReference[];
  readingReferences?: ReadingReference[];
  memoryReferences?: MemoryReferences;
  skills?: string[];
  mcp?: string[];
  persona?: string | null;
  llmSelection?: LLMSelection | null;
  workspaceMode?: string | null;
  masteryPathId?: string | null;
  masterySessionMode?: string | null;
  masteryPathLeaseManaged?: boolean;
  masteryAnswer?: MasteryCardAnswer | null;
  masterySkip?: MasteryCardSkip | null;
  readingMaterialId?: string | null;
  readingMaterialRevision?: number | null;
  readingWorkspaceId?: string | null;
  readingViewport?: ReadingViewport | null;
  timedMediaId?: string | null;
  timedMediaViewport?: TimedMediaViewport | null;
  parentMessageId?: number | null;
  courseId?: string | null;
  courseLab?: CourseLabInput;
  persistUserMessage?: boolean;
  regenerate?: boolean;
  regeneratedFromMessageId?: number | null;
  supersededTurnId?: string | null;
  followupQuestionContext?: Record<string, unknown> | null;
  selectionTutorContext?: Record<string, unknown> | null;
  subagentConsultBudget?: number | null;
  consultPartnerId?: string | null;
  partnerDiscussionGroupId?: string | null;
  autoRoute?: boolean | null;
  /** Run `capability` for this turn only; the session keeps its own mode. */
  capabilityOnce?: boolean;
}

export interface LegacySendMessageArguments {
  content: string;
  attachments?: OutgoingAttachment[];
  config?: Record<string, unknown>;
  notebookReferences?: NotebookReference[];
  historyReferences?: string[];
  questionNotebookReferences?: number[];
  persona?: string;
  memoryReferences?: MemoryReferences;
}
