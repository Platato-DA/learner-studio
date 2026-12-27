// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useChatUsageVisible } from "@/lib/chat-display-preferences";
import {
  memo,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
  type RefObject,
} from "react";
import {
  saveWorkspaceDraft,
  readWorkspaceDraft,
  type WorkspaceDraft,
  type WorkspaceDraftAttachment,
  type WorkspaceDraftVersion,
} from "@/lib/workspace-drafts";
import {
  ArrowUp,
  BookMarked,
  BookOpen,
  Bot,
  Brain,
  Check,
  ChevronDown,
  ClipboardList,
  Database,
  Loader2,
  MessageSquare,
  Mic,
  Paperclip,
  Plug,
  Sparkles,
  Square,
  UserRound,
  Users,
  Wand2,
  X,
} from "lucide-react";
import {
  ATTACHMENT_ACCEPT,
} from "@/lib/doc-attachments";
import { useVisualViewportBottomInset } from "@/lib/composer-keyboard";
import { unsubmittedSelections } from "@/lib/resource-reuse";
import { notify } from "@/lib/notifications";
import { useTranslation } from "react-i18next";

import { CoursePill } from "@/components/chat/home/CoursePill";
import { WorkspacePill } from "@/components/workspaces/WorkspacePill";
import type { StudyCourse } from "@/lib/courses-api";
import type { ChatWorkspaceRegistration } from "@/lib/workspaces-api";
import type { SelectedHistorySession } from "@/components/chat/HistorySessionPicker";
import type { SelectedQuestionEntry } from "@/components/chat/QuestionBankPicker";
import type { SelectedRecord } from "@/lib/notebook-selection-types";
import type { LLMSelection } from "@/features/chat/model/protocol";
import type { LLMOption } from "@/lib/llm-options";
import ChatSpaceMenu from "@/components/chat/space/ChatSpaceMenu";
import type { SpaceMemoryFile } from "@/lib/space-items";
import type { SelectedBookReference } from "@/lib/book-references";
import type { SelectedReadingReference } from "@/lib/reading-references";
import ContextBudgetChip, { type ContextBudget } from "./ContextBudgetChip";
import { RailSlot } from "@/components/chat/home/ComposerRail";
import ComposerResources, {
  type ComposerResourceItem,
} from "./ComposerResources";
import KnowledgeSelector from "./KnowledgeSelector";
import ModelSelector from "./ModelSelector";
import styles from "./ChatComposer.module.css";
import PersonaSelector from "./PersonaSelector";
import ResourceSelector from "./ResourceSelector";
import type { ComposerResourceCatalog } from "@/hooks/useComposerResources";
import type { ResourceSelection } from "@/features/chat/ChatStateAdapter";

import TaskLinkSelector from "@/components/tasks/TaskLinkSelector";
import { useTaskBoard } from "@/lib/task-board-store";
import { sessionTaskLinks } from "@/lib/task-board-api";

type SpaceSelectionCounts = {
  attachments: number;
  knowledge: number;
  chatHistory: number;
  myAgents: number;
  books: number;
  reading: number;
  notebooks: number;
  questionBank: number;
  persona: number;
  memory: number;
};
import type { ContextTreeItem } from "./ContextReferenceTree";
import SelectedResources from "./SelectedResources";
import { knowledgeBaseRef } from "@/lib/knowledge-helpers";
import { ComposerInput, type ComposerInputHandle } from "./ComposerInput";
import { useVoiceRecorder } from "@/hooks/useVoiceRecorder";
import type { CapabilityDef } from "@/features/capabilities/presentation";
import AttachmentProcessingStatus from "./AttachmentProcessingStatus";
import type { AttachmentProcessingItem } from "@/features/chat/selectors/attachment-processing";
import { draftAttachmentFile, type PendingAttachment } from "@/features/chat/controllers/pending-attachments";
import Tooltip from "@/shared/ui/Tooltip";

interface KnowledgeBase {
  name: string;
}

/** One row in the capability picker — shared by the built-in list and the
 *  "More" flyout so both render identically. */
function CapMenuItem({
  cap,
  selected,
  onSelect,
}: {
  cap: CapabilityDef;
  selected: boolean;
  onSelect: (value: string) => void;
}) {
  const { t } = useTranslation();

  const Icon = cap.icon;
  return (
    <button
      type="button"
      onClick={() => onSelect(cap.value)}
      className={`flex w-full items-center gap-2.5 px-3 py-1.5 text-left transition-colors active:bg-[var(--muted)]/70 ${
        selected ? "bg-[var(--primary)]/[0.06]" : "hover:bg-[var(--muted)]/45"
      }`}
    >
      <Icon
        size={15}
        strokeWidth={1.7}
        className={`shrink-0 ${selected ? "text-[var(--primary)]" : "text-[var(--muted-foreground)]"}`}
      />
      <div className="min-w-0 flex-1">
        <div className="truncate text-[12.5px] font-medium leading-snug text-[var(--foreground)]">
          {t(cap.label)}
        </div>
        <div className="truncate text-[11px] leading-snug text-[var(--muted-foreground)]">
          {t(cap.description)}
        </div>
      </div>
      {selected && (
        <Check
          size={14}
          strokeWidth={2}
          className="shrink-0 text-[var(--primary)]"
        />
      )}
    </button>
  );
}

/**
 * The composer's primary action is a single control that spans the whole
 * turn — send, working, stop — rather than two buttons that swap places at
 * the moment of the click. These are its four states; only the skin changes.
 */
function subscribeToWindowHeight(listener: () => void) {
  window.addEventListener("resize", listener);
  return () => window.removeEventListener("resize", listener);
}

type SendState = "idle" | "blocked" | "ready" | "submitting" | "streaming" | "generating" | "stopping";
type SubmittedDraft = { path: string; attachments: PendingAttachment[] };

const ACTIVE_SEND_CLASS = "bg-[var(--primary)] text-[var(--primary-foreground)]";
const SEND_STATE_CLASS: Record<SendState, string> = {
  idle: "cursor-default text-[var(--muted-foreground)] ring-1 ring-inset ring-[var(--border)]",
  blocked:
    "bg-[color-mix(in_srgb,var(--muted-foreground)_30%,transparent)] text-[var(--foreground)] hover:bg-[color-mix(in_srgb,var(--muted-foreground)_45%,transparent)]",
  ready: ACTIVE_SEND_CLASS,
  submitting: ACTIVE_SEND_CLASS,
  streaming: ACTIVE_SEND_CLASS,
  generating: ACTIVE_SEND_CLASS,
  stopping: ACTIVE_SEND_CLASS,
};

export default memo(function ChatComposer({
  draftSlot,
  active = true,
  compact = false,
  agendaOnly = false,
  taskSessionId,
  draftTaskIds = [],
  onDraftTaskIdsChange,
  onTasksLinked,
  composerRef,
  capMenuRef,
  capBtnRef,
  spaceMenuRef,
  spaceBtnRef,
  dragCounter,
  dragging,
  capMenuOpen,
  courses = [],
  courseId = "",
  onSelectCourse,
  workspaces = [],
  workspaceId = "",
  onSelectWorkspace,
  workspaceError = "",
  workspacePending = false,
  spaceMenuOpen,
  hasMessages,
  attachments,
  attachmentError,
  attachmentProcessing = [],
  activeCap,
  knowledgeBases,
  selectedPartner = null,
  onSelectPartner,
  selectedPartnerGroup = null,
  onSelectPartnerGroup,
  selectedAgent = null,
  onSelectAgent,
  llmOptions,
  activeLLMDefault,
  llmSelection,
  llmOptionsLoading,
  llmOptionsError,
  onRefreshLLMOptions,
  contextBudget = null,
  selectedNotebookRecords,
  selectedBookReferences,
  selectedReadingReferences = [],
  selectedHistorySessions,
  selectedAgentSessions,
  selectedQuestionEntries,
  notebookReferenceGroups,
  selectedPersona,
  selectedMemoryFiles,
  selectedKnowledgeBases,
  isStreaming,
  sendDisabled = false,
  onSendBlocked,
  sendBlockedHint,
  awaitingUserReply = false,
  isVisualizeMode,
  capabilityNeedsConfig,
  capabilityConfigConfirmed,
  onRequestConfigConfirm,
  capabilities,
  onSetCapMenuOpen,
  onSetSpaceMenuOpen,
  onToggleKB,
  onSelectLLM,
  onSelectNotebookPicker,
  onSelectBookPicker,
  onSelectReadingPicker,
  onSelectHistoryPicker,
  onSelectAgentsPicker,
  onSelectQuestionBankPicker,
  onSelectPersonaPicker,
  onSelectMemoryPicker,
  onClearPersona,
  personaSelection,
  onPersonaSelectionChange,
  personaSelectorOpen,
  onPersonaSelectorOpenChange,
  replyLanguageOverride,
  replyLanguageOptions,
  replyLanguageDefaultLabel,
  replyLanguageDisabled,
  onReplyLanguageChange,
  resourceCatalog,
  resourceSelection,
  onResourceSelectionChange,
  agentsAvailable = true,
  onToggleMemoryFile,
  onSend,
  onRemoveAttachment,
  onPreviewAttachment,
  onRemoveHistory,
  onRemoveAgent,
  onRemoveBookReference,
  onRemoveReadingReference,
  onRemoveNotebook,
  onRemoveQuestion,
  onDragEnter,
  onDragLeave,
  onDragOver,
  onDrop,
  onPaste,
  onAddFiles,
  onSelectCapability,
  onCancelStreaming,
  prefillInputRef,
  inputPlaceholder,
  inputPlaceholderCompletion,
  inputHeader,
  showCapabilityChip = true,
}: {
  taskSessionId?: string | null;
  draftTaskIds?: string[];
  onDraftTaskIdsChange?: (ids: string[]) => void;
  onTasksLinked?: () => void;
  composerRef: RefObject<HTMLDivElement | null>;
  capMenuRef: RefObject<HTMLDivElement | null>;
  capBtnRef: RefObject<HTMLButtonElement | null>;
  spaceMenuRef: RefObject<HTMLDivElement | null>;
  spaceBtnRef: RefObject<HTMLButtonElement | null>;
  dragCounter: RefObject<number>;
  dragging: boolean;
  capMenuOpen: boolean;
  /* Course binding. Absent on the standalone composers (Mastery Path,
     Immersive Reading), which are already inside one subject's surface and
     have no course to choose. */
  courses?: StudyCourse[];
  courseId?: string;
  onSelectCourse?: (courseId: string) => void;
  /* Workspace binding. Same shape as the course binding above, and absent for
     the same reason on composers that live inside one surface already. */
  workspaces?: ChatWorkspaceRegistration[];
  workspaceId?: string;
  onSelectWorkspace?: (workspaceId: string) => void;
  workspaceError?: string;
  workspacePending?: boolean;
  spaceMenuOpen: boolean;
  hasMessages: boolean;
  attachments: PendingAttachment[];
  attachmentError: string | null;
  attachmentProcessing?: AttachmentProcessingItem[];
  activeCap: CapabilityDef;
  knowledgeBases: KnowledgeBase[];
  /** Connected local subagents (Claude Code / Codex) selectable for this turn. */
  connectedAgents?: { name: string; kind?: string }[];
  /** The connected agent selected for this turn, if any (single-select). */
  selectedPartner?: string | null;
  onSelectPartner?: (id: string | null) => void;
  selectedPartnerGroup?: string | null;
  onSelectPartnerGroup?: (id: string | null) => void;
  selectedAgent?: string | null;
  onSelectAgent?: (name: string | null) => void;
  /** Max times DeepTutor may consult the selected agent this turn. */
  subagentBudget?: number | null;
  onSubagentBudgetChange?: (budget: number) => void;
  llmOptions: LLMOption[];
  activeLLMDefault: LLMSelection | null;
  llmSelection: LLMSelection | null;
  llmOptionsLoading: boolean;
  llmOptionsError: boolean;
  onRefreshLLMOptions?: () => void;
  /**
   * Context-window breakdown measured on the last turn that reported one.
   * Omitted by surfaces that don't track it (quiz follow-up) and null until
   * the first turn completes — the chip is skipped entirely in both cases.
   */
  contextBudget?: ContextBudget | null;
  selectedNotebookRecords: SelectedRecord[];
  selectedBookReferences: SelectedBookReference[];
  selectedReadingReferences?: SelectedReadingReference[];
  selectedHistorySessions: SelectedHistorySession[];
  selectedAgentSessions: SelectedHistorySession[];
  selectedQuestionEntries: SelectedQuestionEntry[];
  notebookReferenceGroups: Array<{
    notebookId: string;
    notebookName: string;
    count: number;
  }>;
  selectedPersona: string | null;
  selectedMemoryFiles: SpaceMemoryFile[];
  selectedKnowledgeBases: string[];
  isStreaming: boolean;
  draftSlot?: string;
  compact?: boolean;
  agendaOnly?: boolean;
  /** The requested launch scope is unresolved. Keep the draft intact. */
  sendDisabled?: boolean;
  onSendBlocked?: () => void;
  sendBlockedHint?: string;
  /** The live turn is paused on an ask_user card and needs an answer. */
  awaitingUserReply?: boolean;
  isVisualizeMode: boolean;
  /**
   * True when the active capability (e.g. Quiz / Visualize / Research)
   * requires explicit configuration before sending. When true, `canSend`
   * is gated on `capabilityConfigConfirmed`.
   */
  capabilityNeedsConfig: boolean;
  capabilityConfigConfirmed: boolean;
  /**
   * Called when the user clicks the send button while config is required
   * but not yet confirmed. The page uses this to surface the config card
   * (open the Activity panel, scroll to it, etc.).
   */
  onRequestConfigConfirm: () => void;
  capabilities: CapabilityDef[];
  onSetCapMenuOpen: (open: boolean | ((prev: boolean) => boolean)) => void;
  onSetSpaceMenuOpen: (open: boolean | ((prev: boolean) => boolean)) => void;
  onToggleKB: (name: string) => void;
  onSelectLLM: (selection: LLMSelection | null) => void;
  onSelectNotebookPicker: () => void;
  onSelectBookPicker: () => void;
  onSelectReadingPicker?: () => void;
  onSelectHistoryPicker: () => void;
  onSelectAgentsPicker: () => void;
  onSelectQuestionBankPicker: () => void;
  onSelectPersonaPicker: () => void;
  onSelectMemoryPicker: () => void;
  onClearPersona: () => void;
  /**
   * Session-persona wiring (main chat only). When `onPersonaSelectionChange`
   * is provided, the toolbar shows a PersonaSelector chip and the composer
   * accepts `/persona`. The quiz follow-up surface omits these and keeps its
   * per-turn persona picker flow.
   */
  personaSelection?: string;
  onPersonaSelectionChange?: (persona: string) => void;
  personaSelectorOpen?: boolean;
  onPersonaSelectorOpenChange?: (open: boolean) => void;
  /** Main chat's session-level reply language, selected via /language. */
  replyLanguageOverride?: string | null;
  replyLanguageOptions?: readonly { value: string; label: string }[];
  replyLanguageDefaultLabel?: string;
  replyLanguageDisabled?: boolean;
  onReplyLanguageChange?: (value: string) => void;
  /**
   * Skill / MCP narrowing for this conversation. Supplied together: the
   * catalog is what may be picked (already clipped to what the workspace
   * allows) and the selection is what was picked, where empty means the
   * conversation inherits everything. Surfaces without a rail omit all three
   * and keep inheriting, exactly as before the pickers existed.
   */
  resourceCatalog?: ComposerResourceCatalog;
  resourceSelection?: ResourceSelection;
  onResourceSelectionChange?: (selection: ResourceSelection) => void;
  /** Hide the My Agents reference entry (e.g. the quiz follow-up surface). */
  agentsAvailable?: boolean;
  onToggleMemoryFile: (file: SpaceMemoryFile) => void;
  onSend: (content: string) => boolean | void | Promise<boolean | void>;
  onRemoveAttachment: (index: number) => void;
  onPreviewAttachment?: (index: number) => void;
  onRemoveHistory: (sessionId: string) => void;
  onRemoveAgent: (sessionId: string) => void;
  onRemoveBookReference: (bookId: string) => void;
  onRemoveReadingReference?: (materialId: string) => void;
  onRemoveNotebook: (notebookId: string) => void;
  onRemoveQuestion: (entryId: number) => void;
  onDragEnter: (event: React.DragEvent) => void;
  onDragLeave: (event: React.DragEvent) => void;
  onDragOver: (event: React.DragEvent) => void;
  onDrop: (event: React.DragEvent) => void;
  onPaste: (event: React.ClipboardEvent) => void;
  onAddFiles: (files: File[]) => void;
  onSelectCapability: (value: string) => void;
  onCancelStreaming?: () => void | Promise<void>;
  active?: boolean;
  /**
   * Optional ref the composer writes its ``prefillInput`` function into
   * once mounted, so the message-list side (specifically
   * ``AskUserOptions`` chips) can drop a string into the textarea
   * without owning the composer's imperative handle directly.
   */
  prefillInputRef?: React.MutableRefObject<((text: string, append?: boolean) => void) | null>;
  /** Override the composer placeholder (e.g. quiz follow-up). */
  inputPlaceholder?: string;
  /** A line Tab accepts while the composer is empty. See ComposerInput. */
  inputPlaceholderCompletion?: string;
  /**
   * Surface-owned context shown inside the box, above the text — the reading
   * companion's quoted passage. Inside rather than above, so it reads as part
   * of the message being written instead of a card floating over it.
   */
  inputHeader?: ReactNode;
  /**
   * Hide the capability chip. A surface that only ever runs one capability
   * — and names it in its own chrome — gains nothing from a picker that
   * cannot pick anything.
   */
  showCapabilityChip?: boolean;
}) {
  const { t } = useTranslation();
  const CapIcon = activeCap.icon;

  const [hasContent, setHasContent] = useState(false);
  const [moreCapsOpen, setMoreCapsOpen] = useState(false);
  const [lastCapMenuOpen, setLastCapMenuOpen] = useState(capMenuOpen);
  const [submitting, setSubmitting] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [streamingSubmitNotice, setStreamingSubmitNotice] = useState(false);
  const capabilityMenuId = useId();
  const moreCapabilitiesId = useId();
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const restoreFocusOnReturnRef = useRef(false);
  const inputHandleRef = useRef<ComposerInputHandle>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const draftAttachmentsRef = useRef(attachments);
  const restoringFiles = useRef<WorkspaceDraftAttachment[]>([]);
  const missingDraftFiles = useRef<WorkspaceDraftAttachment[]>([]);
  const [missingDraftNames, setMissingDraftNames] = useState<string[]>([]);
  const forgetMissingFiles = useCallback(() => {
    missingDraftFiles.current = [];
    setMissingDraftNames([]);
  }, []);
  const [draftConflict, setDraftConflict] = useState(false);
  const addDraftFilesRef = useRef(onAddFiles);
  useEffect(() => {
    addDraftFilesRef.current = onAddFiles;
  }, [onAddFiles]);
  const saveDraftRef = useRef<((submitted?: SubmittedDraft) => Promise<void>) | null>(null);
  const draftTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastDraftText = useRef("");
  const textRevision = useRef(0);
  const draftChanges = useRef(0);
  const markDraftEdited = useCallback(() => {
    draftChanges.current += 1;
    if (!draftSlot) return;
    if (draftTimer.current) clearTimeout(draftTimer.current);
    draftTimer.current = setTimeout(() => {
      draftTimer.current = null;
      void saveDraftRef.current?.().catch(() => {});
    }, 150);
  }, [draftSlot]);
  useLayoutEffect(() => {
    const prior = draftAttachmentsRef.current;
    draftAttachmentsRef.current = attachments;
    // Quota or file type filters can restore just a subset of the original
    // batch. Retain the rest until explicitly dismissed, even on later edits.
    const added = unsubmittedSelections(attachments, prior);
    const pending = restoringFiles.current;
    let restored = 0;
    for (const file of added) {
      const index = pending.findIndex(item => file.filename === item.filename &&
        file.base64 === item.base64 && file.source === item.source &&
        file.mimeType === (item.mimeType || "application/octet-stream"));
      if (index < 0) continue;
      pending.splice(index, 1);
      restored++;
    }
    if (restored && pending.length) {
      missingDraftFiles.current.push(...pending);
      restoringFiles.current = [];
      setMissingDraftNames(missingDraftFiles.current.map(item => item.filename));
    }
    if (added.length !== restored || attachments.length !== prior.length + added.length) markDraftEdited();
  }, [attachments, markDraftEdited]);
  const sendFrameLocked = useRef(false);
  const stopLocked = useRef(false);
  const streamingNoticeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const keyboardInset = useVisualViewportBottomInset();
  const shortViewport = useSyncExternalStore(subscribeToWindowHeight, () => window.innerHeight <= 544, () => false);
  const draftWorkspace = draftSlot ? workspaceId : undefined;
  useEffect(() => {
    let alive = true;
    let savedChanges = draftChanges.current;
    // Keep a draft the editor never saw as a merge base. null means the
    // first read failed and needs a retry, undefined is an ordinary restore.
    let mergeBase: WorkspaceDraft | null | undefined;
    let version: WorkspaceDraftVersion = {};
    let path = draftSlot ?? window.location.pathname;
    const readDraft = () => readWorkspaceDraft(draftWorkspace, path, version);
    const putDraft = (draft: WorkspaceDraft) => saveWorkspaceDraft(draft, draftWorkspace, path, { version });
    let writes = readDraft().then((draft) => {
      if (!draft) return;
      // Typing or even sending can finish before IndexedDB returns.
      if (draftChanges.current !== savedChanges || lastDraftText.current) {
        mergeBase = draft;
        return;
      }
      if (!alive) return;
      // setValue calls onInputChange synchronously, even for a restore.
      lastDraftText.current = draft.text;
      inputHandleRef.current?.setValue(draft.text, false);
      // Old stripped drafts have no source metadata. Keep every missing
      // record visible across autosaves, without guessing from its name.
      const missing = draft.attachments.filter(item => !item.base64);
      missingDraftFiles.current = missing;
      setMissingDraftNames(missing.map(item => item.filename));
      const available = draft.attachments.filter(item => item.base64);
      if (available.length) {
        // A workspace switch can flush before FileReader has finished.
        restoringFiles.current = available;
        addDraftFilesRef.current(available.map(draftAttachmentFile));
      }
    }).catch((error) => {
      mergeBase = null;
      if (alive) console.warn(
        "[ChatComposer] workspace draft restore failed; keeping the stored draft untouched",
        error,
      );
    });
    const collectDraft = (submitted: PendingAttachment[] = []) => ({
      text: lastDraftText.current,
      attachments: [
        ...unsubmittedSelections(draftAttachmentsRef.current, submitted).map(
          ({ filename, base64, mimeType, source }) => ({ filename, base64, mimeType, ...(source && { source }) }),
        ),
        ...restoringFiles.current,
        ...missingDraftFiles.current,
      ],
    });
    let merged = false;
    const persist = async (draft: WorkspaceDraft) => {
      if (mergeBase === undefined) return putDraft(draft);
      if (!draft.text && !draft.attachments.length) {
        // Clear only the portion of a prior merge that this editor sent.
        if (merged && mergeBase) await putDraft(mergeBase);
        merged = false;
        return;
      }
      // Retry only until the first successful read. Reuse that base on
      // retries and later edits, without appending the editor to itself.
      mergeBase ??= await readDraft() ?? { text: "", attachments: [] };
      await putDraft({
        text: [mergeBase.text, draft.text].filter(Boolean).join("\n"),
        attachments: [...mergeBase.attachments, ...draft.attachments],
      });
      merged = true;
    };
    // Serialize this editor's commits, including explicit send/clear. A switch
    // waits for any autosave in flight without replaying already-saved text.
    const saveDraft = (submitted?: SubmittedDraft) => {
      const edits = draftChanges.current;
      const draft = collectDraft(submitted?.attachments);
      const target = draftSlot ?? window.location.pathname;
      writes = writes.catch(() => {}).then(async () => {
        if (!submitted && savedChanges === edits) return;
        try {
          // A first admission can replace /chat with /chat/:id in place.
          // Retire only the submitted draft at its original key. A follow-up
          // edit belongs to the assigned URL and needs its own version.
          const moved = path !== target;
          if (moved) {
            if (submitted?.path === path) await persist({ text: "", attachments: [] });
            const nextVersion = {};
            mergeBase = await readWorkspaceDraft(draftWorkspace, target, nextVersion);
            version = nextVersion;
            path = target;
            merged = false;
          }
          if (!moved || draft.text || draft.attachments.length) await persist(draft);
        } catch (error) {
          if (!(error instanceof DOMException && error.name === "VersionError")) throw error;
          // Never delete the other tab's draft. If there is local work to
          // rescue, keep this editor open so the learner can copy it.
          if (draft.text || draft.attachments.length) {
            if (alive) setDraftConflict(true);
            throw error;
          }
        }
        savedChanges = edits;
        if (alive) setDraftConflict(false);
      });
      return writes;
    };
    saveDraftRef.current = saveDraft;
    const save = (event: Event) => {
      if (draftTimer.current) clearTimeout(draftTimer.current);
      draftTimer.current = null;
      (event as CustomEvent<Promise<void>[]>).detail.push(saveDraft());
    };
    window.addEventListener("deeptutor:before-workspace-switch", save);
    return () => {
      alive = false;
      window.removeEventListener("deeptutor:before-workspace-switch", save);
      if (draftTimer.current) {
        clearTimeout(draftTimer.current);
        draftTimer.current = null;
        void saveDraft().catch(() => {});
      }
      saveDraftRef.current = null;
    };
  }, [draftSlot, draftWorkspace]);
  if (lastCapMenuOpen !== capMenuOpen) {
    setLastCapMenuOpen(capMenuOpen);
    if (!capMenuOpen) setMoreCapsOpen(false);
  }

  useEffect(() => {
    if (!prefillInputRef) return;
    prefillInputRef.current = (text: string, append?: boolean) => {
      const input = inputHandleRef.current;
      if (!input) return;
      const existing = append ? input.getValue().trimEnd() : "";
      input.setValue(existing ? (existing.endsWith(text) ? existing : `${existing}\n\n${text}`) : text);
    };
    return () => {
      if (prefillInputRef) prefillInputRef.current = null;
    };
  }, [prefillInputRef]);

  // Microphone → speech-to-text. Appends the transcript to whatever is already
  // in the composer so a dictated phrase can be combined with typed text.
  const handleTranscript = useCallback((text: string) => {
    const current = inputHandleRef.current?.getValue() || "";
    const next = current.trim() ? `${current.trimEnd()} ${text}` : text;
    inputHandleRef.current?.setValue(next, false);
  }, []);
  const usageVisible = useChatUsageVisible();
  const recorder = useVoiceRecorder(handleTranscript, active);

  const handlePickFiles = useCallback(() => {
    fileInputRef.current?.click();
  }, []);

  const handleFileInputChange = useCallback(
    (event: React.ChangeEvent<HTMLInputElement>) => {
      const picked = Array.from(event.target.files ?? []);
      if (picked.length) onAddFiles(picked);
      // Reset so picking the same file twice still triggers `change`.
      event.target.value = "";
    },
    [onAddFiles],
  );

  const focusTextarea = useCallback(() => {
    requestAnimationFrame(() => textareaRef.current?.focus());
  }, []);

  useEffect(() => {
    const rememberFocus = () => {
      restoreFocusOnReturnRef.current =
        document.activeElement === textareaRef.current;
    };
    const restoreFocus = () => {
      if (
        restoreFocusOnReturnRef.current &&
        document.visibilityState === "visible"
      ) {
        focusTextarea();
      }
    };

    window.addEventListener("blur", rememberFocus);
    window.addEventListener("focus", restoreFocus);
    document.addEventListener("visibilitychange", restoreFocus);
    return () => {
      window.removeEventListener("blur", rememberFocus);
      window.removeEventListener("focus", restoreFocus);
      document.removeEventListener("visibilitychange", restoreFocus);
    };
  }, [focusTextarea]);

  useEffect(() => {
    if (active && !hasMessages && !compact && !window.matchMedia?.("(pointer: coarse)").matches) focusTextarea();
  }, [active, hasMessages, compact, focusTextarea]);

  const handleSelectCapability = useCallback(
    (value: string) => {
      setMoreCapsOpen(false);
      onSelectCapability(value);
      capBtnRef.current?.focus({ preventScroll: true });
    },
    [capBtnRef, onSelectCapability],
  );

  // Functional-update form keeps `handleInputChange` identity stable across
  // every keystroke (no `hasContent` in deps), so the memoized ComposerInput
  // doesn't get re-rendered just because we observed a content-empty toggle.
  const handleInputChange = useCallback((val: string) => {
    const next = !!val.trim();
    setHasContent((prev) => (prev === next ? prev : next));
    if (lastDraftText.current === val) return;
    lastDraftText.current = val;
    textRevision.current += 1;
    markDraftEdited();
  }, [markDraftEdited]);

  const doSend = useCallback(
    (content: string) => {
      if (!active || sendFrameLocked.current || (isStreaming && !awaitingUserReply)) return;
      if (sendDisabled) {
        onSendBlocked?.();
        return;
      }
      if (awaitingUserReply && !content) return;
      if (!awaitingUserReply && capabilityNeedsConfig && !capabilityConfigConfirmed) {
        onRequestConfigConfirm();
        return;
      }
      const input = inputHandleRef.current;
      const revision = textRevision.current;
      const submitted = { path: window.location.pathname, attachments: draftAttachmentsRef.current };
      const focusedElement = document.activeElement;
      sendFrameLocked.current = true;
      const finish = (accepted: boolean | void) => {
        requestAnimationFrame(() => { sendFrameLocked.current = false; });
        if (inputHandleRef.current !== input) return;
        setSubmitting(false);
        if (accepted === false || textRevision.current !== revision) return;
        // Preflight can take long enough to type the next draft. Clear only
        // the text that was admitted and leave any intervening edits intact.
        input?.clear();
        if (draftTimer.current) clearTimeout(draftTimer.current);
        draftTimer.current = null;
        void saveDraftRef.current?.(submitted).catch(() => {});
        requestAnimationFrame(() => {
          if (document.activeElement === focusedElement) textareaRef.current?.focus();
        });
      };
      const failed = () => {
        if (inputHandleRef.current === input) notify(t("Action failed"), { tone: "error" });
        finish(false);
      };
      try {
        const admission = onSend(content);
        if (admission instanceof Promise) {
          setSubmitting(true);
          void admission.then(finish, failed);
        } else {
          finish(admission);
        }
      } catch {
        failed();
      }
    },
    [active, awaitingUserReply, capabilityConfigConfirmed, capabilityNeedsConfig,
      isStreaming, onRequestConfigConfirm, onSend, onSendBlocked, sendDisabled, t],
  );

  const { board: taskBoard } = useTaskBoard();
  const linkedTaskIds = taskSessionId
    ? sessionTaskLinks(taskBoard, taskSessionId, workspaceId ?? "")?.task_ids ?? []
    : draftTaskIds;
  const taskPanelPending = useRef(false);
  useEffect(() => {
    // Let users finish selecting tasks before the viewer changes the layout.
    if (taskPanelPending.current && !spaceMenuOpen && !personaSelectorOpen) {
      taskPanelPending.current = false;
      onTasksLinked?.();
    }
  }, [spaceMenuOpen, personaSelectorOpen, onTasksLinked]);

  const hasReferences =
    !!linkedTaskIds.length ||
    !!attachments.length ||
    !!selectedBookReferences.length ||
    !!selectedReadingReferences.length ||
    !!selectedNotebookRecords.length ||
    !!selectedHistorySessions.length ||
    !!selectedAgentSessions.length ||
    !!selectedQuestionEntries.length ||
    !!selectedPersona ||
    !!selectedMemoryFiles.length;

  // `capabilityNeedsConfig && !capabilityConfigConfirmed` blocks send so the
  // user has to click *Confirm* in the right-side Activity panel first.
  // Clicking the send button while in this state surfaces the config card
  // (via `onRequestConfigConfirm`) instead of silently doing nothing.
  const isConfigBlocked = !awaitingUserReply && capabilityNeedsConfig && !capabilityConfigConfirmed;
  const hasIntent = hasContent || (!awaitingUserReply && hasReferences);
  // A turn paused on a question is technically still streaming, but the only
  // thing that can move it forward is the user's answer. Locking the composer
  // there made the interactive card the ONLY way to answer — and left the
  // learner with no way out at all if the card failed to render.
  const streamingBlocksSend = isStreaming && !awaitingUserReply;
  const sendState: SendState = streamingBlocksSend
    ? !onCancelStreaming ? "generating" : stopping ? "stopping" : "streaming"
    : submitting ? "submitting"
      : !hasIntent || sendDisabled && !onSendBlocked ? "idle"
        : sendDisabled || isConfigBlocked ? "blocked" : "ready";

  const handleStreamingSubmitAttempt = useCallback(() => {
    if (!streamingBlocksSend) return;
    setStreamingSubmitNotice(true);
    if (streamingNoticeTimer.current) clearTimeout(streamingNoticeTimer.current);
    streamingNoticeTimer.current = setTimeout(() => {
      streamingNoticeTimer.current = null;
      setStreamingSubmitNotice(false);
    }, 3200);
  }, [streamingBlocksSend]);

  useEffect(() => {
    if (!streamingBlocksSend) setStreamingSubmitNotice(false);
  }, [streamingBlocksSend]);

  useEffect(() => () => {
    if (streamingNoticeTimer.current) clearTimeout(streamingNoticeTimer.current);
  }, []);


  const spaceSelectionCounts: SpaceSelectionCounts = {
    attachments: attachments.length,
    knowledge: selectedKnowledgeBases.length,
    chatHistory: selectedHistorySessions.length,
    myAgents: selectedAgentSessions.length,
    books: selectedBookReferences.reduce(
      (total, ref) => total + ref.pages.length,
      0,
    ),
    reading: selectedReadingReferences.reduce(
      (total, reference) => total + reference.units.length,
      0,
    ),
    notebooks: selectedNotebookRecords.length,
    questionBank: selectedQuestionEntries.length,
    persona: selectedPersona ? 1 : 0,
    memory: selectedMemoryFiles.length,
  };
  // One selection summary for files, references, and conversation resources.
  const contextTreeItems: ContextTreeItem[] = [
    ...attachments.map((file, index): ContextTreeItem => ({key:`file-${index}`, icon:Paperclip, kind:t("Attach files"),label:file.filename,thumbnailUrl:file.type === "image" ? file.previewUrl : undefined,onClick:()=>onPreviewAttachment?.(index),onRemove:()=>onRemoveAttachment(index)})),
    ...selectedKnowledgeBases.map((id): ContextTreeItem => ({key:`kb-${id}`,icon:Database,kind:t("Knowledge"),label:knowledgeBases.find(kb=>knowledgeBaseRef(kb)===id)?.name || id,onRemove:()=>onToggleKB(id)})),
    ...(personaSelection ? [{key:"persona-scope",icon:UserRound,kind:t("Response style"),label:personaSelection,onRemove:()=>onPersonaSelectionChange?.("")}] : []),
    ...(selectedPartner ? [{ key: "partner-current", icon: UserRound, kind: t("Ask partner"), label: selectedPartner, onRemove: () => onSelectPartner?.(null) }] : []),
    ...(selectedPartnerGroup ? [{ key: "partner-group-current", icon: Users, kind: t("Organize partner discussion"), label: selectedPartnerGroup, onRemove: () => onSelectPartnerGroup?.(null) }] : []),
    ...(selectedAgent ? [{key:"collaborator-current",icon:Bot,kind:t("Ask subagent"),label:selectedAgent,onRemove:()=>onSelectAgent?.(null)}] : []),
    ...(resourceSelection?.skills || []).map((id): ContextTreeItem=>({key:`skill-${id}`,icon:Wand2,kind:t("Skills"),label:resourceCatalog?.skills.find(option=>option.id===id)?.name || id,onRemove:()=>onResourceSelectionChange?.({...resourceSelection!,skills:resourceSelection!.skills.filter(value=>value!==id)})})),
    ...(resourceSelection?.mcp || []).map((id): ContextTreeItem=>({key:`mcp-${id}`,icon:Plug,kind:t("MCP"),label:resourceCatalog?.mcp.find(option=>option.id===id)?.name || id,onRemove:()=>onResourceSelectionChange?.({...resourceSelection!,mcp:resourceSelection!.mcp.filter(value=>value!==id)})})),

    ...selectedBookReferences.map((book): ContextTreeItem => ({
      key: `book-${book.bookId}`,
      icon: BookOpen,
      kind: t("Book"),
      label: `${book.bookTitle} (${book.pages.length})`,
      onRemove: () => onRemoveBookReference(book.bookId),
    })),
    ...selectedReadingReferences.map((material): ContextTreeItem => ({
      key: `reading-${material.materialId}-r${material.revision}`,
      icon: BookMarked,
      kind: t("Reading"),
      label: `${material.materialTitle} (${material.units.length})`,
      onRemove: onRemoveReadingReference
        ? () => onRemoveReadingReference(material.materialId)
        : undefined,
    })),
    ...notebookReferenceGroups.map((group): ContextTreeItem => ({
      key: `nb-${group.notebookId}`,
      icon: BookOpen,
      kind: t("Notebook"),
      label: `${group.notebookName} (${group.count})`,
      onRemove: () => onRemoveNotebook(group.notebookId),
    })),
    ...selectedHistorySessions.map((session): ContextTreeItem => ({
      key: `hist-${session.sessionId}`,
      icon: MessageSquare,
      kind: t("Chat History"),
      label: session.title,
      onRemove: () => onRemoveHistory(session.sessionId),
    })),
    ...selectedAgentSessions.map((session): ContextTreeItem => ({
      key: `agent-${session.sessionId}`,
      icon: Bot,
      kind: t("My Agents"),
      label: session.title,
      onRemove: () => onRemoveAgent(session.sessionId),
    })),
    ...selectedQuestionEntries.map((entry): ContextTreeItem => ({
      key: `q-${entry.id}`,
      icon: ClipboardList,
      kind: t("Question Bank"),
      label: entry.question,
      onRemove: () => onRemoveQuestion(entry.id),
    })),
    ...(selectedPersona
      ? [
          {
            key: "persona",
            icon: UserRound,
            kind: t("Persona"),
            label: selectedPersona,
            onRemove: onClearPersona,
          } satisfies ContextTreeItem,
        ]
      : []),
    ...selectedMemoryFiles.map((file): ContextTreeItem => ({
      key: `mem-${file}`,
      icon: Brain,
      kind: t("Memory"),
      label: file === "summary" ? t("Summary") : t("Profile"),
      onRemove: () => onToggleMemoryFile(file),
    })),
  ];

  const handleSendButtonClick = useCallback(() => {
    if (streamingBlocksSend) {
      if (!onCancelStreaming || stopLocked.current) return;
      stopLocked.current = true;
      setStopping(true);
      void (async () => {
        try {
          await onCancelStreaming();
        } catch {
          notify(t("Cancel failed"), { tone: "error" });
        } finally {
          stopLocked.current = false;
          setStopping(false);
        }
      })();
      return;
    }
    if (hasIntent) doSend(inputHandleRef.current?.getValue().trim() ?? "");
  }, [doSend, hasIntent, streamingBlocksSend, onCancelStreaming, t]);

  const sendBusy = sendState === "submitting" || sendState === "stopping" || sendState === "generating";
  const sendLabel = sendState === "stopping" ? t("Cancelling…")
    : sendState === "streaming" ? t("Stop generating")
      : sendState === "generating" ? t("Generating")
      : sendState === "submitting" ? t(awaitingUserReply ? "Sending your answers…" : "Preparing")
        : awaitingUserReply ? t("Send answer") : t("Send");
  const sendTitle =
    sendState !== "blocked" ? sendLabel
      : sendDisabled ? sendBlockedHint ?? sendLabel
        : t("Confirm settings on the right to send.");
  const recorderLabel = recorder.state === "requesting" ? t("Cancel")
    : recorder.state === "recording" ? t("Stop recording")
      : recorder.state === "transcribing" ? t("Processing…") : t("Record voice");

  const toggleResource = useCallback(
    (kind: "skills" | "mcp", id: string) => {
      if (!onResourceSelectionChange) return;
      const current = resourceSelection ?? { skills: [], mcp: [] };
      const list = current[kind];
      onResourceSelectionChange({
        ...current,
        [kind]: list.includes(id)
          ? list.filter((value) => value !== id)
          : [...list, id],
      });
    },
    [onResourceSelectionChange, resourceSelection],
  );

  // Available selectors share one resource panel; omitted catalogs stay hidden.
  const selectedSkills = resourceSelection?.skills ?? [];
  const selectedMcp = resourceSelection?.mcp ?? [];
  const resourceItems: ComposerResourceItem[] = [];
  if (taskSessionId || onDraftTaskIdsChange) {
    resourceItems.push({
      key: "tasks",
      group: "Reference materials",
      label: t("tasks.linked"),
      icon: ClipboardList,
      count: linkedTaskIds.length,
      summary: linkedTaskIds.length ? `${linkedTaskIds.length} ${t("selected")}` : undefined,
      node: (
        <TaskLinkSelector
          sessionId={taskSessionId}
          workspaceId={workspaceId ?? ""}
          draftTaskIds={draftTaskIds}
          onDraftChange={onDraftTaskIdsChange}
          onLinked={() => {
            taskPanelPending.current = true;
          }}
        />
      ),
    });
  }
  if (onToggleKB) {
    resourceItems.push({
      key: "knowledge",
      group: "Reference materials",
      summary: selectedKnowledgeBases.length
        ? `${selectedKnowledgeBases.length} ${t("selected")}`
        : knowledgeBases.length > 0
          ? t("Default")
          : t("No KB"),
      onClear: selectedKnowledgeBases.length
        ? () => [...selectedKnowledgeBases].forEach(onToggleKB)
        : undefined,
      label: t("Knowledge"),
      icon: Database,
      count: selectedKnowledgeBases.length,
      node: (
        <KnowledgeSelector
          knowledgeBases={knowledgeBases}
          selected={selectedKnowledgeBases}
          onToggle={onToggleKB}
          embedded
        />
      ),
    });
  }
  if (onPersonaSelectionChange) {
    resourceItems.push({
      key: "persona",
      group: "Answer preferences",
      summary: personaSelection || t("Default"),
      onClear: () => onPersonaSelectionChange(""),
      label: t("Response style"),
      icon: UserRound,
      count: personaSelection ? 1 : 0,
      node: (
        <PersonaSelector
          value={personaSelection ?? ""}
          onChange={onPersonaSelectionChange}
          embedded
        />
      ),
    });
  }
  if (onResourceSelectionChange && (resourceCatalog?.skills.length ?? 0) > 0) {
    resourceItems.push({
      key: "skills",
      group: "Tools",
      summary: selectedSkills.length
        ? `${selectedSkills.length} ${t("selected")}`
        : t("Workspace default"),
      resetLabel: t("Use workspace default"),
      onClear: () =>
        onResourceSelectionChange({ skills: [], mcp: selectedMcp }),
      label: t("Skills"),
      icon: Wand2,
      count: selectedSkills.length,
      node: (
        <ResourceSelector
          kind="skills"
          options={resourceCatalog?.skills ?? []}
          selected={selectedSkills}
          onToggle={(id) => toggleResource("skills", id)}
          embedded
        />
      ),
    });
  }
  return (
    <div
      ref={composerRef}
      className={`relative ${spaceMenuOpen || personaSelectorOpen ? "z-[61]" : "z-20"} mx-auto w-full max-w-[960px] shrink-0 ${compact ? "px-3" : "px-4 sm:px-6"} ${hasMessages ? "pt-1" : ""}`}
      style={{
        // Space the soft keyboard does not remove from the layout viewport
        // (iOS Safari ignores interactive-widget=resizes-content) gets added
        // back as padding so the box stays above it instead of under it.
        paddingBottom: `calc(${compact ? "0.75rem" : "1.25rem"} + ${keyboardInset}px)`,
      }}
    >
      {hasMessages && (
        <div className="pointer-events-none absolute inset-x-0 top-0 h-6 bg-gradient-to-b from-transparent to-[var(--background)]/72" />
      )}

      <div className="relative">
        <div
          className={`${styles.surface} relative rounded-[26px] border bg-[var(--card)] shadow-[0_1px_2px_rgba(0,0,0,0.025),0_10px_28px_-10px_rgba(0,0,0,0.08)] transition-colors ${
            dragging
              ? "border-[var(--primary)] bg-[var(--primary)]/[0.03]"
              : "border-[var(--border)]/55"
          }`}
          onDragEnter={onDragEnter}
          onDragLeave={onDragLeave}
          onDragOver={onDragOver}
          onDrop={onDrop}
          data-drag-counter={dragCounter.current}
        >
          {dragging && (
            <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center rounded-[26px] border-2 border-dashed border-[var(--primary)]/50 bg-[var(--primary)]/[0.04]">
              <div className="flex flex-col items-center gap-1 text-[var(--primary)]">
                <Paperclip size={22} strokeWidth={1.6} />
                <span className="text-[13px] font-medium">
                  {t("Drop files here")}
                </span>
                <span className="text-[11px] text-[var(--primary)]/70">
                  {t("Images, Office docs, code & text")}
                </span>
              </div>
            </div>
          )}

          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept={ATTACHMENT_ACCEPT}
            onChange={handleFileInputChange}
            className="hidden"
            aria-hidden="true"
            tabIndex={-1}
          />

          {inputHeader}
          <SelectedResources items={contextTreeItems}/>
          <AttachmentProcessingStatus items={attachmentProcessing} />
          <ComposerInput
            ref={inputHandleRef}
            textareaRef={textareaRef}
            isVisualizeMode={isVisualizeMode}
            isStreaming={streamingBlocksSend || submitting}
            canSendEmpty={hasReferences && !awaitingUserReply}
            onSend={doSend}
            onStreamingSubmitAttempt={handleStreamingSubmitAttempt}
            onInputChange={handleInputChange}
            onPaste={onPaste}
            connectedAgents={[]}
            selectedAgent={selectedAgent}
            onSelectAgent={onSelectAgent}
            selectedCounts={spaceSelectionCounts}
            knowledgeAvailable={false}
            personaAvailable={!onPersonaSelectionChange}
            onSelectAttach={handlePickFiles}
            agentsAvailable={agentsAvailable}
            onSelectNotebookPicker={onSelectNotebookPicker}
            onSelectBookPicker={onSelectBookPicker}
            onSelectReadingPicker={onSelectReadingPicker}
            onSelectHistoryPicker={onSelectHistoryPicker}
            onSelectAgentsPicker={onSelectAgentsPicker}
            onSelectQuestionBankPicker={onSelectQuestionBankPicker}
            onSelectPersonaPicker={onSelectPersonaPicker}
            onSelectMemoryPicker={onSelectMemoryPicker}
            onOpenPersonaSelector={
              onPersonaSelectionChange && onPersonaSelectorOpenChange
                ? () => onPersonaSelectorOpenChange(true)
                : undefined
            }
            replyLanguageOverride={replyLanguageOverride}
            replyLanguageOptions={replyLanguageOptions}
            replyLanguageDefaultLabel={replyLanguageDefaultLabel}
            replyLanguageDisabled={replyLanguageDisabled}
            onReplyLanguageChange={onReplyLanguageChange}
            languagePickerBelow={!hasMessages}
            placeholder={inputPlaceholder}
            placeholderCompletion={inputPlaceholderCompletion}
            minHeight={hasMessages ? 28 : shortViewport ? 36 : compact || agendaOnly ? 42 : 64}
          />

          {streamingSubmitNotice && streamingBlocksSend && (
            <div role="status" className="px-4 pb-2 text-[11px] text-[var(--muted-foreground)]">
              {t("Still replying. Wait a moment, or stop the current answer first.")}
            </div>
          )}

          {draftConflict && (
            <div role="alert" className="px-4 pb-2 text-xs text-[var(--muted-foreground)]">
              {t("A newer draft was saved in another tab. Copy your changes, then reload.")}
            </div>
          )}
          {missingDraftNames.length > 0 && (
            <div role="alert" className="break-words px-4 pb-2 text-xs text-[var(--muted-foreground)]">
              {t("Some draft attachments could not be restored. Reattach them before sending.")}{" "}
              {missingDraftNames.join(", ")}
              <button type="button" className="ml-2 min-h-9 px-1 underline" onClick={() => {
                forgetMissingFiles();
                markDraftEdited();
                void saveDraftRef.current?.().catch(() => {});
              }}>{t("Dismiss")}</button>
            </div>
          )}
          {attachmentError && (
            <div role="alert" className="px-4 pb-2 text-[11px] text-red-600 dark:text-red-400">
              {attachmentError}
            </div>
          )}

          {recorder.error && (
            <div role="alert" className="px-4 pb-2 text-[11px] text-red-600 dark:text-red-400">
              <span role="alert">{t(recorder.error)}</span>
              <button type="button" onClick={recorder.clearError} className="ml-2 min-h-9 px-1 underline">{t("Dismiss")}</button>
            </div>
          )}

          <div className="px-3 pb-2 pt-0.5">
            <div className={styles.toolbar}>
              <div className={agendaOnly ? undefined : styles.context}>
                {!agendaOnly && showCapabilityChip && capabilities.length > 1 && (
                  <div className="relative min-w-0 max-w-full" onKeyDown={(event) => {
                    if (!capMenuOpen || event.key !== "Escape") return;
                    event.preventDefault();
                    event.stopPropagation();
                    onSetCapMenuOpen(false);
                    capBtnRef.current?.focus({ preventScroll: true });
                  }}>
                    <Tooltip label={t(activeCap.label)} suppressed={capMenuOpen} side="top">
                      <button
                        ref={capBtnRef}
                        type="button"
                        data-composer-action
                        aria-expanded={capMenuOpen}
                        aria-controls={capMenuOpen ? capabilityMenuId : undefined}
                        onClick={() => onSetCapMenuOpen((v) => !v)}
                        aria-label={t(activeCap.label)}
                        className={`inline-flex h-8 max-w-full items-center rounded-lg px-2 text-[14px] font-medium transition-colors ${
                          capMenuOpen
                            ? "bg-[var(--primary)]/10 text-[var(--primary)]"
                            : "text-[var(--foreground)] hover:bg-[var(--muted)]/55"
                        }`}
                      >
                        <CapIcon size={16} strokeWidth={1.7} className="shrink-0" />
                        <span className="ml-1.5 inline-flex min-w-0 items-center gap-1.5 whitespace-nowrap">
                          <span className="min-w-0 truncate">{t(activeCap.label)}</span>
                          <ChevronDown size={13} strokeWidth={2} className={`shrink-0 transition-transform motion-reduce:transition-none ${capMenuOpen ? "rotate-180" : ""}`} />
                        </span>
                      </button>
                    </Tooltip>

                    {capMenuOpen && (
                      <div
                        ref={capMenuRef}
                        id={capabilityMenuId}
                        className="dt-popup-up absolute bottom-full left-0 z-50 mb-1.5 max-h-[min(21rem,50dvh)] w-[min(16.25rem,calc(100cqw-1.5rem))] overflow-y-auto overscroll-contain rounded-xl border border-[var(--border)] bg-[var(--popover)] py-1 shadow-lg"
                      >
                        {capabilities
                          .filter((cap) => !cap.secondary)
                          .map((cap) => (
                            <CapMenuItem
                              key={cap.value}
                              cap={cap}
                              selected={activeCap.value === cap.value}
                              onSelect={handleSelectCapability}
                            />
                          ))}
                        {(() => {
                          const loopCaps = capabilities.filter(
                            (cap) => cap.secondary,
                          );
                          if (loopCaps.length === 0) return null;
                          const loopSelected = loopCaps.some(
                            (cap) => cap.value === activeCap.value,
                          );
                          return (
                            <div className="border-t border-[var(--border)]">
                              <button
                                type="button"
                                aria-expanded={moreCapsOpen}
                                aria-controls={moreCapabilitiesId}
                                onClick={() => setMoreCapsOpen((open) => !open)}
                                className={`flex w-full items-center gap-2.5 px-3 py-1.5 text-left transition-colors ${
                                  moreCapsOpen
                                    ? "bg-[var(--muted)]/45"
                                    : "hover:bg-[var(--muted)]/45"
                                } ${
                                  loopSelected && !moreCapsOpen
                                    ? "bg-[var(--primary)]/[0.06]"
                                    : ""
                                }`}
                              >
                                <Sparkles
                                  size={15}
                                  strokeWidth={1.7}
                                  className={`shrink-0 ${loopSelected ? "text-[var(--primary)]" : "text-[var(--muted-foreground)]"}`}
                                />
                                <span className="min-w-0 flex-1 text-[12.5px] font-medium leading-snug text-[var(--foreground)]">
                                  {t("More Capabilities")}
                                </span>
                                <ChevronDown
                                  size={14}
                                  strokeWidth={2}
                                  className={`shrink-0 text-[var(--muted-foreground)] transition-transform motion-reduce:transition-none ${moreCapsOpen ? "rotate-180" : ""}`}
                                />
                              </button>
                              <div id={moreCapabilitiesId} hidden={!moreCapsOpen}>
                                {moreCapsOpen && loopCaps.map((cap) => (
                                    <CapMenuItem
                                      key={cap.value}
                                      cap={cap}
                                      selected={activeCap.value === cap.value}
                                      onSelect={handleSelectCapability}
                                    />
                                ))}
                              </div>
                            </div>
                          );
                        })()}
                      </div>
                    )}
                  </div>
                )}

                {!agendaOnly && (
                  <Tooltip label={t("Attach files")} side="top">
                    <button
                      type="button"
                      aria-label={t("Attach files")}
                      onClick={handlePickFiles}
                      className={`${styles.actionButton} inline-grid place-items-center rounded-lg text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]`}
                    >
                      <Paperclip size={17} strokeWidth={1.8} aria-hidden="true" />
                    </button>
                  </Tooltip>
                )}

                {!agendaOnly && onSelectWorkspace ? (
                  <WorkspacePill
                    workspaces={workspaces}
                    workspaceId={workspaceId}
                    onSelect={onSelectWorkspace}
                    disabled={isStreaming || workspacePending}
                    readOnly={hasMessages}
                    error={workspaceError}
                  />
                ) : null}

                {!agendaOnly && onSelectCourse ? (
                  <RailSlot
                    onClear={courseId ? () => onSelectCourse("") : undefined}
                    clearLabel={t("Clear course")}
                  >
                    <CoursePill
                      courses={courses}
                      courseId={courseId}
                      onSelect={onSelectCourse}
                      // The binding is editable for the whole conversation, so
                      // the picker also stays open while unbound: "Pick a
                      // course" is how a general chat gains course citations
                      // without leaving the page.
                      needsCourse={activeCap.value === "course_study" || !courseId}
                    />
                  </RailSlot>
                ) : null}

                {!agendaOnly && (
                  <ComposerResources
                    selectedCount={contextTreeItems.length}
                    items={resourceItems}
                    open={spaceMenuOpen || Boolean(personaSelectorOpen)}
                    onOpenChange={(open) => {
                      onSetSpaceMenuOpen(open);
                      if (!open) onPersonaSelectorOpenChange?.(false);
                    }}
                    requestedKey={personaSelectorOpen ? "persona" : undefined}
                    onBack={() => {
                      if (personaSelectorOpen) {
                        onSetSpaceMenuOpen(true);
                        onPersonaSelectorOpenChange?.(false);
                      }
                    }}
                    triggerRef={spaceBtnRef}
                    panelRef={spaceMenuRef}
                    materials={(query, dismiss) => (
                      <ChatSpaceMenu
                        variant="resources"
                        query={query}
                        selectedCounts={spaceSelectionCounts}
                        knowledgeAvailable={false}
                        personaAvailable={!onPersonaSelectionChange}
                        agentsAvailable={agentsAvailable}
                        readingAvailable={Boolean(onSelectReadingPicker)}
                        onSelectItem={(key) => {
                          dismiss();
                          if (key === "chat_history")
                            onSelectHistoryPicker();
                          else if (key === "my_agents") onSelectAgentsPicker();
                          else if (key === "books") onSelectBookPicker();
                          else if (key === "reading") onSelectReadingPicker?.();
                          else if (key === "notebooks") onSelectNotebookPicker();
                          else if (key === "question_bank")
                            onSelectQuestionBankPicker();
                          else if (key === "persona") onSelectPersonaPicker();
                          else if (key === "memory") onSelectMemoryPicker();
                        }}
                      />
                    )}
                  />
                )}

              </div>

              <div className={styles.actions}>
                {!agendaOnly && <ModelSelector
                  options={llmOptions}
                  activeDefault={activeLLMDefault}
                  value={llmSelection}
                  loading={llmOptionsLoading}
                  error={llmOptionsError}
                  onChange={onSelectLLM}
                  onRefresh={onRefreshLLMOptions}
                  composer
                />}

                {usageVisible && contextBudget && !agendaOnly ? <ContextBudgetChip budget={contextBudget} /> : null}

                {!agendaOnly && <Tooltip
                  label={recorderLabel}
                  description={recorder.error ? t(recorder.error) : undefined}
                  side="top"
                >
                  <button
                    type="button"
                    onClick={recorder.toggle}
                    disabled={recorder.state === "transcribing" || (isStreaming && recorder.state === "idle")}
                    className={`${styles.actionButton} relative me-1 inline-grid min-h-9 min-w-9 place-items-center rounded-[10px] transition-colors disabled:opacity-40 ${
                      recorder.state === "recording"
                        ? "bg-red-500/15 text-red-500"
                        : "text-[var(--muted-foreground)] hover:bg-[var(--muted)]/55 hover:text-[var(--foreground)]"
                    }`}
                    aria-label={recorderLabel}
                  >
                    {recorder.state === "recording" && (
                      <span className="pointer-events-none absolute inset-0 rounded-[10px] border border-red-500/40" />
                    )}
                    {recorder.state === "transcribing" || recorder.state === "requesting" ? (
                      <Loader2
                        size={16}
                        strokeWidth={1.9}
                        className="animate-spin motion-reduce:animate-none"
                      />
                    ) : (
                      <Mic size={16} strokeWidth={1.9} />
                    )}
                  </button>
                </Tooltip>}
                <span className="sr-only" role="status">
                  {recorder.state === "requesting" ? t("Waiting…") : recorder.state === "transcribing" ? recorderLabel : ""}
                </span>

                {/* The thing you press is the thing that's working is the
                    thing you press to stop — one element for the whole turn,
                    so the button never swaps out from under the cursor at the
                    moment of the click. The glyph crossfades arrow→square in
                    place (both stacked in the same grid cell) and the progress
                    ring moves to the perimeter, where it can spin without
                    fighting the square for the same space. */}
                <Tooltip label={sendTitle} side="top">
                  <button
                    type="button"
                    onClick={handleSendButtonClick}
                    disabled={sendState === "idle"}
                    aria-disabled={sendBusy || undefined}
                    className={`${styles.actionButton} motion-press relative inline-grid place-items-center rounded-full ${SEND_STATE_CLASS[sendState]}`}
                    aria-label={sendLabel}
                  >
                    {sendState === "streaming" && (
                      // Outside the fill, so "still working" reads at a glance
                      // and dims on hover to hand the control back as "stop".
                      <span aria-hidden="true" className="pointer-events-none absolute -inset-[3px] rounded-full border-2 border-[color-mix(in_srgb,var(--primary)_15%,transparent)] border-t-[var(--primary)] animate-spin motion-reduce:animate-none" />
                    )}
                    <ArrowUp
                      aria-hidden="true"
                      size={16}
                      strokeWidth={2.5}
                      className={`${styles.actionGlyph} ${sendState === "streaming" || sendBusy ? "opacity-0" : "opacity-100"}`}
                    />
                    <Square
                      aria-hidden="true"
                      size={10}
                      strokeWidth={2.6}
                      className={`${styles.actionGlyph} fill-current ${sendState === "streaming" ? "opacity-100" : "opacity-0"}`}
                    />
                    {sendBusy && <Loader2 aria-hidden="true" size={16} className={`${styles.actionGlyph} animate-spin motion-reduce:animate-none`} />}
                  </button>
                </Tooltip>
                <span className="sr-only" role="status">{sendBusy ? sendLabel : ""}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
});
