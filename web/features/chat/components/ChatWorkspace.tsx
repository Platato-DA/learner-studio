// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { COMMAND_CONFIRMATION_FAILED } from "@/features/chat/transport/command-delivery";
import { CourseFollowUpChips } from "@/features/chat/components/CourseFollowUpChips";
import { CourseScopeNotice } from "@/components/chat/home/CourseScopeNotice";
import { BrandMark } from "@/components/common/LearnerBrand";
import { useStudioCardContext } from "@/features/learner-studio/canvas/useStudioCardContext";
import { useTaskBoard } from "@/lib/task-board-store";
import { resolveLearnerTaskLaunch } from "@/lib/learner-chat-launch";
import {
  AGENDA_SCOPE, GENERAL_SCOPE, STUDY_AGENDA, composerScope, courseScope, scopedCourseId,
  flushConversationDraft, planStudioScopeSwitch, recentStudySessions, shouldWriteStudioSessionUrl, studioConversationHref, studioDraftSlot, studioReturnPath, studioStateScope,
  type AgendaView,
} from "@/lib/studio-conversation";
import { apiFetch, apiUrl } from "@/lib/api";
import { canonicalSessionScope } from "@/lib/studio-conversation";
import { buildVisiblePath } from "@/lib/message-branches";
import type { CourseCitation } from "@/lib/course-citations";
import { shouldSubmitOnEnter } from "@/lib/composer-keyboard";
import type { AskPort } from "@/lib/workbench-entry";
import type { ChatBench } from "./ActivityRail";
import type { CourseLabInput } from "../model/start-turn";
import { deskDraftSlot, firstSessionHref, positiveParam } from "@/lib/workbench-routes";
import { courseWorkbenchHref } from "@/lib/study-desk-routes";
import { questionDraftSlot } from "@/lib/learner-composer";
import { saveWorkspaceDraft } from "@/lib/workspace-drafts";
import { openSampleSpace } from "@/lib/sample-spaces-api";
import { sameLLMSelection } from "@/lib/llm-options";
import { listCourseMaterials } from "@/lib/course-materials-api";
import { pickFirstCitation } from "@/features/learner-studio/first-citation";
import { CHAT_SCROLL_FADE, settledAnswerScrollTop } from "@/features/chat/components/settled-answer-anchor";
import { StudioChatControls } from "./StudioChatControls";

import { ResourceReuseContext, useResourceReusePolicy } from "@/components/chat/home/ResourceReuse";
import { retainedKnowledgeBases, unsubmittedSelections } from "@/lib/resource-reuse";
import { knowledgeBaseRef } from "@/lib/knowledge-helpers";
import { activeWorkspaceId, scopedUrl } from "@/lib/workspace-scope";
import { recoveryIdentitySettledEpoch, recoveryPrincipal, recoveryPrincipalEpoch, RECOVERY_PRINCIPAL_CHANGED } from "@/lib/recovery-principal";
import { CourseLearningPanel, TeachingModeControl } from "@/features/learner-studio/CourseLearningPanel";
import { OnDemandModelConnection } from "@/features/learner-studio/OnDemandModelConnection";
import { modelSetupV1Enabled } from "@/lib/model-setup-flag";
import { useStudioCourses } from "@/features/learner-studio/shared";
import { selectLearningCard, type LearningCard } from "@/features/learner-studio/workbench-card";
import { type TeachingMode, useWorkbenchCopy } from "@/features/learner-studio/workbench-copy";

import { useOnlineStatus } from "@/hooks/useOnlineStatus";
import { useChatWorkspaces } from "@/hooks/useChatWorkspaces";
import { useComposerResources } from "@/hooks/useComposerResources";
import { useWorkspaceBinding } from "@/hooks/useWorkspaceBinding";
import { useSearchParams } from "next/navigation";
import dynamic from "next/dynamic";
import {
  type KeyboardEvent,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { useChatRouteSession } from "@/features/chat/controllers/useChatRouteSession";
import { waitForReplyLanguageSave } from "@/features/chat/controllers/reply-language-save";

import {
  AlertCircle,
  GraduationCap,
  NotebookPen,
  PenLine,
  type LucideIcon,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import type { SelectedRecord } from "@/lib/notebook-selection-types";
import type { SelectedHistorySession } from "@/components/chat/HistorySessionPicker";
import type { SelectedQuestionEntry } from "@/components/chat/QuestionBankPicker";
import ChatComposer from "@/components/chat/home/ChatComposer";
import { ChatMessageList } from "@/features/chat/messages";
import { TurnNavigator } from "@/components/chat/home/TurnNavigator";
import SessionLoadingView from "@/components/chat/home/SessionLoadingView";
import {
  SESSION_LOAD_TIMEOUT_MS,
  shouldSurfaceLoadFailure,
} from "@/lib/session-load";
import StarterSuggestions from "@/components/chat/home/StarterSuggestions";
import { buildSessionActivity } from "@/components/chat/home/SessionActivityPanel";
import Tooltip from "@/shared/ui/Tooltip";
import SessionViewerPanel, {
  type SessionViewerPanelHandle,
} from "@/components/chat/home/LazySessionViewerPanel";
import {
  QuizFollowupProvider,
  useQuizFollowupController,
} from "@/context/QuizFollowupContext";
import {
  GeogebraTabProvider,
  useGeogebraTabOpener,
} from "@/context/GeogebraTabContext";
import { BookmarkPlus, ChevronRight, Download, FolderOpen, PanelRight } from "lucide-react";
import Link from "next/link";
import {
  useChatStateAdapter,
  type MessageAttachment,
} from "@/features/chat/ChatStateAdapter";
import { useAppShell } from "@/context/AppShellContext";
import {
  RESPONSE_LANGUAGE_OPTIONS,
  readStoredResponseLanguage,
} from "@/context/app-shell-storage";

import type { FilePreviewSource } from "@/components/chat/preview/previewerFor";
import type { LLMSelection, StreamEvent } from "@/features/chat/model/protocol";
import { selectAttachmentProcessing } from "@/features/chat/selectors/attachment-processing";
import {
  extractBase64FromDataUrl,
  readFileAsDataUrl,
} from "@/lib/file-attachments";
import {
  fileToPendingAttachment,
  selectAttachmentFiles,
  type PendingAttachment,
} from "@/features/chat/controllers/pending-attachments";
import { readChatLaunchIntent } from "@/lib/chat-launch-intent";
import { useAttachmentLimits } from "@/lib/attachment-limits";
import {
  hasPendingAskUser,
  hasPendingUserCard,
  REPLY_SENT_AS_NEW_MESSAGE,
} from "@/lib/ask-user-state";
import { notify } from "@/lib/notifications";
import { copyText } from "@/lib/clipboard";
import { useChatAutoScroll } from "@/hooks/useChatAutoScroll";
import { useContextBudget } from "@/hooks/useContextBudget";
import { useMeasuredHeight } from "@/hooks/useMeasuredHeight";
import { useSetupSync } from "@/hooks/useSetupSync";
import { consumePendingPrompt } from "@/lib/pending-prompt";
import {
  DEFAULT_QUIZ_CONFIG,
  buildQuizWSConfig,
  type DeepQuestionFormConfig,
} from "@/lib/quiz-types";
import {
  DEFAULT_VISUALIZE_CONFIG,
  buildVisualizeWSConfig,
  type VisualizeFormConfig,
} from "@/lib/visualize-types";
import {
  buildResearchWSConfig,
  createEmptyResearchConfig,
  validateResearchConfig,
  type DeepResearchFormConfig,
} from "@/lib/research-types";
import { listKnowledgeBases } from "@/features/knowledge/api/catalog";
import { useLLMOptions } from "@/hooks/useLLMOptions";
import {
  getEnabledOptionalTools,
  invalidateEnabledOptionalToolsCache,
} from "@/lib/tools-settings";
import {
  ALL_TOOLS,
  getChatCapability,
  type ToolName,
} from "@/features/capabilities/presentation";
import { useCapabilityCatalog } from "@/features/capabilities/useCapabilityCatalog";
import { browserStorage } from "@/shared/storage";
import { downloadChatMarkdown } from "@/lib/chat-export";
import { courseEvidenceLabels } from "@/lib/course-citations";
import { buildChatOutline, scrollToChatTurn } from "@/lib/chat-outline";
import { buildConversationNotebookSave } from "@/lib/conversation-notebook-save";
import { isPlaceholderSessionTitle } from "@/lib/session-title";
import type { SpaceMemoryFile } from "@/lib/space-items";
import {
  selectedBooksToPayload,
  type SelectedBookReference,
} from "@/lib/book-references";
import {
  selectedReadingsToPayload,
  type SelectedReadingReference,
} from "@/lib/reading-references";
import {
  normalizeSelectedText,
  textFromDomSelection,
  type SelectionTutorContext,
} from "@/lib/selection-tutor";

const FilePreviewDrawer = dynamic(() => import("@/components/chat/preview/FilePreviewDrawer"), { ssr: false });
const NotebookRecordPicker = dynamic(
  () => import("@/components/notebook/NotebookRecordPicker"),
  {
    ssr: false,
  },
);
const HistorySessionPicker = dynamic(
  () => import("@/components/chat/HistorySessionPicker"),
  {
    ssr: false,
  },
);
const MyAgentsPicker = dynamic(
  () => import("@/components/chat/MyAgentsPicker"),
  {
    ssr: false,
  },
);
const QuestionBankPicker = dynamic(
  () => import("@/components/chat/QuestionBankPicker"),
  {
    ssr: false,
  },
);
const MemoryPicker = dynamic(() => import("@/components/chat/MemoryPicker"), {
  ssr: false,
});
const BookReferencePicker = dynamic(
  () => import("@/components/chat/BookReferencePicker"),
  {
    ssr: false,
  },
);
const ReadingReferencePicker = dynamic(
  () => import("@/components/chat/ReadingReferencePicker"),
  {
    ssr: false,
  },
);
const SaveToNotebookModal = dynamic(
  () => import("@/components/notebook/SaveToNotebookModal"),
  {
    ssr: false,
  },
);
// Activity-panel config card hosts the capability-specific form (Quiz /
// Animator / Visualize / Research). Lazy-loaded so capabilities that
// don't need a form (Chat / Solve) don't ship the form JS.
const CapabilityConfigCard = dynamic(
  () => import("@/components/chat/home/CapabilityConfigCard"),
  {
    ssr: false,
  },
);
const QuizConfigPanel = dynamic(
  () => import("@/components/quiz/QuizConfigPanel"),
  { ssr: false },
);
const VisualizeConfigPanel = dynamic(
  () => import("@/components/visualize/VisualizeConfigPanel"),
  {
    ssr: false,
  },
);
const ResearchConfigPanel = dynamic(
  () => import("@/components/research/ResearchConfigPanel"),
  {
    ssr: false,
  },
);

/* ------------------------------------------------------------------ */
/*  Type & data definitions                                           */
/* ------------------------------------------------------------------ */

interface KnowledgeBase {
  name: string;
  is_default?: boolean;
  metadata?: {
    /** Connected-source kind, e.g. "obsidian" | "subagent". */
    type?: string;
    /** Backend of a connected subagent: "claude_code" | "codex" | "partner". */
    agent_kind?: string;
    rag_provider?: string;
  };
  statistics?: {
    rag_provider?: string;
  };
}

/* ------------------------------------------------------------------ */
/*  Helpers                                                           */
/* ------------------------------------------------------------------ */

function subscribePrefillAccount(listener: () => void) {
  window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);
  return () => window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);
}

/* ------------------------------------------------------------------ */
/*  Chat page                                                         */
/* ------------------------------------------------------------------ */

const ChatActivity = dynamic(() => import("./ActivityRail").then(m => m.ChatActivity), { ssr: false });
const ChatWorkbench = dynamic(() => import("./ActivityRail").then(m => m.ChatWorkbench), { ssr: false });

export default function ChatWorkspace({ embedded = false, onClose, deskLibrary, onAskPort }: { embedded?: boolean; onClose?: () => void; deskLibrary?: string; onAskPort?: (port: AskPort | null) => void } = {}) {
  const { router, sessionId: routeSessionId } = useChatRouteSession();
  const searchParams = useSearchParams();
  const sessionIdParam = embedded ? searchParams.get("conversation")?.trim() || null : routeSessionId;
  const fromStudio = embedded || searchParams.get("from") === "studio";
  const launchSearch = searchParams.toString();
  const requestedWorkspaceId = searchParams.get("dt_workspace") ?? searchParams.get("workspace") ?? null;
  const requestedTaskId = searchParams.get("task")?.trim() || null;
  const cardRef = fromStudio ? searchParams.get("card") : null;
  const returnTo = fromStudio ? studioReturnPath(searchParams.get("return")) : undefined;
  const returnAnswerId = positiveParam(searchParams, "answer") ?? 0;
  const requestedScope = searchParams.get("scope") || "";
  const requestedCourseId = requestedTaskId ? null
    : searchParams.get("course")?.trim() || scopedCourseId(requestedScope) || null;
  const requestedStudyScope = requestedCourseId ? courseScope(requestedCourseId)
    : requestedScope === AGENDA_SCOPE && !requestedTaskId ? AGENDA_SCOPE : GENERAL_SCOPE;
  const opensAgenda = fromStudio && requestedStudyScope === AGENDA_SCOPE && !requestedCourseId && !requestedTaskId;
  const prefillAccountEpoch = useSyncExternalStore(subscribePrefillAccount, recoveryPrincipalEpoch, () => 0);
  const offline = !useOnlineStatus();
  const { t } = useTranslation();
  const {
    capabilities,
    visibleCapabilities,
    isLoading: isCapabilityCatalogLoading,
  } = useCapabilityCatalog();
  const { setActiveSessionId, language: appLanguage } = useAppShell();

  const {
    state,
    setTools,
    setCapability,
    configureSession,
    setKBs,
    setLLMSelection,
    setPersonaSelection,
    setResourceSelection,
    setReplyLanguageOverride,
    sendMessage,
    cancelStreamingTurn,
    submitUserReply,
    regenerateLastMessage,
    resendLastMessage,
    deleteTurn,
    discardFailedSubmission,
    retryFailedSubmission,
    editMessage,
    switchBranch,
    newSession,
    loadSession,
    showCachedSession,
    loadMessageTrace,
    releaseMessageTrace,
    renameSessionTitle,
    setCourseId,
  } = useChatStateAdapter();

  const entrySessionId = useRef(state.sessionId);
  const [replyLanguageSavingKey, setReplyLanguageSavingKey] = useState<string | null>(null);
  const replyLanguageSaveRef = useRef<{ key: string; pending: Promise<void> } | null>(null);
  const handleReplyLanguageChange = useCallback((value: string) => {
    const language = value || null;
    const key = state.sessionKey;
    const pending = setReplyLanguageOverride(language);
    replyLanguageSaveRef.current = { key, pending };
    setReplyLanguageSavingKey(key);
    void pending
      .catch((error: unknown) => {
        notify(error instanceof Error ? error.message : t("Action failed"));
      })
      .finally(() => {
        if (replyLanguageSaveRef.current?.pending === pending) {
          replyLanguageSaveRef.current = null;
          setReplyLanguageSavingKey(null);
        }
      });
  }, [setReplyLanguageOverride, state.sessionKey, t]);

  const resourceReuse = useResourceReusePolicy(state.sessionKey || "draft", state.messages[0]?.id);
  const [knowledgeBases, setKnowledgeBases] = useState<KnowledgeBase[]>([]);
  const [knowledgeBasesLoaded, setKnowledgeBasesLoaded] = useState(false);
  const availableKbNames = useMemo(
    () => new Set(knowledgeBases.map(knowledgeBaseRef)),
    [knowledgeBases],
  );
  // Sent-message reference chips show the readable KB name; the snapshot
  // stores the qualified ref, so the label is resolved through this map.
  const kbDisplayNames = useMemo(
    () => Object.fromEntries(knowledgeBases.map((kb) => [knowledgeBaseRef(kb), kb.name])),
    [knowledgeBases],
  );
  // A connected agent to preselect once it loads, from `?agent=<name>` on the
  // URL (the partner list page links here to drop straight into a chat with a
  // partner). Captured once at first client render — the URL is rewritten to
  // `/chat/<sessionId>` as soon as the new session is created, dropping the
  // query — so we can't read it later from the live search params.
  const pendingAgentRef = useRef<string | null | undefined>(undefined);
  if (pendingAgentRef.current === undefined) {
    pendingAgentRef.current =
      typeof window === "undefined"
        ? null
        : new URLSearchParams(window.location.search).get("agent");
  }
  // Which course this conversation belongs to. Lives in chat state (not a
  // one-shot ref) because the binding is now visible and changeable in the
  // composer for the whole life of the conversation, not only on the turn that
  // created it: a `?course=` link seeds it, the pill edits it, and the server's
  // session preferences are the truth whenever an existing session is opened.
  const courseId = state.courseId;
  const workspaceMatchesRoute = requestedWorkspaceId === null || (state.workspaceId || "") === requestedWorkspaceId;
  const waitingForSessionBinding = Boolean(sessionIdParam && (state.sessionId !== sessionIdParam || !workspaceMatchesRoute));
  const agendaChat = waitingForSessionBinding ? requestedStudyScope === AGENDA_SCOPE
    : state.activeCapability === STUDY_AGENDA || (!sessionIdParam && opensAgenda);
  const studioChat = fromStudio || Boolean(sessionIdParam && agendaChat);
  const scopeUnknown = waitingForSessionBinding && !requestedCourseId &&
    requestedScope !== AGENDA_SCOPE && requestedScope !== GENERAL_SCOPE;
  const studyScope = composerScope({ requested: requestedStudyScope, task: Boolean(requestedTaskId),
    course: courseId, agenda: agendaChat, selected: workspaceMatchesRoute ? state.sessionId : null, route: sessionIdParam });
  const stagedDraft = searchParams.get("draft");
  const draftSlot = deskLibrary && sessionIdParam ? deskDraftSlot(deskLibrary, sessionIdParam, stagedDraft)
    : questionDraftSlot(stagedDraft) ?? (studioChat ? studioDraftSlot(studyScope, cardRef) : undefined);
  const workbenchCopy = useWorkbenchCopy();
  const [teachingChoice, setTeachingChoice] = useState<{ courseId: string; mode: TeachingMode | null } | null>(null);
  const teachingMode = teachingChoice?.courseId === courseId ? teachingChoice.mode : null;
  const [workbenchTab, setWorkbenchTab] = useState<{ courseId: string; tab: "dialog" | "card" } | null>(null);
  const showCardOnMobile = workbenchTab?.courseId === courseId && workbenchTab?.tab === "card";
  const courseWorkspaceId = state.workspaceId ?? requestedWorkspaceId ?? "";
  const { courses, loading: coursesLoading, error: coursesError, retry: retryCourses } = useStudioCourses(courseWorkspaceId);
  // Only a successful list from this account and workspace proves that a
  // course is missing. Retire the old learning-card surface when scope changes.
  const coursesResolved = !coursesLoading && !coursesError;
  // Which workspace's files this conversation shares. The list is shared with
  // the sidebar groups and the settings page through one hook, so a workspace
  // created or renamed elsewhere shows up here without a reload.
  const { workspaces, error: workspaceListError } = useChatWorkspaces();
  const { selectWorkspace: handleSelectWorkspace, error: workspaceError, pending: workspacePending } = useWorkspaceBinding(state, configureSession);
  // What the composer's skill / MCP pickers may offer, clipped to what this
  // conversation's workspace already allows.
  const resourceCatalog = useComposerResources(state.workspaceId, workspaces);
  const [draftTaskSelections, setDraftTaskSelections] = useState<Record<string, string[]>>({});
  const { board: learnerTaskBoard, error: learnerTaskBoardError } = useTaskBoard();
  const cardContext = useStudioCardContext(cardRef, studyScope, courseWorkspaceId, learnerTaskBoard, prefillAccountEpoch);
  const cardUnavailable = Boolean(cardRef && (cardContext.unavailable || cardContext.loading));
  const taskLaunch = resolveLearnerTaskLaunch(learnerTaskBoard, requestedTaskId, state.workspaceId ?? "", learnerTaskBoardError);
  const taskLaunchAppliedRef = useRef<string | null>(null);
  const [appliedTaskLaunchKey, setAppliedTaskLaunchKey] = useState<string | null>(null);
  const currentTaskLaunchKey = `${state.sessionKey}:${requestedTaskId}`;
  const taskLaunchMessage = !sessionIdParam && !state.sessionId && requestedTaskId
    ? taskLaunch.status === "loading" || (taskLaunch.status === "ready" && appliedTaskLaunchKey !== currentTaskLaunchKey)
      ? (appLanguage.startsWith("zh") ? "正在读取学习任务…" : "Loading your learning task…")
      : taskLaunch.status === "unavailable"
        ? (appLanguage.startsWith("zh") ? "暂时无法打开这个学习任务，请在我的任务中重新选择。" : "This learning task is unavailable. Choose one from My tasks.")
        : null
    : null;
  const draftTaskIds = useMemo(
    () => draftTaskSelections[state.sessionKey] ?? [],
    [draftTaskSelections, state.sessionKey],
  );
  const activeWorkspace = useMemo(
    () =>
      state.workspaceId
        ? (workspaces.find(
            (row) => row.workspace_id === state.workspaceId,
          ) ?? null)
        : null,
    [state.workspaceId, workspaces],
  );
  // The course this conversation was *launched* into, and whether its defaults
  // have been applied. A course declares the mode and persona its conversations
  // start in; applying them to an existing transcript would silently rewrite
  // how an ongoing conversation behaves, so they only ever seed a fresh one.
  const launchCourseRef = useRef<string | null>(null);
  const launchIntentAppliedRef = useRef(false);
  const courseDefaultsAppliedRef = useRef(false);
  // Next's route may be visible before the provider has selected the new
  // draft. The learner can type immediately, but no request may use the old
  // draft's (possibly empty) course scope.
  const courseAccountEpoch = requestedCourseId && prefillAccountEpoch > recoveryIdentitySettledEpoch()
    ? prefillAccountEpoch : 0;
  const draftRouteKey = JSON.stringify([requestedWorkspaceId, requestedCourseId, requestedTaskId, opensAgenda, courseAccountEpoch]);
  const [openedDraft, setOpenedDraft] = useState<{ routeKey: string; sessionKey: string } | null>(null);
  const [courseSelectionOverride, setCourseSelectionOverride] = useState<{ routeKey: string; sessionKey: string } | null>(null);
  const openDraft = useCallback((target?: {
    scope: string;
    workspaceId: string | null;
    routeKey: string;
  }) => {
    const targetCourse = target ? scopedCourseId(target.scope) : requestedCourseId;
    const agendaDraft = target ? target.scope === AGENDA_SCOPE : opensAgenda;
    launchCourseRef.current = targetCourse;
    launchIntentAppliedRef.current = false;
    courseDefaultsAppliedRef.current = false;
    const sessionKey = newSession({
      workspaceId: target ? target.workspaceId : requestedWorkspaceId,
      ...(targetCourse ? { courseId: targetCourse } : {}),
      ...(agendaDraft ? { capability: STUDY_AGENDA, enabledTools: [], knowledgeBases: [] } : {}),
    });
    setOpenedDraft({ routeKey: target?.routeKey ?? draftRouteKey, sessionKey });
    return sessionKey;
  }, [draftRouteKey, newSession, opensAgenda, requestedCourseId, requestedWorkspaceId]);
  // A `?course=` link can outlive the course: deleted or moved, the id stays in
  // the URL until the backend clears it. Once the list has resolved, an id it
  // no longer contains is unavailable rather than bound — the notice says so
  // where the chips would otherwise pretend it is a live course.
  const courseUnavailable =
    coursesResolved && Boolean(courseId) && !courses.some((c) => c.id === courseId);
  const openingCourseLink = !sessionIdParam && Boolean(requestedCourseId);
  const originKey = state.originDraftKey ?? state.sessionKey;
  const selectedCourseExplicitly = courseSelectionOverride?.routeKey === draftRouteKey
    && courseSelectionOverride.sessionKey === originKey;
  const waitingForCourseDraft = openingCourseLink && (
    openedDraft?.routeKey !== draftRouteKey
    || openedDraft?.sessionKey !== originKey
    || (!selectedCourseExplicitly && courseId !== requestedCourseId)
  );
  const checkingCourseLink = openingCourseLink && Boolean(courseId);
  const loadingRequestedScope = Boolean(requestedCourseId && sessionIdParam && state.sessionId !== sessionIdParam);
  const courseLaunchMessage = waitingForCourseDraft || loadingRequestedScope || (checkingCourseLink && coursesLoading)
    ? workbenchCopy.opening
    : checkingCourseLink && coursesError
      ? workbenchCopy.openingFailed
      : checkingCourseLink && courseUnavailable
        ? workbenchCopy.unavailable
        : null;
  const workbenchCourse = embedded || state.workspaceMode || waitingForCourseDraft || waitingForSessionBinding ? undefined : courses.find(course => course.id === courseId);
  const learningCard = useMemo(
    () => workbenchCourse ? selectLearningCard(state.messages, state.selectedBranches, workbenchCourse.id) : null,
    [state.messages, state.selectedBranches, workbenchCourse],
  );
  const agentPreselectDoneRef = useRef(false);
  const {
    options: llmOptions,
    activeDefault: activeLLMDefault,
    loading: llmOptionsLoading,
    error: llmOptionsError,
    refresh: refreshLLMOptions,
  } = useLLMOptions();
  const modelSetupV1 = modelSetupV1Enabled();
  const [modelConnectOpen, setModelConnectOpen] = useState(false);
  const [modelConnectedNotice, setModelConnectedNotice] = useState(false);
  const lastMessage = state.messages.at(-1);
  // lastTurnFailed already checks that the failed tail is on the visible branch.
  const missingTurn = modelSetupV1 && state.lastTurnFailed && lastMessage?.role === "assistant" &&
    lastMessage.events?.findLast(event => event.type === "error" && event.metadata?.turn_terminal)
      ?.metadata?.error_code === "llm_not_configured";
  const selectedModel = state.llmSelection ?? activeLLMDefault;
  const selectedOption = selectedModel && llmOptions.find(option => sameLLMSelection(option, selectedModel));
  const recoverModel = missingTurn && !modelConnectedNotice &&
    (!selectedOption || selectedOption.credential_configured === false);
  // An existing session can still name a model after its connection is removed.
  const emptyCatalog = !activeLLMDefault && !llmOptions.length && (!selectedModel || !!state.sessionId);
  const studioModelMissing = !agendaChat && !llmOptionsLoading && !llmOptionsError &&
    ((studioChat && !selectedModel) || (modelSetupV1 &&
      (emptyCatalog || selectedOption?.credential_configured === false || recoverModel)));
  const [sampleCitationOpening, setSampleCitationOpening] = useState(false);
  const [modelNoticeNudge, setModelNoticeNudge] = useState(0);
  const nudgeModelNotice = useCallback(() => {
    setModelNoticeNudge(count => count + 1);
    if (modelSetupV1) setModelConnectOpen(true);
  }, [modelSetupV1]);
  const sampleCitationOpeningRef = useRef(false);
  const studioOpening = studioChat && (sessionIdParam
    ? sessionIdParam !== state.sessionId
    : openedDraft?.routeKey !== draftRouteKey || openedDraft.sessionKey !== originKey && !state.sessionId);
  // User-toggleable tools the user has enabled in /settings#tools. This is
  // the single source of truth for which optional tools the chat agent may
  // use; the chat composer no longer exposes a picker.
  const [userEnabledTools, setUserEnabledTools] = useState<string[] | null>(
    null,
  );
  const [attachments, setAttachments] = useState<PendingAttachment[]>([]);
  const attachmentLimits = useAttachmentLimits();
  const [dragging, setDragging] = useState(false);
  const [attachmentError, setAttachmentError] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ source: FilePreviewSource; epoch: number } | null>(null);
  // The preview chunk can finish loading after an account switch.
  const previewSource = preview?.epoch === prefillAccountEpoch ? preview.source : null;
  // Right-side panels — Activity (floating cards) and Viewer (full sidebar
  // with tabs for file previews + web pages). Each independently togglable
  // and persisted across reloads.
  //
  // We initialise both to `false` so the SSR-rendered HTML matches the
  // first client render exactly (no hydration mismatch). The persisted
  // preference is then applied in a post-mount effect below.
  // Single right-side panel: the Activity/Viewer. Its home view is the
  // session activity; files and web pages open as tabs alongside it.
  const [viewerPanelOpen, setViewerPanelOpen] = useState(false);
  const [selectionTutorPrompt, setSelectionTutorPrompt] = useState<{
    text: string;
    sourceMessageId: number;
    sourceMessageText: string;
    sourceMessageRole: SelectionTutorContext["sourceMessageRole"];
    left: number;
    top: number;
  } | null>(null);
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (browserStorage.readRaw("local", "dt:chat:viewer-panel") === "1") {
      setViewerPanelOpen(true);
    }
  }, []);
  const setViewerOpen = useCallback((next: boolean) => {
    setViewerPanelOpen(next);
    if (typeof window !== "undefined") {
      browserStorage.writeRaw(
        "local",
        "dt:chat:viewer-panel",
        next ? "1" : "0",
      );
    }
  }, []);
  const toggleViewerPanel = useCallback(() => {
    setViewerPanelOpen((prev) => {
      const next = !prev;
      if (typeof window !== "undefined") {
        browserStorage.writeRaw(
          "local",
          "dt:chat:viewer-panel",
          next ? "1" : "0",
        );
      }
      return next;
    });
  }, []);
  /**
   * Force the panel open on its Activity home. Used by the send-gate when the
   * user tries to send while the active capability still needs its config
   * confirmed — the config card lives on the Activity home, so we open the
   * panel and switch to it. Also used by the capability-switch auto-open
   * effect below.
   */
  const viewerPanelRef = useRef<SessionViewerPanelHandle | null>(null);
  const ensureActivityPanelOpen = useCallback(() => {
    setViewerOpen(true);
    viewerPanelRef.current?.focusActivityHome();
  }, [setViewerOpen]);
  const attachmentErrorTimer = useRef<ReturnType<typeof setTimeout> | null>(
    null,
  );
  const [capMenuOpen, setCapMenuOpen] = useState(false);
  const [quizConfig, setQuizConfig] = useState<DeepQuestionFormConfig>({
    ...DEFAULT_QUIZ_CONFIG,
  });
  const [quizValidationErrors, setQuizValidationErrors] = useState<string[]>(
    [],
  );
  const [quizPdf, setQuizPdf] = useState<File | null>(null);
  const [visualizeConfig, setVisualizeConfig] = useState<VisualizeFormConfig>({
    ...DEFAULT_VISUALIZE_CONFIG,
  });
  const [researchConfig, setResearchConfig] = useState<DeepResearchFormConfig>(
    createEmptyResearchConfig(),
  );
  // Capability-config confirmation gate.
  //
  // For capabilities that need explicit configuration (Quiz, Visualize,
  // Research), the user must click *Confirm* in the right-side Activity
  // panel before sending. Any subsequent edit to the underlying config
  // invalidates the confirmation, so the user re-confirms once they've
  // adjusted settings. Capability switches also reset this flag.
  const [capabilityConfigConfirmed, setCapabilityConfigConfirmed] =
    useState(false);
  // Per-session persistence of the capability-config form. The form lives
  // in local React state, so anything that remounts the page (browser
  // back/forward to /chat/<id>, URL-driven session swap, etc.) would
  // otherwise wipe a confirmed-and-already-sent setup back to defaults.
  // Storing the form by sessionId in localStorage keeps the selections —
  // and the Confirmed badge — stable for the rest of the session.
  const capabilityConfigStorageKey = useMemo(() => {
    const sid = state.sessionId || sessionIdParam || "";
    return sid ? `dt:chat:capability-config:${sid}` : null;
  }, [state.sessionId, sessionIdParam]);
  const lastHydratedConfigKeyRef = useRef<string | null>(null);
  // Hydrate the form configs on first encounter of each session id, so
  // the user's prior selections come back when they return to a session.
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (!capabilityConfigStorageKey) return;
    if (lastHydratedConfigKeyRef.current === capabilityConfigStorageKey) return;
    lastHydratedConfigKeyRef.current = capabilityConfigStorageKey;
    const raw = browserStorage.readRaw("local", capabilityConfigStorageKey);
    if (!raw) return;
    try {
      const parsed = JSON.parse(raw) as {
        quizConfig?: DeepQuestionFormConfig;
        visualizeConfig?: VisualizeFormConfig;
        researchConfig?: DeepResearchFormConfig;
        capabilityConfigConfirmed?: boolean;
      };
      if (parsed.quizConfig) setQuizConfig(parsed.quizConfig);
      if (parsed.visualizeConfig) setVisualizeConfig(parsed.visualizeConfig);
      if (parsed.researchConfig) setResearchConfig(parsed.researchConfig);
      if (typeof parsed.capabilityConfigConfirmed === "boolean") {
        setCapabilityConfigConfirmed(parsed.capabilityConfigConfirmed);
      }
    } catch {
      /* corrupted entry — ignore */
    }
  }, [capabilityConfigStorageKey]);
  // Persist on every change. Write is synchronous and small, and
  // localStorage already de-dupes identical writes at the browser level.
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (!capabilityConfigStorageKey) return;
    browserStorage.writeRaw(
      "local",
      capabilityConfigStorageKey,
      JSON.stringify({
        quizConfig,
        visualizeConfig,
        researchConfig,
        capabilityConfigConfirmed,
      }),
    );
  }, [
    capabilityConfigStorageKey,
    quizConfig,
    visualizeConfig,
    researchConfig,
    capabilityConfigConfirmed,
  ]);
  const [showSaveModal, setShowSaveModal] = useState(false);
  const [learningNoteSelection, setLearningNoteSelection] = useState<{
    sessionKey: string;
    card: LearningCard;
    text: string;
  } | null>(null);
  const [showNotebookPicker, setShowNotebookPicker] = useState(false);
  const [showBookPicker, setShowBookPicker] = useState(false);
  const [showReadingPicker, setShowReadingPicker] = useState(false);
  const [showHistoryPicker, setShowHistoryPicker] = useState(false);
  const [showAgentsPicker, setShowAgentsPicker] = useState(false);
  const [showQuestionBankPicker, setShowQuestionBankPicker] = useState(false);
  // Session persona selector (toolbar chip / `/persona` / @space entry all
  // open the same dropdown). The selection itself lives in the unified chat
  // context (state.personaSelection) so it follows the session.
  const [personaSelectorOpen, setPersonaSelectorOpen] = useState(false);
  const [showMemoryPicker, setShowMemoryPicker] = useState(false);
  const [spaceMenuOpen, setSpaceMenuOpen] = useState(false);
  const [selectedNotebookRecords, setSelectedNotebookRecords] = useState<
    SelectedRecord[]
  >([]);
  const [selectedBookReferences, setSelectedBookReferences] = useState<
    SelectedBookReference[]
  >([]);
  const [selectedReadingReferences, setSelectedReadingReferences] = useState<
    SelectedReadingReference[]
  >([]);
  const [selectedHistorySessions, setSelectedHistorySessions] = useState<
    SelectedHistorySession[]
  >([]);
  // Imported-agent conversation references. Same shape as history sessions —
  // they fold into the same history_references payload (see below), so the
  // backend treats them identically; the separate state only keeps the
  // composer's "My Agents" group distinct from "Chat History".
  const [selectedAgentSessions, setSelectedAgentSessions] = useState<
    SelectedHistorySession[]
  >([]);
  const [selectedQuestionEntries, setSelectedQuestionEntries] = useState<
    SelectedQuestionEntry[]
  >([]);
  const [selectedMemoryFiles, setSelectedMemoryFiles] = useState<
    SpaceMemoryFile[]
  >([]);
  const dragCounter = useRef(0);
  const capMenuRef = useRef<HTMLDivElement>(null);
  const capBtnRef = useRef<HTMLButtonElement>(null);
  const spaceMenuRef = useRef<HTMLDivElement>(null);
  const spaceBtnRef = useRef<HTMLButtonElement>(null);
  const loadEpoch = useRef(0);
  // Session-loading overlay: shown while navigating from chat-history →
  // session detail. Holds an AbortController so the user can cancel.
  const [sessionLoading, setSessionLoading] = useState(false);
  // A load that ended without a session: terminal, and retryable. Kept
  // separate from `sessionLoading` so the overlay can tell "still
  // arriving" apart from "never arrived".
  const [sessionLoadFailed, setSessionLoadFailed] = useState(false);
  const loadAbortRef = useRef<AbortController | null>(null);
  // Bridge ref: ``ChatComposer`` writes a prefill function into this on
  // mount; ``ChatMessageList`` reads it via ``handlePrefillComposer`` so an
  // ``AskUserOptions`` chip click can drop text into the composer textarea.
  const prefillInputRef = useRef<((text: string, append?: boolean) => void) | null>(null);
  const handlePrefillComposer = useCallback((text: string, append?: boolean) => {
    prefillInputRef.current?.(text, append);
  }, []);
  const { ref: composerRef, height: composerHeight } =
    useMeasuredHeight<HTMLDivElement>();
  const pendingPrefillRef = useRef<{
    key: string; text: string; principal: string | null; epoch: number;
    workspaceId: string; taskId: string | null;
  } | null>(null);
  const completedPrefillKey = useRef("");
  const prefillWorkspaceId = requestedWorkspaceId ?? "";
  const prefillKey = JSON.stringify([prefillAccountEpoch, requestedTaskId, prefillWorkspaceId, sessionIdParam]);

  // A message handed over by another page (Settings' "set up with DeepTutor"
  // button). Prefilled rather than sent: the user reads what will be asked and
  // presses enter themselves. Consumed once, so a refresh does not retype it.
  //
  // Retried on a short bounded schedule rather than fired once: the composer
  // installs its prefill bridge from its own effect, and it is not mounted at
  // all while a session is still loading. A single attempt would land on a null
  // ref and drop the message silently — the user arrives from Settings at an
  // empty box with no idea the button did anything.
  useEffect(() => {
    // Two producers: the Settings hub writes the unscoped slot, and a Course
    // Study hand-off to chat writes the "chat" one.
    if (pendingPrefillRef.current?.key !== prefillKey) pendingPrefillRef.current = null;
    // Task context is admitted by identifier and resolved in the current
    // workspace on the server. The learner alone authors the first question.
    if (requestedTaskId || completedPrefillKey.current === prefillKey) return;
    const pending = pendingPrefillRef.current?.text ?? (consumePendingPrompt() || consumePendingPrompt("chat"));
    if (!pending) return;
    // Effect cleanup can run before its deferred attempt in StrictMode. Keep
    // the consumed hand-off until the surviving effect delivers it.
    const queued = {
      key: prefillKey, text: pending, principal: recoveryPrincipal(),
      epoch: recoveryPrincipalEpoch(), workspaceId: prefillWorkspaceId,
      taskId: requestedTaskId,
    };
    pendingPrefillRef.current = queued;
    let attempts = 0;
    let timer: ReturnType<typeof setTimeout>;
    const attempt = () => {
      if (queued.principal !== recoveryPrincipal() || queued.epoch !== recoveryPrincipalEpoch() ||
        queued.workspaceId !== activeWorkspaceId() ||
        (queued.taskId && new URLSearchParams(window.location.search).get("task")?.trim() !== queued.taskId)) {
        if (pendingPrefillRef.current?.key === queued.key) pendingPrefillRef.current = null;
        return;
      }
      if (prefillInputRef.current) {
        // A delayed hand-off must not replace text the learner already typed,
        // or a draft the composer has restored in the meantime.
        const input = composerRef.current?.querySelector("textarea");
        completedPrefillKey.current = queued.key;
        if (input?.value.trim()) {
          pendingPrefillRef.current = null;
          return;
        }
        handlePrefillComposer(pending);
        pendingPrefillRef.current = null;
        return;
      }
      if (attempts++ >= 20) return; // ~2s, then give up quietly
      timer = setTimeout(attempt, 100);
    };
    timer = setTimeout(attempt, 0);
    return () => clearTimeout(timer);
  }, [composerRef, handlePrefillComposer, prefillKey, prefillWorkspaceId, requestedTaskId, sessionLoading]);

  // A clickable node inside an inlined visualization SVG (data-prompt) — and the
  // html widget's sendPrompt bridge — dispatch this window event; mirror it into
  // the composer as a prefilled follow-up (user confirms before sending).
  useEffect(() => {
    const onVizPrompt = (e: Event) => {
      const text = (e as CustomEvent<string>).detail;
      if (typeof text === "string" && text) handlePrefillComposer(text);
    };
    window.addEventListener("dt:visualize-prompt", onVizPrompt);
    return () => window.removeEventListener("dt:visualize-prompt", onVizPrompt);
  }, [handlePrefillComposer]);

  const activeCap = useMemo(
    () =>
      capabilities.find(
        (capability) => capability.value === (state.activeCapability || ""),
      ) ?? getChatCapability(state.activeCapability),
    [capabilities, state.activeCapability],
  );
  const isQuizMode = activeCap.value === "deep_question";
  const isVisualizeMode = activeCap.value === "visualize";
  const isResearchMode = activeCap.value === "deep_research";
  const workbenchTeaching = Boolean(workbenchCourse) && ["", "chat", "course_study"].includes(activeCap.value);
  useEffect(() => {
    if (sessionIdParam && state.sessionId === sessionIdParam && state.activeCapability === "immersive_watching") {
      router.replace(scopedUrl(`/learning/watching/${encodeURIComponent(sessionIdParam)}`, state.workspaceId || ""), { scroll: false });
    }
  }, [state.activeCapability, state.sessionId, state.workspaceId, sessionIdParam, router]);
  const capabilityNeedsConfig = isQuizMode || isVisualizeMode || isResearchMode;
  // Stored research reports remain readable. New questions in these sessions use chat.
  useEffect(() => {
    if (!state.isStreaming && state.activeCapability === "deep_research") {
      setCapability(null);
      setCapabilityConfigConfirmed(false);
    }
  }, [state.isStreaming, state.activeCapability, setCapability]);

  // Edit-invalidates-confirm wrappers — flipping any field after the user
  // hit *Confirm* should restore the gate so they re-confirm intentionally.
  // `useCallback` keeps identities stable so the memoized ChatComposer /
  // CapabilityConfigCard don't churn on every keystroke.
  const handleChangeQuizConfig = useCallback((next: DeepQuestionFormConfig) => {
    setQuizConfig(next);
    setQuizValidationErrors([]);
    setCapabilityConfigConfirmed(false);
  }, []);
  const handleUploadQuizPdf = useCallback((file: File | null) => {
    setQuizPdf(file);
    setCapabilityConfigConfirmed(false);
  }, []);
  const handleChangeVisualizeConfig = useCallback(
    (next: VisualizeFormConfig) => {
      setVisualizeConfig(next);
      setCapabilityConfigConfirmed(false);
    },
    [],
  );
  const handleChangeResearchConfig = useCallback(
    (next: DeepResearchFormConfig) => {
      setResearchConfig(next);
      setCapabilityConfigConfirmed(false);
    },
    [],
  );
  const handleConfirmCapabilityConfig = useCallback(() => {
    setCapabilityConfigConfirmed(true);
  }, []);

  /**
   * Auto-open the right-side Activity panel when the user switches into a
   * capability that requires manual configuration (Quiz / Animator /
   * Visualize / Research). We only fire on the transition from "doesn't
   * need config" → "needs config" so we don't fight the user if they
   * close the panel themselves while still in a config-needing mode.
   *
   * Tracking via a ref (instead of deps) avoids re-firing whenever the
   * panel toggles — the open-state flip should be one-shot per cap
   * transition.
   */
  const lastCapabilityNeedsConfigRef = useRef(capabilityNeedsConfig);
  useEffect(() => {
    const prev = lastCapabilityNeedsConfigRef.current;
    lastCapabilityNeedsConfigRef.current = capabilityNeedsConfig;
    if (!prev && capabilityNeedsConfig) {
      ensureActivityPanelOpen();
    }
  }, [capabilityNeedsConfig, ensureActivityPanelOpen]);
  // Adopt UI preferences the assistant changed mid-conversation: the browser
  // otherwise keeps serving its own cached language/theme and the user is told
  // "done" while nothing visibly changes.
  useSetupSync(state.messages);
  const hasMessages = state.messages.length > 0;
  const attachmentProcessing = useMemo(
    () => selectAttachmentProcessing(state.messages, state.isStreaming),
    [state.isStreaming, state.messages],
  );
  const [welcomeGreeting, setWelcomeGreeting] = useState<string>(
    "What would you like to learn?",
  );
  useEffect(() => {
    const hour = new Date().getHours();
    let bucket: string[];
    if (hour >= 5 && hour < 12) {
      bucket = [
        "Good morning.",
        "Morning — let's learn something.",
        "What would you like to learn?",
      ];
    } else if (hour >= 12 && hour < 17) {
      bucket = [
        "Good afternoon.",
        "Afternoon — what's on your mind?",
        "What would you like to learn?",
      ];
    } else if (hour >= 17 && hour < 22) {
      bucket = [
        "Good evening.",
        "Evening — what shall we explore?",
        "What would you like to learn?",
      ];
    } else {
      bucket = [
        "It's late today.",
        "Burning the midnight oil?",
        "What would you like to learn?",
      ];
    }
    setWelcomeGreeting(bucket[Math.floor(Math.random() * bucket.length)]);
  }, []);
  const firstUserTitle = useMemo(
    () =>
      state.messages
        .find((msg) => msg.role === "user")
        ?.content.trim()
        .replace(/\s+/g, " ")
        .slice(0, 80) || "",
    [state.messages],
  );
  const persistedSessionTitle = state.sessionTitle.trim();
  const displaySessionTitle = isPlaceholderSessionTitle(persistedSessionTitle)
    ? firstUserTitle || t("New chat")
    : persistedSessionTitle;
  const canRenameSession = Boolean(state.sessionId);
  const titleInputRef = useRef<HTMLInputElement | null>(null);
  const skipTitleCommitRef = useRef(false);
  const [sessionTitleDraft, setSessionTitleDraft] =
    useState(displaySessionTitle);
  const [sessionTitleEditing, setSessionTitleEditing] = useState(false);
  const [sessionTitleSaving, setSessionTitleSaving] = useState(false);
  const [sessionTitleError, setSessionTitleError] = useState<string | null>(
    null,
  );
  useEffect(() => {
    if (sessionTitleEditing) return;
    setSessionTitleDraft(displaySessionTitle);
  }, [displaySessionTitle, sessionTitleEditing]);
  useEffect(() => {
    if (!sessionTitleEditing) return;
    window.requestAnimationFrame(() => {
      titleInputRef.current?.focus();
      titleInputRef.current?.select();
    });
  }, [sessionTitleEditing]);
  const startSessionTitleEdit = useCallback(() => {
    if (!canRenameSession) return;
    skipTitleCommitRef.current = false;
    setSessionTitleError(null);
    setSessionTitleDraft(displaySessionTitle);
    setSessionTitleEditing(true);
  }, [canRenameSession, displaySessionTitle]);
  const cancelSessionTitleEdit = useCallback(() => {
    skipTitleCommitRef.current = true;
    setSessionTitleDraft(displaySessionTitle);
    setSessionTitleError(null);
    setSessionTitleEditing(false);
  }, [displaySessionTitle]);
  const commitSessionTitleEdit = useCallback(async () => {
    if (skipTitleCommitRef.current) {
      skipTitleCommitRef.current = false;
      return;
    }
    const next = sessionTitleDraft.trim();
    if (!next) {
      setSessionTitleDraft(displaySessionTitle);
      setSessionTitleEditing(false);
      return;
    }
    if (!canRenameSession || next === persistedSessionTitle) {
      setSessionTitleDraft(next || displaySessionTitle);
      setSessionTitleEditing(false);
      return;
    }
    setSessionTitleSaving(true);
    setSessionTitleError(null);
    try {
      await renameSessionTitle(next);
      setSessionTitleEditing(false);
    } catch (error) {
      console.error("Failed to rename session:", error);
      setSessionTitleError(t("Rename failed"));
      titleInputRef.current?.focus();
    } finally {
      setSessionTitleSaving(false);
    }
  }, [
    canRenameSession,
    displaySessionTitle,
    persistedSessionTitle,
    renameSessionTitle,
    sessionTitleDraft,
    t,
  ]);
  const handleSessionTitleKeyDown = useCallback(
    (event: KeyboardEvent<HTMLInputElement>) => {
      if (event.key === "Enter") {
        event.preventDefault();
        void commitSessionTitleEdit();
      } else if (event.key === "Escape") {
        event.preventDefault();
        cancelSessionTitleEdit();
      }
    },
    [cancelSessionTitleEdit, commitSessionTitleEdit],
  );
  const researchValidation = useMemo(
    () => validateResearchConfig(researchConfig),
    [researchConfig],
  );
  const notebookReferenceGroups = useMemo(() => {
    const groups = new Map<string, { notebookName: string; count: number }>();
    selectedNotebookRecords.forEach((record) => {
      const existing = groups.get(record.notebookId);
      if (existing) {
        existing.count += 1;
      } else {
        groups.set(record.notebookId, {
          notebookName: record.notebookName,
          count: 1,
        });
      }
    });
    return Array.from(groups.entries()).map(([notebookId, value]) => ({
      notebookId,
      ...value,
    }));
  }, [selectedNotebookRecords]);
  const notebookReferencesPayload = useMemo(() => {
    const grouped = new Map<string, string[]>();
    selectedNotebookRecords.forEach((record) => {
      const current = grouped.get(record.notebookId) || [];
      current.push(record.id);
      grouped.set(record.notebookId, current);
    });
    return Array.from(grouped.entries()).map(([notebook_id, record_ids]) => ({
      notebook_id,
      record_ids,
    }));
  }, [selectedNotebookRecords]);
  const bookReferencesPayload = useMemo(
    () => selectedBooksToPayload(selectedBookReferences),
    [selectedBookReferences],
  );
  const readingReferencesPayload = useMemo(
    () => selectedReadingsToPayload(selectedReadingReferences),
    [selectedReadingReferences],
  );
  // Chat-history and imported-agent references are both just session ids and
  // share one backend field. Merge + de-dupe them here.
  const historyReferencesPayload = useMemo(
    () =>
      Array.from(
        new Set([
          ...selectedHistorySessions.map((session) => session.sessionId),
          ...selectedAgentSessions.map((session) => session.sessionId),
        ]),
      ),
    [selectedHistorySessions, selectedAgentSessions],
  );
  const questionNotebookReferencesPayload = useMemo(
    () => selectedQuestionEntries.map((entry) => entry.id),
    [selectedQuestionEntries],
  );
  const memoryReferencesPayload = useMemo(
    () => [...selectedMemoryFiles],
    [selectedMemoryFiles],
  );
  const { modalMessages: chatSaveMessages, payload: chatSavePayload } =
    useMemo(
      () =>
        buildConversationNotebookSave(state.messages, {
          source: "chat",
          fallbackTitle: "Chat Session",
          activeCapability: state.activeCapability,
          language: state.language,
          sessionId: state.sessionId,
        }),
      [
        state.activeCapability,
        state.language,
        state.messages,
        state.sessionId,
      ],
    );
  const selectedLearningNote = learningNoteSelection?.sessionKey === state.sessionKey ? learningNoteSelection : null;
  const openChatNotebookSave = () => {
    setLearningNoteSelection(null);
    setShowSaveModal(true);
  };
  const learningNote = useMemo(() => {
    if (!selectedLearningNote) return null;
    const { card, text } = selectedLearningNote;
    return buildConversationNotebookSave(
      [...(card.question ? [card.question] : []), card.answer],
      {
        source: "chat",
        fallbackTitle: workbenchCopy.card,
        activeCapability: card.answer.capability || state.activeCapability,
        language: state.language,
        sessionId: state.sessionId,
        editedAnswer: text !== card.answer.content ? { message: card.answer, text } : undefined,
      },
    );
  }, [selectedLearningNote, state.activeCapability, state.language, state.sessionId, workbenchCopy.card]);
  const {
    containerRef: messagesContainerRef,
    endRef: messagesEndRef,
    shouldAutoScrollRef,
    scrollToBottom,
    handleScroll: handleMessagesScroll,
  } = useChatAutoScroll({
    hasMessages,
    isStreaming: state.isStreaming,
    composerHeight,
    messageCount: state.messages.length,
    lastMessageContent: lastMessage?.content,
    lastEventCount: lastMessage?.events?.length,
  });
  const lastTurnFailedRef = useRef(state.lastTurnFailed);
  lastTurnFailedRef.current = state.lastTurnFailed;
  const anchorSettledAnswer = useCallback(() => {
    const container = messagesContainerRef.current;
    if (!container || !shouldAutoScrollRef.current) return;
    const rows = container.querySelectorAll<HTMLElement>("[data-chat-message-role]");
    const answer = rows[rows.length - 1];
    if (!answer) return;
    const rect = answer.getBoundingClientRect();
    const top = settledAnswerScrollTop({
      answerTop: rect.top - container.getBoundingClientRect().top + container.scrollTop,
      answerHeight: rect.height,
      scrollHeight: container.scrollHeight,
      clientHeight: container.clientHeight,
      failed: lastTurnFailedRef.current || Boolean(answer.querySelector('[role="alert"]')),
    });
    if (top === null) return;
    shouldAutoScrollRef.current = false;
    container.scrollTop = top;
  }, [messagesContainerRef, shouldAutoScrollRef]);
  const wasStreamingRef = useRef(state.isStreaming);
  useLayoutEffect(() => {
    const settled = wasStreamingRef.current && !state.isStreaming;
    wasStreamingRef.current = state.isStreaming;
    if (settled) anchorSettledAnswer();
  }, [state.isStreaming, anchorSettledAnswer]);

  const restoredAnswer = useRef("");
  useLayoutEffect(() => {
    if (!sessionIdParam || !Number.isSafeInteger(returnAnswerId) || returnAnswerId <= 0) {
      restoredAnswer.current = "";
      return;
    }
    if (sessionLoading || state.sessionId !== sessionIdParam) return;
    const key = `${sessionIdParam}:${returnAnswerId}`;
    if (restoredAnswer.current === key) return;
    if (scrollToChatTurn(messagesContainerRef.current, `citation-${returnAnswerId}`, { topOffset: 56, behavior: "instant" })) {
      shouldAutoScrollRef.current = false;
      restoredAnswer.current = key;
    }
  }, [sessionIdParam, returnAnswerId, sessionLoading, state.sessionId, state.messages, messagesContainerRef, shouldAutoScrollRef]);

  // ─── Turn navigator ───
  // One tick per question the user asked, rendered in the transcript's
  // left gutter (see ``TurnNavigator``). The outline is derived from the
  // same visible-path walk the message list uses, so switching an edit
  // branch reshapes both together.
  const chatOutline = useMemo(
    () => buildChatOutline(state.messages, state.selectedBranches),
    [state.messages, state.selectedBranches],
  );
  /** Bring a question back on screen and mark where the user landed. */
  const jumpToTurn = useCallback(
    (key: string) => {
      const container = messagesContainerRef.current;
      // 56 px clears the scrollport's top fade so the bubble lands fully
      // opaque rather than half-dissolved under the mask.
      if (scrollToChatTurn(container, key, { topOffset: 56, flash: true })) {
        // Release the streaming pin: otherwise the next content delta snaps
        // the reader straight back to the bottom they just left.
        shouldAutoScrollRef.current = false;
      }
    },
    [messagesContainerRef, shouldAutoScrollRef],
  );
  /** Leave history and start following the live end of the turn again. */
  const resumeFollowingLatest = useCallback(() => {
    shouldAutoScrollRef.current = true;
    scrollToBottom("instant");
  }, [scrollToBottom, shouldAutoScrollRef]);

  // A mastery card and a paused reply both need an answer. Keep the card in
  // view for readers already following, and offer a jump for readers elsewhere.
  const awaitingUserCard = hasPendingUserCard(lastMessage?.events);
  const awaitingUserReply = hasPendingAskUser(lastMessage?.events);
  // Read inside ``handleSend`` without adding a dependency that would rebuild
  // the callback (and so the composer) on every streamed event.
  const awaitingUserReplyRef = useRef(awaitingUserReply);
  awaitingUserReplyRef.current = awaitingUserReply;
  useEffect(() => {
    if (!awaitingUserCard || !shouldAutoScrollRef.current) return;
    // One frame later: the card has to be laid out before the bottom it
    // defines exists.
    const frame = requestAnimationFrame(() => {
      if (shouldAutoScrollRef.current) scrollToBottom("instant");
    });
    return () => cancelAnimationFrame(frame);
  }, [awaitingUserCard, scrollToBottom, shouldAutoScrollRef]);

  // Deliberately does not catch. `CopyActionButton` renders 已复制 off this
  // promise resolving, so swallowing the failure here is what made the button
  // announce a success that never happened — to screen readers included.
  const copyAssistantMessage = useCallback(
    (content: string) => copyText(content),
    [],
  );
  /* ---- URL-driven session loading ---- */

  const navigateToHome = useCallback(() => {
    router.replace(studioChat
      ? studioConversationHref({ workspace: requestedWorkspaceId ?? "", scope: GENERAL_SCOPE, embedded })
      : scopedUrl("/chat"), { scroll: false });
  }, [router, studioChat, requestedWorkspaceId, embedded]);

  /** Abort in-flight load + navigate home. */
  const cancelSessionLoad = useCallback(() => {
    loadAbortRef.current?.abort();
    loadAbortRef.current = null;
    setSessionLoading(false);
    setSessionLoadFailed(false);
    navigateToHome();
  }, [navigateToHome]);

  /**
   * Shared helper: kick off a load. The user can cancel via the ✕ button.
   *
   * A session we already hold in memory is painted right away and refreshed
   * in the background — switching back to a conversation read earlier in this
   * visit costs nothing, and the overlay is reserved for the case where we
   * genuinely have nothing to show.
   *
   * The wait is bounded. A fetch that never settles used to leave the overlay
   * spinning forever with no way out but abandoning the conversation, and a
   * fetch that *failed* used to replace the URL with /chat — dropping the
   * session id, so a transient error read as "my history is gone". Both now
   * end in the same terminal, retryable state with the id still in the URL.
   */
  const startSessionLoad = useCallback(
    (sid: string) => {
      const epoch = ++loadEpoch.current;
      loadAbortRef.current?.abort();
      const ctrl = new AbortController();
      loadAbortRef.current = ctrl;
      const cached = showCachedSession(sid);
      if (!cached) shouldAutoScrollRef.current = true;
      setSessionLoading(!cached);
      setSessionLoadFailed(false);

      // Aborting is how the timeout stops waiting, so it has to be
      // distinguishable from the user's ✕ and from a newer load taking over:
      // those two own the resulting state, a timeout does not.
      let timedOut = false;
      const timeout = setTimeout(() => {
        timedOut = true;
        ctrl.abort();
      }, SESSION_LOAD_TIMEOUT_MS);

      void loadSession(sid, { signal: ctrl.signal, revalidate: cached })
        .then(() => {
          clearTimeout(timeout);
          if (!ctrl.signal.aborted && epoch === loadEpoch.current) {
            loadAbortRef.current = null;
            setSessionLoading(false);
            // Settle at the bottom once the transcript is really laid out.
            // The layout-effect pin runs as the messages first render, when
            // lazily-loaded images (ChatMessages `loading="lazy"`) and the
            // `next/dynamic` capability viewers have not contributed their
            // heights yet, so its `scrollHeight` is short and the viewport
            // stops above the true bottom. One frame later those are in.
            //
            // Only on a cold open. A cached session is already painted at
            // the bottom and this resolves after a background revalidate —
            // re-arming there would yank a reader who had scrolled up.
            if (!cached) {
              requestAnimationFrame(() => {
                requestAnimationFrame(() => {
                  // A newer session may have superseded this one while the
                  // two frames elapsed; that load owns the viewport now.
                  if (ctrl.signal.aborted || !shouldAutoScrollRef.current) return;
                  scrollToBottom("instant");
                  anchorSettledAnswer();
                });
              });
            }
          }
        })
        .catch(() => {
          clearTimeout(timeout);
          const surface = shouldSurfaceLoadFailure({
            aborted: ctrl.signal.aborted,
            timedOut,
            cached,
          });
          // A newer load (or the user's ✕) owns the state from here, and a
          // failed background refresh leaves the cached copy on screen.
          if (!surface || epoch !== loadEpoch.current) return;
          loadAbortRef.current = null;
          setSessionLoading(false);
          setSessionLoadFailed(true);
        });
    },
    [loadSession, showCachedSession, scrollToBottom, shouldAutoScrollRef, anchorSettledAnswer],
  );

  const retrySessionLoad = useCallback(() => {
    if (sessionIdParam) startSessionLoad(sessionIdParam);
  }, [sessionIdParam, startSessionLoad]);

  // A desk entry is mounted only after its adapter load has verified the binding.
  useEffect(() => {
    if (!deskLibrary) {
      if (sessionIdParam) startSessionLoad(sessionIdParam);
      else openDraft();
    }
    return () => {
      loadAbortRef.current?.abort();
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const previousRoute = useRef({ sessionIdParam, draftRouteKey, requestedCourseId });
  const preparedScopeDraftRef = useRef<{ routeKey: string; sessionKey: string } | null>(null);
  useEffect(() => {
    const previous = previousRoute.current;
    previousRoute.current = { sessionIdParam, draftRouteKey, requestedCourseId };
    const sessionChanged = sessionIdParam !== previous.sessionIdParam;
    const draftChanged = draftRouteKey !== previous.draftRouteKey;
    if (!sessionChanged && (sessionIdParam || !draftChanged)) return;
    // Abort any in-flight session load from the previous param
    loadAbortRef.current?.abort();
    loadAbortRef.current = null;
    if (sessionIdParam) {
      if (sessionIdParam === state.sessionId) {
        setSessionLoading(false);
        setSessionLoadFailed(false);
        return;
      }
      startSessionLoad(sessionIdParam);
    } else {
      const prepared = preparedScopeDraftRef.current;
      if (prepared?.routeKey === draftRouteKey) {
        preparedScopeDraftRef.current = null;
      } else {
        openDraft();
      }
      setSessionLoading(false);
      setSessionLoadFailed(false);
    }
  }, [draftRouteKey, openDraft, requestedCourseId, requestedWorkspaceId, sessionIdParam, startSessionLoad, state.sessionId, state.workspaceId]);

  useEffect(() => {
    if (sessionLoading || !sessionIdParam || state.sessionId !== sessionIdParam ||
        requestedWorkspaceId !== null && (state.workspaceId || "") !== requestedWorkspaceId) return;
    const canonical = canonicalSessionScope(window.location.href, sessionIdParam, studioStateScope(state.courseId, agendaChat));
    if (canonical) window.history.replaceState(window.history.state, "", canonical);
  }, [sessionLoading, sessionIdParam, state.sessionId, state.courseId, agendaChat, launchSearch, requestedWorkspaceId, state.workspaceId]);

  // When a new session_id is assigned by the server, update the URL
  useEffect(() => {
    const currentRouteDraft = openedDraft?.routeKey === draftRouteKey
      && openedDraft.sessionKey === originKey;
    if (shouldWriteStudioSessionUrl({
      studioChat,
      stateSessionId: state.sessionId,
      routeSessionId: sessionIdParam,
      entrySessionId: entrySessionId.current,
      stateScope: studioStateScope(state.courseId, agendaChat),
      requestedScope: requestedStudyScope,
      currentRouteDraft,
    })) {
      const href = studioChat
        ? firstSessionHref(window.location.href, state.workspaceId ?? "", studioStateScope(state.courseId, agendaChat), state.sessionId!)
        : scopedUrl(`/chat/${encodeURIComponent(state.sessionId ?? "")}`, state.workspaceId || "");
      if (!href) return;
      const url = new URL(href, window.location.origin);
      if (questionDraftSlot(stagedDraft)) url.searchParams.set("draft", stagedDraft!);
      window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
    }
  }, [state.sessionId, originKey, state.workspaceId, state.courseId, sessionIdParam, studioChat, agendaChat, embedded, requestedTaskId, cardRef, returnTo, stagedDraft, openedDraft, draftRouteKey, requestedStudyScope]);

  useEffect(() => {
    setActiveSessionId(state.sessionId || sessionIdParam || null);
  }, [state.sessionId, sessionIdParam, setActiveSessionId]);

  // Reconnect recovery. A session read or course list that failed while
  // offline retries on its own when the browser comes back — the learner
  // never digs out of a dead "loading" state by hand. The session id stays
  // in the URL the whole time, so re-running the load is always the right
  // recovery for a session the route still names but the store does not hold.
  const wasOfflineRef = useRef(offline);
  useEffect(() => {
    const wasOffline = wasOfflineRef.current;
    wasOfflineRef.current = offline;
    if (!wasOffline || offline) return;
    if (sessionLoadFailed) retrySessionLoad();
    else if (sessionIdParam && state.sessionId !== sessionIdParam && !sessionLoading) {
      startSessionLoad(sessionIdParam);
    }
    if (coursesError) retryCourses();
  }, [offline, sessionLoadFailed, retrySessionLoad, sessionIdParam, state.sessionId, sessionLoading, startSessionLoad, coursesError, retryCourses]);

  const handleOfflineSendBlocked = useCallback(() => {
    notify(
      t("You are offline. The message was not sent; the draft is kept and you can send it once you are back online."),
      { tone: "error" },
    );
  }, [t]);

  const refreshKnowledgeBases = useCallback(
    async (options?: { force?: boolean }) => {
      try {
        const list = await listKnowledgeBases({ force: options?.force });
        setKnowledgeBases(list);
        setKnowledgeBasesLoaded(true);
      } catch {
        setKnowledgeBasesLoaded(false);
        setKnowledgeBases([]);
      }
    },
    [],
  );

  /* Load KBs.
   *
   * Switching sessions remounts this page (the session id is a route
   * segment), so these mount-time loads run again on every switch. They read
   * through the shared client cache rather than forcing a refetch: forcing
   * would put a handful of session-independent requests on the wire in
   * parallel with the session fetch itself, and they'd compete for the same
   * six connections — that, not the conversation's length, is what used to
   * make opening a chat feel slow. The focus/visibility listener below is
   * what keeps these values fresh. */
  useEffect(() => {
    void refreshKnowledgeBases();
  }, [refreshKnowledgeBases]);

  // A physical KB delete does not cascade into persisted session preferences.
  // Reconcile only after a successful fetch: an empty result then means every
  // KB was deleted, while a failed request must keep the existing selection.
  useEffect(() => {
    if (!knowledgeBasesLoaded) return;
    const selected = state.knowledgeBases;
    const pruned = selected.filter((name) => availableKbNames.has(name));
    if (pruned.length !== selected.length) setKBs(pruned);
  }, [availableKbNames, knowledgeBasesLoaded, state.knowledgeBases, setKBs]);

  const toolScope = workbenchCourse ? JSON.stringify([prefillAccountEpoch, courseWorkspaceId, courseId]) : null;
  const [labScope, setLabScope] = useState<string | null>(null);
  const toolsRequest = useRef<symbol | null>(null);
  const refreshUserEnabledTools = useCallback(
    async (options?: { force?: boolean }) => {
      const request = Symbol();
      toolsRequest.current = request;
      try {
        if (!toolScope) {
          const list = await getEnabledOptionalTools({ force: options?.force });
          if (request === toolsRequest.current) setUserEnabledTools(list);
          return false;
        }
        const response = await apiFetch(apiUrl("/api/tools"), { cache: "no-store" });
        if (!response.ok) throw new Error("Tools unavailable");
        const data = await response.json();
        if (request !== toolsRequest.current) return false;
        setUserEnabledTools(Array.isArray(data.enabled_optional_tools) ? data.enabled_optional_tools : []);
        // Older catalogs list run_reasoning_lab even when the runtime gate is off.
        const enabled = data.reasoning_labs_enabled === true;
        setLabScope(enabled ? toolScope : null);
        return enabled;
      } catch {
        if (request === toolsRequest.current) {
          setUserEnabledTools([]);
          setLabScope(null);
        }
        return false;
      }
    },
    [toolScope],
  );

  /* Load user tool prefs */
  useEffect(() => {
    setLabScope(null);
    void refreshUserEnabledTools();
    return () => { toolsRequest.current = null; };
  }, [refreshUserEnabledTools]);

  useEffect(() => {
    if (state.llmSelection || !activeLLMDefault) return;
    setLLMSelection(activeLLMDefault);
  }, [activeLLMDefault, setLLMSelection, state.llmSelection]);

  const modelConnectScope = `${draftSlot ?? ""}|${state.workspaceId ?? ""}`;
  const modelConnectScopeRef = useRef(modelConnectScope);
  useEffect(() => {
    if (modelConnectScopeRef.current === modelConnectScope) return;
    modelConnectScopeRef.current = modelConnectScope;
    // Switching course/space closes the connection card and drops the
    // "connected" cue; it never sends the previous unsent question.
    setModelConnectOpen(false);
    setModelConnectedNotice(false);
  }, [modelConnectScope]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const refresh = () => {
      void refreshKnowledgeBases({ force: true });
      void refreshLLMOptions({ force: true, background: true });
      // Picks up toggles the user changed in another tab (/settings#tools).
      invalidateEnabledOptionalToolsCache();
      void refreshUserEnabledTools({ force: true });
    };
    const refreshWhenVisible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    window.addEventListener("focus", refresh);
    window.addEventListener("pageshow", refresh);
    document.addEventListener("visibilitychange", refreshWhenVisible);
    return () => {
      window.removeEventListener("focus", refresh);
      window.removeEventListener("pageshow", refresh);
      document.removeEventListener("visibilitychange", refreshWhenVisible);
    };
  }, [refreshKnowledgeBases, refreshLLMOptions, refreshUserEnabledTools]);

  /* Composer setup requested by the URL that opened this page. Runs once:
     from here on the composer is the user's to change. */
  useEffect(() => {
    if (launchIntentAppliedRef.current) return;
    const intent = readChatLaunchIntent(launchSearch);
    // Capability identity is backend-owned. Do not resolve a deep link against
    // the temporary chat-only fallback while the catalog request is in flight.
    if (intent.capability !== null && isCapabilityCatalogLoading) return;
    launchIntentAppliedRef.current = true;
    if (intent.capability !== null) handleSelectCapability(intent.capability);
    else if (intent.tools.length) {
      const valid = intent.tools.filter((t): t is ToolName =>
        ALL_TOOLS.some((d) => d.name === t),
      );
      if (valid.length) setTools(Array.from(new Set(valid)));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draftRouteKey, isCapabilityCatalogLoading, launchSearch]);

  // Resolve task links against the real account board after the fresh chat has
  // entered its content workspace. A URL cannot attach an arbitrary task ID.
  useEffect(() => {
    if (sessionIdParam || state.sessionId || state.messages.length || taskLaunch.status !== "ready") return;
    if ((state.workspaceId ?? "") !== (requestedWorkspaceId ?? "")) return;
    const key = `${state.sessionKey}:${requestedTaskId}`;
    if (taskLaunchAppliedRef.current === key) return;
    taskLaunchAppliedRef.current = key;
    const task = taskLaunch.task;
    setDraftTaskSelections(value => ({ ...value, [state.sessionKey]: [task.id] }));
    setCourseId(task.course_id ?? "");
    if (task.explanation_language && task.explanation_language !== "auto") {
      handleReplyLanguageChange(task.explanation_language);
    }
    launchCourseRef.current = task.course_id || null;
    setAppliedTaskLaunchKey(key);
  }, [sessionIdParam, state.sessionId, state.messages.length, state.sessionKey, state.workspaceId, requestedWorkspaceId, requestedTaskId, taskLaunch, setCourseId, handleReplyLanguageChange]);

  /* What a conversation inherits from the course it opens in: its mode, its
     persona, and its material.

     The server has always been willing to supply these (`_apply_course_defaults`
     in turn_runtime) — but only for a payload that omits the fields, and this
     composer always sends all three, so the branch never ran for anyone using
     the app. Doing it here instead also puts the inheritance where the learner
     can see it: the mode chip and the knowledge-base selection visibly become
     the course's before they type, and stay theirs to override.

     Applied once, and only to a conversation launched into the course with
     nothing said yet: an explicit `?capability=` is the learner being specific
     and outranks the course, and a transcript already underway keeps whatever
     it has been running as. */
  useEffect(() => {
    if (courseDefaultsAppliedRef.current) return;
    const launched = launchCourseRef.current;
    if (!launched || !courses.length || hasMessages) return;
    const course = courses.find((item) => item.id === launched);
    if (!course) return;
    courseDefaultsAppliedRef.current = true;
    const explicitCapability = readChatLaunchIntent(launchSearch).capability;
    if (!fromStudio && explicitCapability === null && course.default_capability) {
      handleSelectCapability(course.default_capability);
    }
    if (course.default_persona) setPersonaSelection(course.default_persona);
    // The course's own reading is what a conversation inside it should be able
    // to search. Only seeds an untouched selection — never clears one the
    // learner already made.
    const courseKbs = course.resources
      .filter((resource) => resource.kind === "knowledge_base")
      .map((resource) => resource.ref_id);
    if (courseKbs.length && state.knowledgeBases.length === 0) {
      setKBs(courseKbs);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [courses, hasMessages, courseId]);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      const t = e.target as Node;
      if (
        capMenuRef.current &&
        !capMenuRef.current.contains(t) &&
        capBtnRef.current &&
        !capBtnRef.current.contains(t)
      )
        setCapMenuOpen(false);
      if (
        spaceMenuRef.current &&
        !spaceMenuRef.current.contains(t) &&
        spaceBtnRef.current &&
        !spaceBtnRef.current.contains(t)
      )
        setSpaceMenuOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  // Keep state.enabledTools = (user's toggleable set) ∩ (capability's allowed
  // set). Re-runs when the user flips a toggle in /settings#tools or when
  // the active capability changes. The composer no longer owns this — the
  // /settings#tools page is the single switchboard.
  useEffect(() => {
    if (userEnabledTools === null) return;
    const allowed = new Set(activeCap.allowedTools);
    const next = userEnabledTools.filter((tool) =>
      allowed.has(tool as ToolName),
    );
    const current = state.enabledTools;
    const same =
      current.length === next.length &&
      current.every((tool, idx) => tool === next[idx]);
    if (!same) setTools(next);
  }, [activeCap.allowedTools, setTools, state.enabledTools, userEnabledTools]);

  /* ---- handlers ---- */

  /* Changing the course from the composer. An existing conversation is moved
     right away rather than at the next turn: the sidebar groups by this, so a
     move the learner made but never "confirmed" by typing would look like it
     did not take. A conversation with no session yet has nothing to write to —
     its binding rides along with the first turn's `_course_id`. */
  const studioNavigationRef = useRef(0);
  useEffect(() => () => { studioNavigationRef.current++; }, []);
  const navigateWithinStudio = useCallback(async (href: string) => {
    const revision = ++studioNavigationRef.current;
    try {
      await flushConversationDraft();
      if (revision === studioNavigationRef.current) router.push(href);
    } catch {
      notify(t("Could not save the draft. Free browser storage before switching workspaces."), { tone: "error" });
    }
  }, [router, t]);
  const benchScope = JSON.stringify([prefillAccountEpoch, courseWorkspaceId, courseId, originKey, appLanguage]);
  const [pinned, setPinned] = useState<(ChatBench & { scope: string; answer?: number }) | null>(null);
  const [dismissed, setDismissed] = useState<string>();
  const [choice, setChoice] = useState<{ scope: string; input: CourseLabInput }>();
  const visible = useMemo(() => buildVisiblePath(state.messages, state.selectedBranches).messages,
    [state.messages, state.selectedBranches]);
  const tail = visible.at(-1);
  const frames = tail?.role === "assistant" ? tail.events ?? [] : [];
  const turnId = state.isStreaming ? state.activeTurnId ?? null :
    frames.findLast(frame => frame.turn_id)?.turn_id ?? null;
  const labEnabled = workbenchCourse && !courseUnavailable && !courseLaunchMessage && !requestedTaskId &&
    !selectedAgentSessions.length && !agendaChat && !awaitingUserReply &&
    (!state.activeCapability || state.activeCapability === "chat");
  const labInput = choice?.scope === benchScope ? choice.input : undefined;
  const labAvailable = labEnabled && toolScope !== null && labScope === toolScope;
  useEffect(() => {
    if (choice?.scope !== benchScope || state.isStreaming) setChoice(undefined);
  }, [benchScope, choice?.scope, state.isStreaming]);
  const bench = workbenchCourse && pinned?.scope === benchScope &&
    (!pinned.answer || visible.some(message => message.id === pinned.answer)) ? pinned : null;
  const showLab = useCallback((lab: NonNullable<ChatBench["lab"]>) => {
    setPinned({ scope: benchScope, lab, answer: tail?.id });
  }, [benchScope, tail?.id]);
  const openSource = useCallback((source: CourseCitation) => {
    setPinned(previous => ({ ...(previous?.scope === benchScope ? previous : {}), scope: benchScope, source }));
  }, [benchScope]);
  const sourceMaterial = searchParams.get("material");
  const sourceVersion = searchParams.get("version");
  const sourcePage = positiveParam(searchParams, "page");
  const sourceEntry = searchParams.get("bench") === "source" && requestedCourseId === courseId &&
    sourceMaterial && sourceVersion && sourcePage && workbenchCourse;
  const sourceKey = sourceEntry ? JSON.stringify([benchScope, sourceMaterial, sourceVersion, sourcePage]) : "";
  const initialSource = useRef("");
  useEffect(() => {
    if (!sourceKey || initialSource.current === sourceKey) return;
    initialSource.current = sourceKey;
    openSource({ materialId: sourceMaterial!, version: sourceVersion!, page: sourcePage!,
      pointId: "", title: workbenchCopy.card, pageKind: "page" });
  }, [openSource, sourceKey, sourceMaterial, sourcePage, sourceVersion, workbenchCopy.card]);

  const studyNavigation = useMemo(() => {
    if (!courseId) return undefined;
    const workspace = courseWorkspaceId;
    const sessionId = state.sessionId;
    const conversationHref = !sessionId ? "" : studioChat
      ? studioConversationHref({ workspace, scope: courseScope(courseId), sessionId, embedded, taskId: requestedTaskId ?? undefined, card: cardRef, returnTo })
      : scopedUrl(`/chat/${encodeURIComponent(sessionId)}`, workspace);
    return { workspace, conversationHref, navigate: navigateWithinStudio,
      onOpenCitation: bench ? openSource : undefined };

  }, [courseId, courseWorkspaceId, state.sessionId, studioChat, embedded, requestedTaskId, cardRef, returnTo, navigateWithinStudio, bench, openSource]);
  const changeStudyScope = useCallback(async (nextScope: string) => {
    if (nextScope === studyScope && studioChat) return;
    const revision = ++studioNavigationRef.current;
    const workspace = state.workspaceId ?? requestedWorkspaceId ?? "";
    const targetCourse = scopedCourseId(nextScope);
    if (targetCourse && !courses.some(course => course.id === targetCourse)) return;
    try {
      await flushConversationDraft();
      const latestAssistant = [...state.messages].reverse().find(message => message.role === "assistant");
      if (agendaChat && nextScope !== AGENDA_SCOPE && latestAssistant?.events?.some(event =>
        event.type === "result" && event.source === STUDY_AGENDA && event.metadata.agenda_view === "choose_course",
      )) {
        const question = [...state.messages].reverse().find(message => message.role === "user")?.content;
        if (question) await saveWorkspaceDraft({ text: question, attachments: [] }, workspace, studioDraftSlot(nextScope), { seed: true });
      }
      const sessions = await recentStudySessions(workspace, true);
      if (revision !== studioNavigationRef.current || activeWorkspaceId() !== workspace) return;
      const plan = planStudioScopeSwitch({ workspace, scope: nextScope, sessions, embedded, returnTo });
      if (plan.sessionId) {
        preparedScopeDraftRef.current = null;
        startSessionLoad(plan.sessionId);
      } else {
        const targetRouteKey = JSON.stringify([
          workspace || null,
          targetCourse || null,
          null,
          nextScope === AGENDA_SCOPE,
          targetCourse && prefillAccountEpoch > recoveryIdentitySettledEpoch() ? prefillAccountEpoch : 0,
        ]);
        const sessionKey = openDraft({
          scope: nextScope,
          workspaceId: workspace || null,
          routeKey: targetRouteKey,
        });
        preparedScopeDraftRef.current = { routeKey: targetRouteKey, sessionKey };
      }
      router.push(plan.href, { scroll: false });
    } catch {
      notify(t("Try again"), { tone: "error" });
    }
  }, [agendaChat, courses, embedded, openDraft, prefillAccountEpoch, requestedWorkspaceId, router, startSessionLoad, state.messages, state.workspaceId, studioChat, studyScope, returnTo, t]);

  const handleSelectCourse = useCallback((nextCourseId: string) => {
    if (nextCourseId === courseId) return;
    if (state.sessionId || state.messages.length || studioChat) {
      void changeStudyScope(nextCourseId ? courseScope(nextCourseId) : GENERAL_SCOPE);
    } else {
      if (openingCourseLink) setCourseSelectionOverride({ routeKey: draftRouteKey, sessionKey: state.sessionKey });
      setCourseId(nextCourseId);
    }
  }, [changeStudyScope, courseId, draftRouteKey, openingCourseLink, setCourseId, state.messages.length, state.sessionId, state.sessionKey, studioChat]);

  const handleSelectCapability = useCallback(
    (value: string) => {
      const cap =
        capabilities.find((capability) => !capability.legacy && capability.value === value) ??
        capabilities.find((capability) => capability.value === "") ??
        getChatCapability("");
      setCapability(cap.value || null);
      // Per-capability tool selection now derives from the user's saved
      // settings (/settings#tools) intersected with the capability's
      // allow-list.
      const baseline =
        userEnabledTools === null ? cap.allowedTools : userEnabledTools;
      const enabledToolsForCap = baseline.filter((tool) =>
        cap.allowedTools.includes(tool as ToolName),
      );
      setTools(enabledToolsForCap);
      // Switching capability invalidates any prior config confirmation —
      // the new capability has its own form that needs explicit confirm.
      setCapabilityConfigConfirmed(false);
      setCapMenuOpen(false);
    },
    [capabilities, setCapability, setTools, userEnabledTools],
  );

  const fileToAttachment = fileToPendingAttachment;

  const showAttachmentError = useCallback((message: string) => {
    setAttachmentError(message);
    if (attachmentErrorTimer.current) {
      clearTimeout(attachmentErrorTimer.current);
    }
    attachmentErrorTimer.current = setTimeout(() => {
      setAttachmentError(null);
      attachmentErrorTimer.current = null;
    }, 4000);
  }, []);

  const filterAndReportFiles = useCallback(
    (files: File[]): File[] => {
      const { accepted, rejected } = selectAttachmentFiles(
        files,
        attachments.reduce((total, item) => total + (item.size ?? 0), 0),
        attachmentLimits,
      );
      if (rejected.length) {
        const first = rejected[0];
        let msg: string;
        if (first.reason === "too_large") {
          msg = t("File too large: {{name}}", { name: first.name });
        } else if (first.reason === "quota") {
          msg = t("Too many files, skipped some");
        } else {
          msg = t("Unsupported file type: {{name}}", { name: first.name });
        }
        showAttachmentError(msg);
      }
      return accepted;
    },
    [attachments, attachmentLimits, showAttachmentError, t],
  );

  const handlePaste = useCallback(
    async (event: React.ClipboardEvent) => {
      const items = Array.from(event.clipboardData.items);
      const files = items
        .filter((item) => item.kind === "file")
        .map((item) => item.getAsFile())
        .filter((f): f is File => f !== null);
      const accepted = filterAndReportFiles(files);
      if (!accepted.length) return;
      event.preventDefault();
      const next = await Promise.all(accepted.map(fileToAttachment));
      setAttachments((prev) => [...prev, ...next]);
    },
    [fileToAttachment, filterAndReportFiles],
  );

  const removeAttachment = useCallback((index: number) => {
    setAttachments((prev) => prev.filter((_, i) => i !== index));
  }, []);

  const handlePreviewPendingAttachment = useCallback(
    (index: number) => {
      const a = attachments[index];
      if (!a) return;
      setPreview({
        epoch: recoveryPrincipalEpoch(),
        source: {
          filename: a.filename,
          mimeType: a.mimeType,
          type: a.type,
          base64: a.base64,
          size: a.size,
        },
      });
    },
    [attachments],
  );

  // Fold all messages once per state.messages change to power the
  // SessionActivityPanel on the right (tools, KBs, space refs, attachments).
  const sessionActivity = useMemo(
    () =>
      buildSessionActivity(state.messages, {
        availableKbNames: knowledgeBasesLoaded ? availableKbNames : undefined,
      }),
    [state.messages, availableKbNames, knowledgeBasesLoaded],
  );

  // Context-window readout for the composer chip: the newest turn that was
  // actually measured. Walking newest-first is what keeps the number steady
  // while a new turn streams — the in-flight assistant message has no result
  // event yet, so the walk falls through to the last completed turn and the
  // chip flips exactly once, when the new measurement lands.
  const contextBudget = useContextBudget(state.messages);

  /**
   * Capability-config card rendered at the bottom of the Activity panel.
   *
   * Returns null for capabilities that don't need explicit configuration
   * (Chat / Solve) — the Activity panel falls back to its standard
   * sections (tools, KBs, space, attachments) plus the empty-state card.
   *
   * For Quiz / Animator / Visualize / Research, we wrap the matching bare
   * ConfigPanel in a `CapabilityConfigCard` that provides the header,
   * Confirm button, and validation-error display. The Confirm gate is
   * wired through `capabilityConfigConfirmed` / `handleConfirmCapabilityConfig`.
   */
  const capabilityConfigSection = useMemo(() => {
    if (!capabilityNeedsConfig) return null;
    if (isQuizMode) {
      return (
        <CapabilityConfigCard
          capability="deep_question"
          confirmed={capabilityConfigConfirmed}
          canConfirm={quizValidationErrors.length === 0}
          validationErrors={quizValidationErrors}
          onConfirm={handleConfirmCapabilityConfig}
        >
          <QuizConfigPanel
            value={quizConfig}
            onChange={handleChangeQuizConfig}
            uploadedPdf={quizPdf}
            onUploadPdf={handleUploadQuizPdf}
          />
        </CapabilityConfigCard>
      );
    }
    if (isVisualizeMode) {
      return (
        <CapabilityConfigCard
          capability="visualize"
          confirmed={capabilityConfigConfirmed}
          canConfirm
          onConfirm={handleConfirmCapabilityConfig}
        >
          <VisualizeConfigPanel
            value={visualizeConfig}
            onChange={handleChangeVisualizeConfig}
          />
        </CapabilityConfigCard>
      );
    }
    // Research: forward validation errors so the user sees what's missing
    // before they hit Confirm. `canConfirm` only flips false when there's
    // an actual error (e.g. mode/depth not selected).
    const researchErrorMessages = Object.values(researchValidation.errors);
    return (
      <CapabilityConfigCard
        capability="deep_research"
        confirmed={capabilityConfigConfirmed}
        canConfirm={researchErrorMessages.length === 0}
        validationErrors={researchErrorMessages}
        onConfirm={handleConfirmCapabilityConfig}
      >
        <ResearchConfigPanel
          value={researchConfig}
          errors={researchValidation.errors}
          onChange={handleChangeResearchConfig}
        />
      </CapabilityConfigCard>
    );
  }, [
    capabilityNeedsConfig,
    isQuizMode,
    isVisualizeMode,
    capabilityConfigConfirmed,
    handleConfirmCapabilityConfig,
    quizConfig,
    quizValidationErrors,
    quizPdf,
    handleChangeQuizConfig,
    handleUploadQuizPdf,
    visualizeConfig,
    handleChangeVisualizeConfig,
    researchConfig,
    researchValidation.errors,
    handleChangeResearchConfig,
  ]);

  // Clicking an attachment (from the Activity home or from a chat message)
  // routes into the panel as a new file tab. It auto-opens and the
  // preference is persisted so a follow-up click feels instant.
  const handlePreviewMessageAttachment = useCallback((a: MessageAttachment) => {
    viewerPanelRef.current?.openFileTab(a);
  }, []);

  // Event-delegated link interception inside the messages container. When
  // the user clicks an http(s) link in an assistant message, we open it as
  // a Viewer tab instead of letting the browser navigate / open a new tab.
  // Cmd/ctrl/shift + click keep their standard meaning (open in browser).
  const handleMessagesClick = useCallback((event: React.MouseEvent) => {
    if (event.defaultPrevented) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
      return;
    if (event.button !== 0) return;
    const target = event.target as HTMLElement | null;
    if (!target) return;
    const anchor = target.closest<HTMLAnchorElement>("a[href]");
    if (!anchor) return;
    const href = anchor.getAttribute("href");
    if (!href) return;
    if (!/^https?:\/\//i.test(href)) return;
    event.preventDefault();
    viewerPanelRef.current?.openWebTab(href);
  }, []);

  const handleMessagesSelection = useCallback(() => {
    const container = messagesContainerRef.current;
    const selection = window.getSelection();
    if (
      !container ||
      !selection ||
      selection.isCollapsed ||
      !selection.rangeCount
    ) {
      setSelectionTutorPrompt(null);
      return;
    }
    const range = selection.getRangeAt(0);
    if (!container.contains(range.commonAncestorContainer)) {
      setSelectionTutorPrompt(null);
      return;
    }
    const text = textFromDomSelection(selection);
    if (text.length < 2) {
      setSelectionTutorPrompt(null);
      return;
    }

    const messageElementForNode = (node: Node | null): HTMLElement | null => {
      const element =
        node instanceof HTMLElement ? node : (node?.parentElement ?? null);
      return element?.closest<HTMLElement>("[data-chat-message-id]") ?? null;
    };
    const anchorMessage = messageElementForNode(selection.anchorNode);
    const focusMessage = messageElementForNode(selection.focusNode);
    if (!anchorMessage || anchorMessage !== focusMessage) {
      setSelectionTutorPrompt(null);
      return;
    }
    const sourceMessageId = Number(anchorMessage.dataset.chatMessageId);
    const sourceMessage = state.messages.find(
      (message) => message.id === sourceMessageId,
    );
    if (!Number.isInteger(sourceMessageId) || !sourceMessage) {
      setSelectionTutorPrompt(null);
      return;
    }

    const rects = range.getClientRects();
    const rect =
      rects.length > 0
        ? rects[rects.length - 1]
        : range.getBoundingClientRect();
    const buttonWidth = 118;
    const buttonHeight = 38;
    const left = Math.max(
      12,
      Math.min(rect.right - buttonWidth, window.innerWidth - buttonWidth - 12),
    );
    const below = rect.bottom + 8;
    const top =
      below + buttonHeight <= window.innerHeight - 12
        ? below
        : Math.max(12, rect.top - buttonHeight - 8);
    setSelectionTutorPrompt({
      text,
      sourceMessageId,
      sourceMessageText: sourceMessage.content,
      sourceMessageRole: sourceMessage.role,
      left,
      top,
    });
  }, [messagesContainerRef, state.messages]);

  const openSelectionTutor = useCallback(() => {
    if (!selectionTutorPrompt) return;
    viewerPanelRef.current?.openSelectionTutorTab(
      {
        selectedText: selectionTutorPrompt.text,
        parentSessionId: state.sessionId,
        sourceMessageId: selectionTutorPrompt.sourceMessageId,
        sourceMessageText: selectionTutorPrompt.sourceMessageText,
        sourceMessageRole: selectionTutorPrompt.sourceMessageRole,
      },
      state.language,
    );
    setSelectionTutorPrompt(null);
    window.getSelection()?.removeAllRanges();
  }, [selectionTutorPrompt, state.language, state.sessionId]);

  const handleMessagesCopy = useCallback(
    (event: React.ClipboardEvent<HTMLDivElement>) => {
      const selection = window.getSelection();
      const container = messagesContainerRef.current;
      if (!selection || !container || selection.isCollapsed) return;
      if (
        !selection.rangeCount ||
        !container.contains(selection.getRangeAt(0).commonAncestorContainer)
      ) {
        return;
      }
      const remapped = textFromDomSelection(selection);
      const raw = normalizeSelectedText(selection.toString());
      if (!remapped || remapped === raw) return;
      event.clipboardData.setData("text/plain", remapped);
      event.preventDefault();
    },
    [messagesContainerRef],
  );

  const handleClosePreview = useCallback(() => {
    setPreview(null);
  }, []);

  const handleDragEnter = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    dragCounter.current += 1;
    if (e.dataTransfer.types.includes("Files")) setDragging(true);
  }, []);

  const handleDragLeave = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    dragCounter.current -= 1;
    if (dragCounter.current === 0) setDragging(false);
  }, []);

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
  }, []);

  const handleDrop = useCallback(
    async (e: React.DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      setDragging(false);
      dragCounter.current = 0;
      const accepted = filterAndReportFiles(Array.from(e.dataTransfer.files));
      if (!accepted.length) return;
      const next = await Promise.all(accepted.map(fileToAttachment));
      setAttachments((prev) => [...prev, ...next]);
    },
    [fileToAttachment, filterAndReportFiles],
  );

  const handleAddFiles = useCallback(
    async (files: File[]) => {
      const accepted = filterAndReportFiles(files);
      if (!accepted.length) return;
      const next = await Promise.all(accepted.map(fileToAttachment));
      setAttachments((prev) => [...prev, ...next]);
    },
    [fileToAttachment, filterAndReportFiles],
  );

  // Connected subagents are stored as ``type: subagent`` KBs. Derive the
  // selected one before the send callback so the callback can depend on the
  // current selection instead of capturing an undeclared-later value.
  const agentOptions = useMemo(
    () =>
      knowledgeBases
        .filter((kb) => kb.metadata?.type === "subagent" && kb.metadata?.agent_kind !== "partner")
        .map((kb) => ({ name: kb.name, kind: kb.metadata?.agent_kind })),
    [knowledgeBases],
  );
  const agentKinds = useMemo(
    () => new Map(agentOptions.map(agent => [agent.name, agent.kind || "subagent"])),
    [agentOptions],
  );
  const agentNameSet = useMemo(() => new Set(agentKinds.keys()), [agentKinds]);
  const selectedAgent = useMemo(
    () => state.knowledgeBases.find((name) => agentNameSet.has(name)) ?? null,
    [state.knowledgeBases, agentNameSet],
  );
  // How many times DeepTutor may consult the selected agent this turn. Seeded
  // from the configured default; the composer's stepper overrides it per turn.
  const [subagentBudget, setSubagentBudget] = useState<number | null>(null);
  const [selectedPartner, setSelectedPartner] = useState<string | null>(null);
  const [selectedPartnerGroup, setSelectedPartnerGroup] = useState<string | null>(null);



  const sendTarget = JSON.stringify([state.sessionKey, sessionIdParam, state.workspaceId, studyScope]);
  const liveSendState = useRef<{ target: string; streaming: boolean; lab?: CourseLabInput } | null>(null);
  useLayoutEffect(() => {
    liveSendState.current = { target: sendTarget, streaming: state.isStreaming, lab: labInput };
    return () => { liveSendState.current = null; };
  }, [sendTarget, state.isStreaming, labInput]);

  const handleSend = useCallback(
    async (content: string, agendaView?: AgendaView, courseLab?: CourseLabInput) => {
      if (offline || studioOpening || studioModelMissing || cardUnavailable || courseUnavailable || state.isStreaming && !awaitingUserReplyRef.current) return false;
      if (modelSetupV1 && modelConnectedNotice) setModelConnectedNotice(false);
      const launchMessage = courseLaunchMessage || taskLaunchMessage;
      if (launchMessage) {
        notify(launchMessage, { tone: "error" });
        return false;
      }
      // An existing session saves its selector before the next turn starts.
      // The composer may be used immediately after changing the dropdown.
      const languageSave = replyLanguageSaveRef.current;
      if (languageSave && languageSave.key === state.sessionKey && !await waitForReplyLanguageSave(languageSave.pending)) return false;
      if (liveSendState.current?.target !== sendTarget) return false;
      if (agendaChat) {
        if (!content.trim()) return false;
        const admitted = await sendMessage(content, undefined, {
          timezone: Intl.DateTimeFormat().resolvedOptions().timeZone ?? "UTC",
          ...(agendaView ? { view: agendaView } : {}),
        }, undefined, undefined, { resolveOnAdmission: true });
        if (admitted && liveSendState.current?.target === sendTarget) shouldAutoScrollRef.current = true;
        return admitted;
      }
      // A turn paused on a question: what the user typed is their answer, not
      // a new message. Routing it here means the card is one way to answer,
      // not the only one — and a card that never rendered no longer strands
      // the learner with a turn they can only cancel.
      let replyResumedAsNewMessage = false;
      if (awaitingUserReplyRef.current) {
        if (!content.trim()) return false;
        try {
          if (await submitUserReply({ text: content })) {
            if (liveSendState.current?.target === sendTarget) shouldAutoScrollRef.current = true;
            return true;
          }
        } catch {
          notify(t(COMMAND_CONFIRMATION_FAILED), { tone: "error" });
          return false;
        }
        if (liveSendState.current?.target !== sendTarget) return false;
        if (liveSendState.current.streaming) {
          notify(t(COMMAND_CONFIRMATION_FAILED), { tone: "error" });
          return false;
        }
        replyResumedAsNewMessage = true;
      }
      if (
        (!content &&
          !attachments.length &&
          !selectedBookReferences.length &&
          !selectedReadingReferences.length &&
          !selectedNotebookRecords.length &&
          !selectedHistorySessions.length &&
          !selectedAgentSessions.length &&
          !selectedQuestionEntries.length &&
          !selectedMemoryFiles.length) ||
        liveSendState.current.streaming
      )
        return false;

      const quizPrompt = content.trim().toLowerCase();
      const isPlaceholderQuizPrompt = new Set([
        "开始",
        "开始生成",
        "生成",
        "生成题目",
        "start",
        "generate",
      ]).has(quizPrompt);
      const hasQuizSource = Boolean(content.trim()) && !isPlaceholderQuizPrompt;
      if (
        isQuizMode &&
        quizConfig.mode === "custom" &&
        !hasQuizSource &&
        !attachments.length &&
        !selectedBookReferences.length &&
        !selectedReadingReferences.length &&
        !selectedNotebookRecords.length &&
        !selectedHistorySessions.length &&
        !selectedAgentSessions.length &&
        !selectedQuestionEntries.length &&
        !selectedMemoryFiles.length
      ) {
        setQuizValidationErrors([
          t(
            "Please provide a topic, for example: generate questions about limits.",
          ),
        ]);
        ensureActivityPanelOpen();
        return false;
      }

      let extraAttachments = attachments.map((a) => ({
        type: a.type,
        filename: a.filename,
        base64: a.base64,
        mime_type: a.mimeType,
      }));
      let config: Record<string, unknown> | undefined;

      if (isQuizMode) {
        config = buildQuizWSConfig(quizConfig);
        if (quizConfig.mode === "mimic" && quizPdf) {
          const b64 = extractBase64FromDataUrl(
            await readFileAsDataUrl(quizPdf),
          );
          if (liveSendState.current?.target !== sendTarget || liveSendState.current.streaming) return false;
          extraAttachments = [
            ...extraAttachments,
            {
              type: "pdf",
              filename: quizPdf.name,
              base64: b64,
              mime_type: "application/pdf",
            },
          ];
        }
      }
      if (isVisualizeMode) config = buildVisualizeWSConfig(visualizeConfig);
      if (isResearchMode) {
        if (!researchValidation.valid) return false;
        config = buildResearchWSConfig(researchConfig);
      }
      // When a connected agent is selected, carry the per-turn consult budget
      // (how many times DeepTutor may ask it) so the subagent capability uses it.
      if (selectedAgent && subagentBudget) {
        config = { ...(config ?? {}), subagent_consult_budget: subagentBudget };
      }
      if (selectedPartner) config = { ...(config ?? {}), consult_partner_id: selectedPartner };
      if (selectedPartnerGroup) config = { ...(config ?? {}), partner_discussion_group_id: selectedPartnerGroup };
      // Sent on every turn, including empty to mean "not in a course". The
      // server treats the key's presence as explicit and writes it to the
      // session's preferences, so the pill's state and the conversation's real
      // binding can never drift apart — and detaching actually detaches.
      config = { ...(config ?? {}), _course_id: courseId,
        ...(cardRef ? { _studio_card: cardRef } : {}),
        _resource_reuse: resourceReuse.policy,
        _persistent_knowledge_bases: retainedKnowledgeBases(state.knowledgeBases, agentNameSet, resourceReuse.policy),
      };
      if (workbenchTeaching && teachingMode) config.teaching_mode = teachingMode;

      if (!state.sessionId && draftTaskIds.length) {
        config = { ...(config ?? {}), linked_task_ids: draftTaskIds };
      }
      const memoryPayload = [...memoryReferencesPayload];
      const messageContent =
        content ||
        (selectedNotebookRecords.length ||
        selectedBookReferences.length ||
        selectedReadingReferences.length ||
        selectedHistorySessions.length ||
        selectedAgentSessions.length ||
        selectedQuestionEntries.length ||
        memoryPayload.length
          ? t("Please use the selected context to help with this request.")
          : "") ||
        (attachments.some((a) => a.type === "image")
          ? t("Please analyze the attached image(s).")
          : "");
      // Persona is NOT passed per-call here: it is a session-level
      // preference (state.personaSelection) that sendMessage resolves and
      // sends with every turn.
      const admitted = await sendMessage(
        messageContent,
        extraAttachments,
        config,
        notebookReferencesPayload,
        historyReferencesPayload,
        {
          resolveOnAdmission: true,
          ...(courseLab ? { courseLab } : {}),
          bookReferences: bookReferencesPayload,
          readingReferences: readingReferencesPayload,
        },
        questionNotebookReferencesPayload,
        undefined,
        memoryPayload,
      );
      if (!admitted) return false;
      if (liveSendState.current?.target !== sendTarget) return true;
      if (replyResumedAsNewMessage) notify(t(REPLY_SENT_AS_NEW_MESSAGE));
      setKBs(retainedKnowledgeBases(state.knowledgeBases, agentNameSet, resourceReuse.policy));
      if (!resourceReuse.policy.persona) setPersonaSelection("");
      setResourceSelection({skills: resourceReuse.policy.skills ? state.resourceSelection.skills : [], mcp: resourceReuse.policy.mcp ? state.resourceSelection.mcp : []});
      shouldAutoScrollRef.current = true;
      if (!resourceReuse.policy.partner) setSelectedPartner((current) => current === selectedPartner ? null : current);
      if (!resourceReuse.policy.partner_group) setSelectedPartnerGroup((current) => current === selectedPartnerGroup ? null : current);
      if (!resourceReuse.policy.attachments) setAttachments((current) => unsubmittedSelections(current, attachments));
      if (!resourceReuse.policy.books) setSelectedBookReferences((current) => unsubmittedSelections(current, selectedBookReferences));
      if (!resourceReuse.policy.reading) setSelectedReadingReferences((current) => unsubmittedSelections(current, selectedReadingReferences));
      if (!resourceReuse.policy.notebooks) setSelectedNotebookRecords((current) => unsubmittedSelections(current, selectedNotebookRecords));
      if (!resourceReuse.policy.chat_history) setSelectedHistorySessions((current) => unsubmittedSelections(current, selectedHistorySessions));
      if (!resourceReuse.policy.my_agents) setSelectedAgentSessions((current) => unsubmittedSelections(current, selectedAgentSessions));
      if (!resourceReuse.policy.question_bank) setSelectedQuestionEntries((current) => unsubmittedSelections(current, selectedQuestionEntries));
      if (!resourceReuse.policy.memory) setSelectedMemoryFiles((current) => unsubmittedSelections(current, selectedMemoryFiles));
      return true;
    },
    [
      agendaChat, studioOpening, studioModelMissing, modelSetupV1, modelConnectedNotice, cardUnavailable, courseUnavailable, sendTarget,
      offline, courseLaunchMessage, taskLaunchMessage, cardRef, draftTaskIds, state.sessionId, resourceReuse, state.knowledgeBases, state.resourceSelection, agentNameSet, setKBs, setPersonaSelection, setResourceSelection,
      workbenchTeaching, teachingMode,
      attachments,
      bookReferencesPayload,
      courseId,
      readingReferencesPayload,
      historyReferencesPayload,
      isQuizMode,
      isResearchMode,
      isVisualizeMode,
      memoryReferencesPayload,
      notebookReferencesPayload,
      questionNotebookReferencesPayload,
      quizConfig,
      quizPdf,
      researchConfig,
      researchValidation,
      ensureActivityPanelOpen,
      selectedAgent,
      selectedHistorySessions,
      selectedAgentSessions,
      selectedMemoryFiles,
      selectedBookReferences,
      selectedReadingReferences,
      selectedNotebookRecords,
      selectedQuestionEntries,
      sendMessage,
      shouldAutoScrollRef,
      state.isStreaming,
      state.sessionKey,
      subagentBudget,
      selectedPartnerGroup,
      selectedPartner,
      submitUserReply,
      t,
      visualizeConfig,
    ],
  );



  // Answering a mastery card starts the next turn rather than resuming a
  // paused one: posing the question ended its turn. The learner's pick is the
  // message (a bare "C" reads fine directly under the card that offered it),
  // and ``masteryAnswer`` tells the backend which question it settles so the
  // engine has the answer committed before the tutor reads anything.
  const answerMasteryQuestion = useCallback(
    (answer: { questionId: string; text: string; answers?: Array<{ questionId: string; text: string }> }) => {
      const text = answer.text.trim();
      // One live turn per path: submitting into a running one is refused, and
      // ``false`` reopens the card rather than surfacing that refusal.
      if (!text || state.isStreaming) return false;
      sendMessage(
        text,
        undefined,
        undefined,
        undefined,
        undefined,
        {
          masteryAnswer: {
            question_id: answer.questionId,
            text,
            ...(answer.answers ? { answers: Object.fromEntries(answer.answers.map((item) => [item.questionId, item.text])) } : {}),
          },
        },
      );
      shouldAutoScrollRef.current = true;
      return true;
    },
    [sendMessage, shouldAutoScrollRef, state.isStreaming],
  );

  // Declining one is the same kind of move, and has to be a turn for the same
  // reason: the engine holds one open question per path, so a question left
  // open is the one the tutor's next ``mastery_quiz`` re-presents. The message
  // says out loud what the learner did, so the transcript still reads.
  const skipMasteryQuestion = useCallback(
    (questionId: string) => {
      if (!questionId || state.isStreaming) return false;
      sendMessage(
        t("Let's skip this question."),
        undefined,
        undefined,
        undefined,
        undefined,
        { masterySkip: { question_id: questionId } },
      );
      shouldAutoScrollRef.current = true;
      return true;
    },
    [sendMessage, shouldAutoScrollRef, state.isStreaming, t],
  );

  const handleRegenerateMessage = useCallback(() => {
    regenerateLastMessage();
  }, [regenerateLastMessage]);

  const handleResendMessage = useCallback(() => {
    setModelConnectedNotice(false);
    resendLastMessage();
  }, [resendLastMessage]);

  const handleToggleKB = useCallback(
    (name: string) => {
      const current = state.knowledgeBases;
      const providerOf = (kbName: string) => {
        const kb = knowledgeBases.find((item) => knowledgeBaseRef(item) === kbName);
        return kb?.metadata?.rag_provider || kb?.statistics?.rag_provider || "";
      };
      const selectingOss = providerOf(name) === "pageindex-oss";
      setKBs(
        current.includes(name)
          ? current.filter((kb) => kb !== name)
          : [
              ...(selectingOss
                ? current.filter((kb) => providerOf(kb) !== "pageindex-oss")
                : current),
              name,
            ],
      );
    },
    [knowledgeBases, setKBs, state.knowledgeBases],
  );

  // Real knowledge bases and connected subagents render as separate composer
  // controls even though both travel through the knowledge_bases request path.
  const kbOptions = useMemo(
    () => knowledgeBases.filter((kb) => kb.metadata?.type !== "subagent"),
    [knowledgeBases],
  );
  const selectedKbOnly = useMemo(
    () => state.knowledgeBases.filter((n) => !agentNameSet.has(n)),
    [state.knowledgeBases, agentNameSet],
  );
  const handleSelectAgent = useCallback(
    (name: string | null) => {
      // Single-select: clear any selected agent, then set the new one (if any).
      const withoutAgents = state.knowledgeBases.filter(
        (n) => !agentNameSet.has(n),
      );
      setKBs(name ? [...withoutAgents, name] : withoutAgents);
    },
    [setKBs, state.knowledgeBases, agentNameSet],
  );
  const handleSelectPartnerGroup = useCallback((id: string | null) => {
    setSelectedPartnerGroup(id);
    if (id) { setSelectedPartner(null); handleSelectAgent(null); }
  }, [handleSelectAgent]);
  const handleSelectPartner = useCallback((id: string | null) => {
    setSelectedPartner(id);
    if (id) { setSelectedPartnerGroup(null); handleSelectAgent(null); }
  }, [handleSelectAgent]);

  // Honor `?agent=<name>` once its connection KB has loaded: preselect it so a
  // partner opened from the partner list starts the chat already targeting it.
  useEffect(() => {
    if (agentPreselectDoneRef.current) return;
    const name = pendingAgentRef.current;
    if (!name || !agentNameSet.has(name)) return;
    agentPreselectDoneRef.current = true;
    handleSelectAgent(name);
  }, [agentNameSet, handleSelectAgent]);
  const handleSelectNotebookPicker = useCallback(() => {
    setShowNotebookPicker(true);
  }, []);
  const handleSelectBookPicker = useCallback(() => {
    setShowBookPicker(true);
  }, []);
  const handleSelectReadingPicker = useCallback(() => {
    setShowReadingPicker(true);
  }, []);
  const handleSelectHistoryPicker = useCallback(() => {
    setShowHistoryPicker(true);
  }, []);
  const handleSelectAgentsPicker = useCallback(() => {
    setShowAgentsPicker(true);
  }, []);
  const handleSelectQuestionBankPicker = useCallback(() => {
    setShowQuestionBankPicker(true);
  }, []);
  const handleSelectPersonaPicker = useCallback(() => {
    // The @space "Persona" entry now opens the session persona selector.
    setPersonaSelectorOpen(true);
  }, []);
  const handleSelectMemoryPicker = useCallback(() => {
    setShowMemoryPicker(true);
  }, []);
  const handleRemoveHistory = useCallback((sessionId: string) => {
    setSelectedHistorySessions((prev) =>
      prev.filter((item) => item.sessionId !== sessionId),
    );
  }, []);
  const handleRemoveAgent = useCallback((sessionId: string) => {
    setSelectedAgentSessions((prev) =>
      prev.filter((item) => item.sessionId !== sessionId),
    );
  }, []);
  const handleRemoveNotebook = useCallback((notebookId: string) => {
    setSelectedNotebookRecords((prev) =>
      prev.filter((record) => record.notebookId !== notebookId),
    );
  }, []);
  const handleRemoveBookReference = useCallback((bookId: string) => {
    setSelectedBookReferences((prev) =>
      prev.filter((record) => record.bookId !== bookId),
    );
  }, []);
  const handleRemoveReadingReference = useCallback((materialId: string) => {
    setSelectedReadingReferences((previous) =>
      previous.filter((record) => record.materialId !== materialId),
    );
  }, []);
  const handleRemoveQuestion = useCallback((entryId: number) => {
    setSelectedQuestionEntries((prev) =>
      prev.filter((entry) => entry.id !== entryId),
    );
  }, []);
  const handleClearPersona = useCallback(() => {
    setPersonaSelection("");
  }, [setPersonaSelection]);

  const handleToggleMemoryFile = useCallback((file: SpaceMemoryFile) => {
    setSelectedMemoryFiles((prev) =>
      prev.includes(file)
        ? prev.filter((item) => item !== file)
        : [...prev, file],
    );
  }, []);

  const handleCloseNotebookPicker = useCallback(() => {
    setShowNotebookPicker(false);
    setSpaceMenuOpen(true);
  }, []);
  const handleCloseBookPicker = useCallback(() => {
    setShowBookPicker(false);
    setSpaceMenuOpen(true);
  }, []);
  const handleCloseReadingPicker = useCallback(() => {
    setShowReadingPicker(false);
    setSpaceMenuOpen(true);
  }, []);
  const handleApplyBookReferences = useCallback(
    (references: SelectedBookReference[]) => {
      setSelectedBookReferences(references);
    },
    [],
  );
  const handleApplyReadingReferences = useCallback(
    (references: SelectedReadingReference[]) => {
      setSelectedReadingReferences(references);
    },
    [],
  );
  const handleApplyNotebookRecords = useCallback(
    (records: SelectedRecord[]) => {
      setSelectedNotebookRecords(records);
    },
    [],
  );
  const handleCloseHistoryPicker = useCallback(() => {
    setShowHistoryPicker(false);
    setSpaceMenuOpen(true);
  }, []);
  const handleApplyHistorySessions = useCallback(
    (sessions: SelectedHistorySession[]) => {
      setSelectedHistorySessions(sessions);
    },
    [],
  );
  const handleCloseAgentsPicker = useCallback(() => {
    setShowAgentsPicker(false);
    setSpaceMenuOpen(true);
  }, []);
  const handleApplyAgentSessions = useCallback(
    (sessions: SelectedHistorySession[]) => {
      setSelectedAgentSessions(sessions);
    },
    [],
  );
  const handleCloseQuestionBankPicker = useCallback(() => {
    setShowQuestionBankPicker(false);
    setSpaceMenuOpen(true);
  }, []);
  const handleApplyQuestionEntries = useCallback(
    (entries: SelectedQuestionEntry[]) => {
      setSelectedQuestionEntries(entries);
    },
    [],
  );
  const handleCloseMemoryPicker = useCallback(() => {
    setShowMemoryPicker(false);
    setSpaceMenuOpen(true);
  }, []);
  const handleApplyMemoryFiles = useCallback((files: SpaceMemoryFile[]) => {
    setSelectedMemoryFiles(files);
  }, []);
  const handleCloseSaveModal = useCallback(() => {
    setShowSaveModal(false);
    setLearningNoteSelection(null);
  }, []);

  const handleDownloadMarkdown = useCallback(() => {
    if (!state.messages.length) return;
    const title =
      state.messages
        .find((msg) => msg.role === "user")
        ?.content.trim()
        .slice(0, 80) || "Chat Session";
    downloadChatMarkdown(state.messages, { title, evidenceLabels: courseEvidenceLabels(t) });
  }, [state.messages, t]);

  const chineseStudio = appLanguage.startsWith("zh");
  const studioLabel = (zh: string, en: string) => chineseStudio ? zh : en;
  const scopedChatWorkspace = state.workspaceId ?? requestedWorkspaceId ?? "";
  const openSampleCitation = async () => {
    if (sampleCitationOpeningRef.current) return;
    sampleCitationOpeningRef.current = true;
    setSampleCitationOpening(true);
    try {
      const courseId = await openSampleSpace("probability", scopedChatWorkspace);
      let citation = "";
      try {
        // The exit is about evidence, not only about opening a sample shelf:
        // deep-link the first real knowledge point so the course page opens
        // its original passage immediately when it is available.
        const payload = await listCourseMaterials(courseId);
        citation = pickFirstCitation(payload.materials, appLanguage)?.point.id ?? "";
      } catch {
        // A materials read can lag sample creation. The course still opens at
        // its materials section, where the first-citation card is the fallback.
      }
      const query = citation ? `?citation=${encodeURIComponent(citation)}` : "";
      router.push(scopedUrl(`/courses/${encodeURIComponent(courseId)}${query}#materials`, scopedChatWorkspace));
    } catch {
      notify(studioLabel("示例引文暂时无法打开，请重试。", "The sample citation could not open. Try again."), { tone: "error" });
    } finally {
      sampleCitationOpeningRef.current = false;
      setSampleCitationOpening(false);
    }
  };
  const hasAgendaRecords = courses.some(course => course.status !== "archived") ||
    learnerTaskBoard?.cards.some(task => (task.workspace_id ?? "") === scopedChatWorkspace &&
      !task.archived && !task.skipped && task.status !== "done" && task.kind !== "idea");
  const agendaQuestions = hasAgendaRecords ? ([
    ["today", studioLabel("今天先做什么？", "What should I do first today?")],
    ["week", studioLabel("这周还有什么？", "What’s left this week?")],
    ...(courses.length ? [["progress", studioLabel("哪些知识点待确认？", "Which topics need confirmation?")]] : []),
  ] as [AgendaView, string][]) : [];

  const canSend = !(waitingForSessionBinding || sessionLoading || sessionLoadFailed || offline || courseLaunchMessage ||
    courseUnavailable || taskLaunchMessage || studioOpening || studioModelMissing || cardUnavailable);
  const registeredPort = useRef<AskPort | null>(null);
  const askPort = useMemo<AskPort>(() => ({
    focus() {
      if (registeredPort.current === askPort && liveSendState.current?.target === sendTarget) composerRef.current?.querySelector("textarea")?.focus();
    },
    stage(text) {
      const editor = composerRef.current?.querySelector("textarea");
      if (registeredPort.current !== askPort || !editor || editor.value || !text.trim() || !prefillInputRef.current ||
          sessionLoading || sessionLoadFailed || waitingForSessionBinding || studioOpening || awaitingUserReply || attachments.length ||
          liveSendState.current?.target !== sendTarget || liveSendState.current.streaming ||
          recoveryPrincipalEpoch() !== prefillAccountEpoch || activeWorkspaceId() !== scopedChatWorkspace) return false;
      prefillInputRef.current(text);
      return true;
    },
  }), [sessionLoading, sessionLoadFailed, waitingForSessionBinding, studioOpening, awaitingUserReply,
    attachments.length, sendTarget, composerRef, prefillAccountEpoch, scopedChatWorkspace]);
  useLayoutEffect(() => {
    registeredPort.current = askPort;
    onAskPort?.(askPort);
    return () => { registeredPort.current = null; onAskPort?.(null); };
  }, [askPort, onAskPort]);
  const focusedDraft = useRef<string | null>(null);
  useEffect(() => {
    if (questionDraftSlot(stagedDraft) && !sessionLoading && !waitingForSessionBinding && focusedDraft.current !== stagedDraft) {
      focusedDraft.current = stagedDraft;
      askPort.focus();
    }
  }, [askPort, sessionLoading, stagedDraft, waitingForSessionBinding]);

  const ChatSurface = embedded ? "div" : "main";
  const conversation = (
        <ChatSurface className="relative flex h-full min-w-0 flex-col overflow-hidden" data-studio-chat={studioChat || undefined}
          onKeyDownCapture={labInput ? event => {
            // The explicit Send control owns lab consent. Enter in the editor adds a line.
            if (event.target instanceof HTMLTextAreaElement && shouldSubmitOnEnter(event)) event.stopPropagation();
          } : undefined}>
          {studioChat && !scopeUnknown ? (
            <StudioChatControls
              embedded={embedded}
              compact={Boolean(bench)}
              workspace={scopedChatWorkspace}
              sessionId={state.sessionId || sessionIdParam}
              scope={studyScope}
              courses={courses}
              disabled={waitingForSessionBinding || studioOpening || sessionLoading || Boolean(taskLaunchMessage)}
              visibleModes={[
                ...visibleCapabilities.map(mode => mode.value),
                ...capabilities.filter(mode => mode.value === "course_study").map(mode => mode.value),
              ]}
              onScope={scope => void changeStudyScope(scope)}
              onNavigate={path => void navigateWithinStudio(path)}
              onClose={onClose}
              card={cardRef}
              returnTo={returnTo}
              autoOpenTools={searchParams.get("tools") === "1"}
              modelMissing={!llmOptionsLoading && !llmOptionsError && !activeLLMDefault && !state.llmSelection}
              onSearch={tool => {
                if (agendaChat) {
                  void (async () => {
                    try {
                      await flushConversationDraft();
                      const draft = composerRef.current?.querySelector("textarea")?.value;
                      const slot = studioDraftSlot(GENERAL_SCOPE);
                      if (draft) await saveWorkspaceDraft({ text: draft, attachments: [] },
                        scopedChatWorkspace, slot, { seed: true,
                          assertCurrent: () => {
                            if (activeWorkspaceId() !== scopedChatWorkspace || recoveryPrincipalEpoch() !== prefillAccountEpoch) {
                              throw new DOMException("The conversation scope changed", "AbortError");
                            }
                          },
                        });
                      const chat = studioConversationHref({ workspace: scopedChatWorkspace, scope: GENERAL_SCOPE, returnTo });
                      await navigateWithinStudio(`${chat}&tool=${tool}`);
                    } catch { notify(t("Try again"), { tone: "error" }); }
                  })();
                } else {
                  handleSelectCapability("chat");
                  setTools(Array.from(new Set([...state.enabledTools, tool])));
                  composerRef.current?.querySelector("textarea")?.focus();
                }
              }}
              onMode={(mode, targetScope) => {
                if (agendaChat || embedded && mode !== "chat" || targetScope && targetScope !== studyScope) {
                  const scope = targetScope ?? (agendaChat ? GENERAL_SCOPE : studyScope);
                  const href = studioConversationHref({
                    workspace: scopedChatWorkspace, scope, card: scope === studyScope ? cardRef : null, returnTo,
                  });
                  void (async () => {
                    try {
                      if (scope !== studyScope) {
                        const draft = composerRef.current?.querySelector("textarea")?.value.trim();
                        if (draft) await saveWorkspaceDraft({ text: draft, attachments: [] }, scopedChatWorkspace, studioDraftSlot(scope), {
                          seed: true,
                          assertCurrent: () => {
                            if (activeWorkspaceId() !== scopedChatWorkspace || recoveryPrincipalEpoch() !== prefillAccountEpoch) {
                              throw new DOMException("The conversation scope changed", "AbortError");
                            }
                          },
                        });
                      }
                      await navigateWithinStudio(`${href}&capability=${encodeURIComponent(mode)}`);
                    } catch { notify(t("Try again"), { tone: "error" }); }
                  })();
                } else {
                  handleSelectCapability(mode);
                }
              }}
            />
          ) : null}
          <div
            // When the preview drawer is open AND the viewport is wide enough,
            // push the chat content to the left by the drawer's width so the two
            // panels live side-by-side (matches Claude desktop). On smaller
            // screens the drawer overlays — squeezing a phone-width chat into
            // the remaining ~30 px would be useless. The actual padding +
            // transition lives in `chat-preview-shell` (globals.css) so we can
            // hand-tune it without fighting Tailwind's arbitrary-value parser.
            data-preview-open={previewSource ? "true" : "false"}
            data-viewer-open={viewerPanelOpen ? "true" : "false"}
            className={`chat-preview-shell flex min-h-0 flex-1 flex-col overflow-hidden ${embedded ? "bg-[var(--studio-surface)]" : "bg-[var(--background)]"}`}
          >
            {workbenchCourse && !bench && (
              <div role="group" aria-label={workbenchCopy.card} className="flex shrink-0 items-center gap-1 border-b border-[var(--border)] px-4 py-1">
                {(["dialog", "card"] as const).map((tab) => {
                  const active = (tab === "card") === showCardOnMobile;
                  return <button key={tab} type="button" aria-pressed={active} onClick={() => setWorkbenchTab({ courseId: workbenchCourse.id, tab })} className={`min-h-10 rounded-full px-4 text-sm font-medium xl:hidden focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] ${active ? "bg-[var(--foreground)] text-[var(--background)]" : "text-[var(--muted-foreground)] hover:bg-[var(--muted)]"}`}>{workbenchCopy[tab]}</button>;
                })}
                {!embedded && studioChat && !showCardOnMobile && chatSavePayload && (
                  <Tooltip label={t("Save to Notebook")}>
                    <button type="button" aria-label={t("Save to Notebook")} onClick={openChatNotebookSave}
                      className="motion-press ml-auto inline-flex size-11 shrink-0 items-center justify-center rounded-lg text-[var(--muted-foreground)] hover:bg-[var(--muted)]/55 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] sm:hidden">
                      <BookmarkPlus size={16} aria-hidden />
                    </button>
                  </Tooltip>
                )}
                <Link prefetch={false} href={courseWorkbenchHref(workbenchCourse.id, courseWorkspaceId,
                  state.courseId === workbenchCourse.id && workspaceMatchesRoute ? state.sessionId ?? undefined : undefined)}
                  onClick={event => {
                    if (event.button || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
                    event.preventDefault();
                    void navigateWithinStudio(event.currentTarget.getAttribute("href")!);
                  }} className="ml-auto inline-flex min-h-10 items-center rounded-lg px-3 text-sm font-medium hover:bg-[var(--muted)]">{studioLabel("学习工作台", "Study workbench")}</Link>
              </div>
            )}
            <div className={workbenchCourse && !bench ? "grid min-h-0 flex-1 grid-cols-1 grid-rows-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1.5fr)_minmax(280px,0.8fr)]" : "flex min-h-0 flex-1 flex-col"}>
            <div className={`min-h-0 min-w-0 flex-1 flex-col ${workbenchCourse && !bench && showCardOnMobile ? "hidden xl:flex" : "flex"}`}>
            {!embedded && !bench && <div className={`mx-auto w-full max-w-[960px] flex-wrap items-center justify-between gap-x-3 gap-y-1.5 px-6 pt-3 pb-0 ${studioChat ? "hidden sm:flex" : "flex"}`}>
              <div className="group/title min-w-0 flex flex-1 items-center gap-2">
                {/* Where this conversation lives, ahead of its title — the same
                    breadcrumb the composer pill writes, so an opened
                    conversation says which workspace's files it can see without
                    the learner opening a menu to find out. */}
                {activeWorkspace ? (
                  <Tooltip label={activeWorkspace.path} side="bottom">
                    <Link
                      href="/settings/workspace"
                      className="inline-flex shrink-0 items-center gap-1 rounded-lg px-1.5 py-1 text-[12.5px] text-[var(--muted-foreground)] transition hover:bg-[var(--muted)]/55 hover:text-[var(--foreground)]"
                    >
                      <FolderOpen size={13} strokeWidth={1.7} />
                      <span className="max-w-[140px] truncate">
                        {activeWorkspace.display_name}
                      </span>
                      <ChevronRight
                        size={12}
                        strokeWidth={2}
                        className="-mr-1 opacity-60"
                      />
                    </Link>
                  </Tooltip>
                ) : null}
                {sessionTitleEditing ? (
                  <input
                    ref={titleInputRef}
                    value={sessionTitleDraft}
                    onChange={(event) =>
                      setSessionTitleDraft(event.target.value)
                    }
                    onBlur={() => void commitSessionTitleEdit()}
                    onKeyDown={handleSessionTitleKeyDown}
                    disabled={sessionTitleSaving}
                    aria-label={t("Session title")}
                    className="min-w-0 flex-1 rounded-xl border border-[var(--border)] bg-[var(--background)] px-3 py-1.5 font-serif text-[17px] font-semibold tracking-[-0.01em] text-[var(--foreground)] shadow-sm outline-none transition focus:border-[var(--ring)] focus:ring-2 focus:ring-[var(--ring)]/20 disabled:opacity-60"
                    maxLength={100}
                  />
                ) : canRenameSession ? (
                  <Tooltip label={t("Click to rename session")} side="bottom">
                    <button
                      type="button"
                      onClick={startSessionTitleEdit}
                      className="inline-flex min-w-0 max-w-full items-center gap-2 rounded-xl px-2 py-1 text-left font-serif text-[17px] font-semibold tracking-[-0.01em] text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]/55"
                    >
                      <span className="truncate">{displaySessionTitle}</span>
                      <PenLine aria-hidden className="h-3.5 w-3.5 shrink-0 text-[var(--muted-foreground)]" />
                    </button>
                  </Tooltip>
                ) : (
                  <span className="truncate px-2 font-serif text-[17px] font-semibold">{displaySessionTitle}</span>
                )}
                {sessionTitleSaving ? (
                  <span className="shrink-0 text-xs text-[var(--muted-foreground)]">
                    {t("Saving...")}
                  </span>
                ) : null}
                {sessionTitleError ? (
                  <span className="shrink-0 text-xs text-[var(--destructive)]">
                    {sessionTitleError}
                  </span>
                ) : null}
              </div>
              <div className="flex shrink-0 items-center gap-0.5">
                {chatSavePayload && (
                  <HeaderActionButton
                    onClick={openChatNotebookSave}
                    icon={BookmarkPlus}
                    label={t("Save to Notebook")}
                  />
                )}
                {state.messages.length > 0 && (
                  <HeaderActionButton
                    onClick={handleDownloadMarkdown}
                    icon={Download}
                    label={t("Download Markdown")}
                    title={t("Download chat history as Markdown")}
                  />
                )}
                <HeaderActionButton
                  onClick={() => viewerPanelRef.current?.openMarkdownNoteTab()}
                  icon={NotebookPen}
                  label={t("Markdown note")}
                  title={t("Write Markdown in chat")}
                />
                <HeaderActionButton
                  onClick={toggleViewerPanel}
                  active={viewerPanelOpen}
                  icon={PanelRight}
                  label={t("Activity")}
                  title={t("Session activity, attachments & previews")}
                />
              </div>
            </div>}
            <div className={`flex w-full flex-1 min-h-0 flex-col ${bench ? "overflow-y-auto" : "[@media(max-height:34rem)]:overflow-y-auto"}`}>
              {(taskLaunchMessage || learnerTaskBoard) && <div className="mx-auto w-full max-w-[1008px] px-6">
                {taskLaunchMessage ? <p role="status" className="my-2 text-sm text-[var(--muted-foreground)]">{taskLaunchMessage} <Link href={scopedUrl("/tasks", state.workspaceId ?? "")} className="underline">{appLanguage.startsWith("zh") ? "我的任务" : "My tasks"}</Link></p> : null}
                {learnerTaskBoard?.cards.filter(task => (task.workspace_id ?? "") === (state.workspaceId ?? "") && (state.sessionId
                  ? learnerTaskBoard.session_links.some(link => link.session_id === state.sessionId && link.workspace_id === (state.workspaceId ?? "") && link.task_ids.includes(task.id))
                  : draftTaskIds.includes(task.id))).map(task => <Link key={task.id} href={scopedUrl(`/tasks/${encodeURIComponent(task.id)}`, task.workspace_id ?? "")} className="my-2 mr-2 inline-flex max-w-full items-center gap-2 rounded-lg border border-[var(--border)] px-3 py-2 text-xs text-[var(--muted-foreground)] hover:bg-[var(--muted)]">
                    <GraduationCap size={14} className="shrink-0" /><span className="truncate">{task.title}</span><ChevronRight size={12} className="shrink-0" />
                  </Link>)}
              </div>}
              {sessionLoading || sessionLoadFailed ? (
                <div className="flex w-full flex-1 min-h-0 justify-center px-6">
                  <div className="h-full w-full max-w-[960px]">
                    <SessionLoadingView
                      key={sessionIdParam}
                      onCancel={cancelSessionLoad}
                      failed={sessionLoadFailed}
                      onRetry={retrySessionLoad}
                    />
                  </div>
                </div>
              ) : !hasMessages && studioChat ? (
                <div className="flex min-h-0 flex-1 flex-col justify-center overflow-y-auto px-4 py-4 sm:px-5">
                  <div className="mx-auto w-full max-w-[640px]">
                    <p className="font-serif text-[25px] font-medium leading-tight text-[var(--studio-ink)]">
                      {agendaChat ? studioLabel("今天先学什么？", "What should you study first?") :
                        courses.find(course => course.id === courseId)?.name ?? studioLabel("你想学什么？", "What would you like to learn?")}
                    </p>
                    <p className="mt-2 max-w-[33ch] text-sm leading-relaxed text-[var(--studio-muted)]">
                      {agendaChat
                        ? studioLabel("查看这周的截止时间、复习和知识点进度。讲解知识点时，先选一门课。", "Check deadlines, reviews, and topic progress this week. Choose a course to ask about its material.")
                        : courseId ? studioLabel("从当前课程的资料继续。", "Continue with this course’s material.")
                          : studioLabel("使用通用来源提问。", "Ask using general sources.")}
                    </p>
                  </div>
                </div>
              ) : !hasMessages ? (
                <div className="flex min-h-0 w-full flex-1 flex-col overflow-y-auto">
                  <div className="my-auto shrink-0">
                    <div className="mx-auto flex w-full max-w-[960px] items-center justify-center gap-4 px-4 py-2 sm:px-6">
                      <BrandMark className="h-10 w-10 shrink-0 text-[var(--foreground)]" />
                      <h1 className="font-serif text-[clamp(1.4rem,4vw,2.5rem)] font-medium leading-[1.1] tracking-[-0.015em] text-[var(--foreground)]">
                        {t(welcomeGreeting)}
                      </h1>
                    </div>
                    <StarterSuggestions
                      workspaceId={courseWorkspaceId}
                      onPick={(prompt) => void handleSend(prompt)}
                      disabled={state.isStreaming || Boolean(courseLaunchMessage || taskLaunchMessage)}
                    />
                  </div>
                </div>
              ) : (
                // Positioned wrapper spanning exactly the scrollport, so the
                // turn navigator can overlay the left gutter without living
                // inside the masked scroll container (its top/bottom fade
                // would clip the rail's ends).
                <div className={`relative flex w-full flex-1 flex-col ${bench ? "min-h-24 overflow-hidden" : "min-h-0"}`}>
                  <div
                    ref={messagesContainerRef}
                    data-chat-scroll-root="true"
                    onScroll={() => {
                      setSelectionTutorPrompt(null);
                      handleMessagesScroll();
                    }}
                    onClick={handleMessagesClick}
                    onCopy={handleMessagesCopy}
                    onMouseUp={handleMessagesSelection}
                    onKeyUp={handleMessagesSelection}
                    // `both-edges` reserves the scrollbar gutter on both sides so
                    // the inner mx-auto column centers on the same axis as the
                    // header and composer (siblings outside this scrollport) on
                    // classic-scrollbar platforms; plain `stable` would shift it
                    // ~half a scrollbar-width left of them.
                    className={`w-full flex-1 min-h-0 overflow-y-auto [scrollbar-gutter:stable_both-edges] ${bench ? "py-2" : hasMessages ? "pt-6" : "pt-2 pb-6"}`}
                    style={
                      hasMessages && !bench
                        ? (() => {
                            // The bottom 40 px of the messages area fades to
                            // transparent so content "dissolves" into the composer
                            // gutter. Without enough bottom padding, the fade
                            // overlaps the last assistant paragraph and looks like
                            // a stuck scroll — the user reaches scrollHeight but
                            // can still see only a faded sliver of text. paddingBottom
                            // is sized so the fade falls over empty space.
                            const maskImage =
                              `linear-gradient(to bottom, transparent 0px, #000 ${CHAT_SCROLL_FADE.top}px, #000 calc(100% - ${CHAT_SCROLL_FADE.bottom}px), transparent 100%)`;
                            return {
                              paddingBottom: "48px",
                              WebkitMaskImage: maskImage,
                              maskImage,
                            };
                          })()
                        : undefined
                    }
                  >
                    <div
                      data-chat-column="true"
                      className={`mx-auto w-full max-w-[960px] ${embedded ? "space-y-5 px-3" : "space-y-9 px-6"}`}
                    >
                      <ChatMessageList
                        messages={state.messages}
                        isStreaming={state.isStreaming}
                        sessionId={state.sessionId}
                        courseId={state.courseId}
                        studyNavigation={studyNavigation}
                        language={state.language}
                        onCopyAssistantMessage={copyAssistantMessage}
                        onRegenerateMessage={handleRegenerateMessage}
                        onConnectModel={modelSetupV1
                          ? recoverModel && !offline ? nudgeModelNotice : null
                          : undefined}
                        canResendLastTurn={state.lastTurnFailed}
                        onResendLastTurn={handleResendMessage}
                        onPreviewAttachment={handlePreviewMessageAttachment}
                        onOpenConsultation={(events) => {
                          const meta = events[0]?.metadata ?? {};
                          const key = String(meta.turn_id || meta.call_id || meta.trace_id || "");
                          if (key) viewerPanelRef.current?.openSubagentTab(
                            key, String(meta.subagent_name || t("Subagent")), events, true,
                          );
                        }}
                        onDeleteTurn={deleteTurn}
                        onDiscardFailedSubmission={discardFailedSubmission}
                        onRetryFailedSubmission={retryFailedSubmission}
                        selectedBranches={state.selectedBranches}
                        onEditMessage={editMessage}
                        onSwitchBranch={switchBranch}
                        onSubmitUserReply={submitUserReply}
                        onAnswerMasteryQuestion={answerMasteryQuestion}
                        onSkipMasteryQuestion={skipMasteryQuestion}
                        onChallengeMasteryQuestion={async (questionId) => {
                          await handleSend(t('Please review assessment {{questionId}} against its original source evidence. If it is unsupported, invalidate it and recompute learning state. Do not grant mastery merely because I challenged it.', { questionId }));
                        }}
                        onLoadMessageTrace={(messageId) =>
                          state.sessionId
                            ? loadMessageTrace(state.sessionId, messageId)
                            : Promise.resolve()
                        }
                        onReleaseMessageTrace={(messageId) => {
                          if (state.sessionId) {
                            releaseMessageTrace(state.sessionId, messageId);
                          }
                        }}
                        availableKbNames={
                          knowledgeBasesLoaded ? availableKbNames : undefined
                        }
                        agentKinds={agentKinds}
                        kbDisplayNames={
                          knowledgeBasesLoaded ? kbDisplayNames : undefined
                        }
                      />
                      <div
                        ref={messagesEndRef}
                        className="h-px w-full shrink-0"
                      />
                    </div>
                  </div>
                  {selectionTutorPrompt ? (
                    <button
                      type="button"
                      onPointerDown={(event) => event.preventDefault()}
                      onClick={openSelectionTutor}
                      aria-label={t("Ask Little Tutor")}
                      className="fixed z-[45] inline-flex h-[38px] items-center gap-1.5 rounded-xl border border-[var(--border)] bg-[var(--foreground)] px-3 text-[12px] font-medium text-[var(--background)] shadow-lg transition-transform hover:-translate-y-0.5"
                      style={{
                        left: selectionTutorPrompt.left,
                        top: selectionTutorPrompt.top,
                      }}
                    >
                      <GraduationCap size={15} strokeWidth={1.8} />
                      {t("Ask Little Tutor")}
                    </button>
                  ) : null}
                  {!embedded && !bench && <TurnNavigator
                    entries={chatOutline}
                    scrollRootRef={messagesContainerRef}
                    onJump={jumpToTurn}
                    onJumpToBottom={resumeFollowingLatest}
                  />}
                </div>
              )}

              {/* Submission failure banner (#1594): the server never received
                 the message, so the error belongs next to the composer — not
                 rendered as an assistant reply — with the message's text kept
                 above, marked unsent, and retryable. */}
              {state.submissionFailed ? (
                <div
                  role="alert"
                  data-submission-error="true"
                  className="mx-auto w-full max-w-[960px] px-6 pb-1"
                >
                  <div className="flex w-full items-center gap-2 rounded-xl border border-[var(--destructive)]/30 bg-[var(--destructive)]/5 px-3 py-2">
                    <AlertCircle
                      className="h-4 w-4 shrink-0 text-[var(--destructive)]"
                      aria-hidden="true"
                    />
                    <span className="min-w-0 flex-1 text-[12px] leading-[1.5] text-[var(--foreground)]">
                      {state.submissionNotSaved
                        ? t("This message could not be saved in your browser. Copy it before leaving this page.")
                        : state.submissionNeedsReview
                        ? t("Message text was saved, but its attachments or settings could not be restored. Copy it and send again.")
                        : state.messages.at(-1)?.submissionUnconfirmed
                        ? t("Submission not confirmed. Reconnect and retry with the same message ID.")
                        : t("Couldn't reach the server. Please check your connection and retry.")}
                    </span>
                    {!state.submissionNeedsReview ? (
                      <button
                        type="button"
                        onClick={handleResendMessage}
                        className="shrink-0 rounded-md px-2 py-1 text-[11.5px] font-medium text-[var(--foreground)] hover:bg-[var(--muted)]"
                      >
                        {state.messages.at(-1)?.submissionUnconfirmed ? t("Retry") : t("Resend")}
                      </button>
                    ) : null}
                  </div>
                </div>
              ) : null}
              {cardRef && <div className="mx-auto mb-1 flex w-full max-w-[960px] items-start justify-between gap-2 px-3 py-1.5 text-sm">
                <div role="status" className="min-w-0">
                  <p className="truncate font-medium" title={cardContext.title}>
                    {cardContext.title ? studioLabel("提问对象 · ", "Asking about · ") + cardContext.title
                      : cardContext.loading ? studioLabel("正在读取卡片…", "Loading card…") : studioLabel("这张卡暂时不可用", "This card is unavailable")}
                  </p>
                  {cardContext.detail && <p className="truncate text-xs text-[var(--studio-muted)]" title={cardContext.detail}>{cardContext.detail}</p>}
                  {cardContext.source && <p className="truncate text-xs text-[var(--studio-muted)]">{cardContext.source.filename} · {cardContext.source.page}</p>}
                </div>
                <button type="button" className="shrink-0 underline underline-offset-2" onClick={() => void navigateWithinStudio(
                  studioConversationHref({ workspace: scopedChatWorkspace, scope: studyScope, sessionId: state.sessionId || sessionIdParam, embedded, returnTo }),
                )}>{studioLabel("取消带入", "Remove card context")}</button>
              </div>}
              {agendaChat && !sessionLoading && !studioOpening && agendaQuestions.length > 0 && (
                <div aria-label={studioLabel("快捷问题", "Quick questions")} className="mx-auto flex w-full max-w-[960px] shrink-0 flex-wrap gap-1.5 px-3 pb-2">
                  {agendaQuestions.map(([view, question]) => (
                    <button key={view} type="button" disabled={state.isStreaming}
                      className="min-h-8 rounded-full border border-[var(--studio-border)] px-2.5 py-1 text-xs text-[var(--studio-ink)] hover:bg-[var(--muted)] disabled:opacity-50"
                      onClick={() => void handleSend(question, view)}>{question}</button>
                  ))}
                </div>
              )}
              {awaitingUserCard && !sessionLoading && (
                <div role="status" className="mx-auto flex w-full max-w-[960px] shrink-0 justify-end px-4 sm:px-6">
                  <button
                    type="button"
                    onClick={resumeFollowingLatest}
                    className="min-h-9 rounded-lg px-2 text-xs font-medium text-[var(--primary)] hover:bg-[var(--muted)]"
                  >
                    {t("Please answer to continue.")}
                  </button>
                </div>
              )}
              {!waitingForSessionBinding && !sessionLoading && !sessionLoadFailed && (workbenchCourse || turnId || state.isStreaming || state.stopState) && (
                <ChatActivity key={benchScope} events={frames} turnId={turnId}
                  scope={{ principalEpoch: prefillAccountEpoch, workspaceId: scopedChatWorkspace, sessionId: state.sessionId, branchKey: String(tail?.id ?? "") }}
                  runtime={state.stopState ?? (state.isStreaming ? (turnId ? "running" : "submitting") : state.lastTurnFailed ? "failed" : "idle")}
                  onStop={cancelStreamingTurn} onExpand={ensureActivityPanelOpen}
                  onSource={source => {
                    if (workbenchCourse) openSource(source);
                    else if (courseId) void navigateWithinStudio(scopedUrl(`/courses/${encodeURIComponent(courseId)}?` +
                      new URLSearchParams({ material: source.materialId, version: source.version, page: String(source.page) }) + "#materials", scopedChatWorkspace));
                  }}
                  course={(labAvailable || labInput) && !state.isStreaming ? workbenchCourse?.name : undefined}
                  unavailable={!labAvailable}
                  compact={Boolean(bench)} selection={labInput} select={input => setChoice(input && { scope: benchScope, input })}
                  onLab={workbenchCourse && turnId && turnId !== dismissed && turnId !== bench?.lab?.turnId ? showLab : undefined} />
              )}
              {!scopeUnknown && <ChatComposer
                key={draftSlot}
                draftSlot={draftSlot}
                compact={embedded || Boolean(bench)}
                agendaOnly={agendaChat}
                composerRef={composerRef}
                capMenuRef={capMenuRef}
                capBtnRef={capBtnRef}
                spaceMenuRef={spaceMenuRef}
                spaceBtnRef={spaceBtnRef}
                dragCounter={dragCounter}
                dragging={dragging}
                capMenuOpen={capMenuOpen}
                courses={courses}
                courseId={waitingForSessionBinding ? requestedCourseId ?? "" : courseId}
                sendDisabled={!canSend}
                onSendBlocked={offline ? handleOfflineSendBlocked : studioModelMissing ? nudgeModelNotice : undefined}
                sendBlockedHint={offline && (modelSetupV1 || !studioModelMissing) ? studioLabel("当前离线，联网后即可发送。", "You are offline. You can send once reconnected.") : studioModelMissing ? studioLabel("先配置模型才能发送。", "Set up a model before sending.") : undefined}
                // Immersive modes own their own material; a course binding
                // there would compete with it, so they get no pill — same
                // rule as the workspace pill below.
                onSelectCourse={
                  !waitingForSessionBinding && !studioChat && !state.workspaceMode && !waitingForCourseDraft && courseId && !courseUnavailable ? handleSelectCourse : undefined
                }
                workspaces={workspaces}
                workspaceId={studioChat ? scopedChatWorkspace : state.workspaceId || ""}
                workspaceError={workspaceError || workspaceListError}
                workspacePending={workspacePending}
                // Immersive modes own their own material; a workspace binding
                // there would compete with it, so they get no pill.
                onSelectWorkspace={
                  !studioChat && !state.workspaceMode && !hasMessages
                    ? handleSelectWorkspace
                    : undefined
                }
                spaceMenuOpen={spaceMenuOpen}
                hasMessages={hasMessages}
                // The composer's own header slot carries the course context:
                // unbound chats state that answers are general (with the
                // picker that fixes it in place); bound ones get follow-up
                // chips that prefill and never send.
                inputHeader={
                  waitingForSessionBinding || bench ? null : !agendaChat && modelSetupV1 && modelConnectedNotice ? (
                    <div
                      role="status"
                      data-model-connected-notice=""
                      className="mx-3 mt-2 rounded-xl border border-[var(--studio-border)] bg-[var(--studio-canvas)] px-3 py-2.5 text-xs leading-5 text-[var(--studio-ink)]"
                    >
                      {studioLabel("已连接，可以发送", "Connected — ready to send")}
                    </div>
                  ) : studioModelMissing && !recoverModel && !(modelSetupV1 && offline) ? (
                    <div
                      key={modelNoticeNudge}
                      role="status"
                      data-model-setup-notice=""
                      data-attention={modelNoticeNudge ? "true" : undefined}
                      className={`mx-3 mt-2 rounded-xl border border-[var(--studio-border)] bg-[var(--studio-canvas)] px-3 py-2.5 text-xs leading-5 text-[var(--studio-muted)]${modelNoticeNudge ? " turn-flash" : ""}`}
                    >
                      <p>{studioLabel("还没有可用模型。可以先看引文如何落到原页；输入会保存在本机。", "No model is set up yet. You can see how a citation opens its original page first; your draft stays on this device.")}</p>
                      {modelNoticeNudge ? (
                        <p className="mt-1 font-medium text-[var(--studio-ink)]">
                          {studioLabel("先配置模型才能发送，草稿已保留。", "Set up a model before sending. Your draft is kept.")}
                        </p>
                      ) : null}
                      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1.5">
                        <button
                          type="button"
                          disabled={sampleCitationOpening}
                          aria-busy={sampleCitationOpening}
                          onClick={() => void openSampleCitation()}
                          className="min-h-8 font-medium text-[var(--studio-ink)] underline underline-offset-4 disabled:opacity-60"
                        >
                          {sampleCitationOpening
                            ? studioLabel("正在打开示例…", "Opening the example…")
                            : studioLabel("先看一条示例引文 →", "See one sample citation →")}
                        </button>
                        <span className="inline-flex min-h-8 flex-wrap items-center gap-x-1 font-medium text-[var(--studio-ink)]">
                          <Link
                            className="underline underline-offset-4"
                            href={scopedUrl("/settings/llm", scopedChatWorkspace)}
                            prefetch={modelSetupV1 ? false : undefined}
                            onClick={event => {
                              if (!modelSetupV1) return;
                              event.preventDefault();
                              setModelConnectOpen(true);
                            }}
                          >
                            {studioLabel("去配置模型", "Set up a model")}
                          </Link>
                          <span>{studioLabel("（约 2 分钟）", "(about 2 minutes)")}</span>
                        </span>
                      </div>
                    </div>
                  ) : agendaChat ? null : courseLaunchMessage ? (
                    <div role="status" className="flex flex-wrap items-center justify-between gap-2 px-4 pt-2.5 text-xs leading-6 text-[var(--muted-foreground)]">
                      {courseLaunchMessage}
                      {coursesError && !waitingForCourseDraft ? (
                        <button type="button" className="min-h-8 underline underline-offset-4" onClick={retryCourses}>{t("Try again")}</button>
                      ) : null}
                    </div>
                  ) : !state.workspaceMode ? (
                    courseId && courseUnavailable ? (
                      <CourseScopeNotice
                        courses={courses}
                        courseId={courseId}
                        onSelect={studioChat ? undefined : handleSelectCourse}
                        unavailable
                      />
                    ) : courseId ? (
                      <>
                        {workbenchTeaching && <div className="px-4 pt-2.5"><TeachingModeControl value={teachingMode} onChange={mode => setTeachingChoice({ courseId, mode })} disabled={state.isStreaming || awaitingUserReply} /></div>}
                        <CourseFollowUpChips
                          courseId={courseId}
                          isStreaming={state.isStreaming}
                          onPrefill={handlePrefillComposer}
                          generalKnowledge={learningCard?.evidence.basis === "general"}
                          onDiagram={workbenchCourse?.subject_family === "stem" &&
                            Boolean(learningCard) && !awaitingUserReply &&
                            visibleCapabilities.some(capability => capability.value === "visualize") ? () => {
                              handleSelectCapability("visualize");
                              ensureActivityPanelOpen();
                              handlePrefillComposer(workbenchCopy.diagramPrompt, true);
                            } : undefined}
                        />
                      </>
                    ) : (
                      <CourseScopeNotice
                        courses={courses}
                        courseId={courseId}
                        onSelect={studioChat ? undefined : handleSelectCourse}
                      />
                    )
                  ) : null
                }
                attachments={attachments}
                attachmentError={attachmentError}
                attachmentProcessing={attachmentProcessing}
                activeCap={activeCap}
                knowledgeBases={kbOptions}
                connectedAgents={agentOptions}
                selectedAgent={selectedPartnerGroup || selectedPartner ? null : selectedAgent}
                onSelectAgent={(name) => { if (name) { setSelectedPartnerGroup(null); setSelectedPartner(null); } handleSelectAgent(name); }}
        selectedPartnerGroup={selectedPartnerGroup}
        onSelectPartnerGroup={handleSelectPartnerGroup}
        selectedPartner={selectedPartner}
        onSelectPartner={handleSelectPartner}
                subagentBudget={subagentBudget}
                onSubagentBudgetChange={setSubagentBudget}
                llmOptions={llmOptions}
                activeLLMDefault={activeLLMDefault}
                llmSelection={state.llmSelection}
                llmOptionsLoading={llmOptionsLoading}
                llmOptionsError={llmOptionsError}
                onRefreshLLMOptions={() =>
                  void refreshLLMOptions({ force: true })
                }
                contextBudget={contextBudget}
                selectedBookReferences={selectedBookReferences}
                selectedReadingReferences={selectedReadingReferences}
                selectedNotebookRecords={selectedNotebookRecords}
                selectedHistorySessions={selectedHistorySessions}
                selectedAgentSessions={selectedAgentSessions}
                selectedQuestionEntries={selectedQuestionEntries}
                notebookReferenceGroups={notebookReferenceGroups}
                selectedPersona={null}
                selectedMemoryFiles={selectedMemoryFiles}
                selectedKnowledgeBases={selectedKbOnly}
                isStreaming={state.isStreaming}
                isVisualizeMode={isVisualizeMode}
                capabilityNeedsConfig={capabilityNeedsConfig}
                capabilityConfigConfirmed={capabilityConfigConfirmed}
                onRequestConfigConfirm={ensureActivityPanelOpen}
                capabilities={visibleCapabilities}
                onSetCapMenuOpen={setCapMenuOpen}
                onSetSpaceMenuOpen={setSpaceMenuOpen}
                onToggleKB={handleToggleKB}
                onSelectLLM={setLLMSelection}
                taskSessionId={state.sessionId}
                draftTaskIds={draftTaskIds}
                onDraftTaskIdsChange={ids => setDraftTaskSelections(value => ({ ...value, [state.sessionKey]: ids }))}
                onTasksLinked={ensureActivityPanelOpen}
                onSelectNotebookPicker={handleSelectNotebookPicker}
                onSelectBookPicker={handleSelectBookPicker}
                onSelectReadingPicker={handleSelectReadingPicker}
                onSelectHistoryPicker={handleSelectHistoryPicker}
                onSelectAgentsPicker={handleSelectAgentsPicker}
                onSelectQuestionBankPicker={handleSelectQuestionBankPicker}
                onSelectPersonaPicker={handleSelectPersonaPicker}
                onSelectMemoryPicker={handleSelectMemoryPicker}
                onClearPersona={handleClearPersona}
                personaSelection={state.personaSelection}
                onPersonaSelectionChange={setPersonaSelection}
                personaSelectorOpen={personaSelectorOpen}
                onPersonaSelectorOpenChange={setPersonaSelectorOpen}
                replyLanguageOverride={state.replyLanguageOverride}
                replyLanguageOptions={RESPONSE_LANGUAGE_OPTIONS}
                replyLanguageDefaultLabel={RESPONSE_LANGUAGE_OPTIONS.find(
                  (option) => option.value === readStoredResponseLanguage(),
                )?.label ?? "English"}
                replyLanguageDisabled={replyLanguageSavingKey === state.sessionKey || state.isStreaming}
                onReplyLanguageChange={handleReplyLanguageChange}
                resourceCatalog={resourceCatalog}
                resourceSelection={state.resourceSelection}
                onResourceSelectionChange={setResourceSelection}
                onToggleMemoryFile={handleToggleMemoryFile}
                onSend={labInput ? async content => {
                  const available = labEnabled && await refreshUserEnabledTools({ force: true });
                  if (liveSendState.current?.target !== sendTarget || liveSendState.current.lab !== labInput ||
                      recoveryPrincipalEpoch() !== prefillAccountEpoch) return false;
                  if (!available) {
                    notify(studioLabel("课内实验暂不可用，草稿已保留。请重试或移除实验。", "Course experiments are unavailable. Your draft is kept. Retry or remove the selection."), { tone: "error" });
                    return false;
                  }
                  const admitted = await handleSend(content, undefined, labInput);
                  if (admitted) setChoice(current => current === choice ? undefined : current);
                  return admitted;
                } : handleSend}
                awaitingUserReply={awaitingUserReply}
                onRemoveAttachment={removeAttachment}
                onPreviewAttachment={handlePreviewPendingAttachment}
                onRemoveHistory={handleRemoveHistory}
                onRemoveAgent={handleRemoveAgent}
                onRemoveBookReference={handleRemoveBookReference}
                onRemoveReadingReference={handleRemoveReadingReference}
                onRemoveNotebook={handleRemoveNotebook}
                onRemoveQuestion={handleRemoveQuestion}
                onDragEnter={handleDragEnter}
                onDragLeave={handleDragLeave}
                onDragOver={handleDragOver}
                onDrop={handleDrop}
                onPaste={handlePaste}
                onAddFiles={handleAddFiles}
                onSelectCapability={handleSelectCapability}
                onCancelStreaming={cancelStreamingTurn}
                prefillInputRef={prefillInputRef}
                inputPlaceholder={awaitingUserReply ? t("Write your answer…") : studioChat ? studioLabel("问学习助手…", "Ask your study assistant…") : undefined}
              />}
            </div>
            </div>
            {workbenchCourse && !bench && (
              <div className={`min-h-0 min-w-0 border-[var(--border)] xl:block xl:border-l ${showCardOnMobile ? "block" : "hidden"}`}>
                <CourseLearningPanel
                  course={workbenchCourse}
                  card={learningCard}
                  workspaceId={state.workspaceId || ""}
                  streaming={state.isStreaming}
                  hasMessages={hasMessages}
                  onAskAboutStep={!state.isStreaming && !awaitingUserReply ? prompt => {
                    if (activeCap.value && !["chat", "course_study"].includes(activeCap.value)) {
                      handleSelectCapability("");
                    }
                    setWorkbenchTab({ courseId, tab: "dialog" });
                    handlePrefillComposer(prompt, true);
                  } : undefined}
                  onSaveNote={(card, text) => {
                    setLearningNoteSelection({ sessionKey: state.sessionKey, card, text });
                    setShowSaveModal(true);
                  }}
                />
              </div>
            )}
            </div>
            <NotebookRecordPicker
              open={showNotebookPicker}
              onClose={handleCloseNotebookPicker}
              onApply={handleApplyNotebookRecords}
            />
            <BookReferencePicker
              open={showBookPicker}
              initialReferences={selectedBookReferences}
              onClose={handleCloseBookPicker}
              onApply={handleApplyBookReferences}
            />
            <ReadingReferencePicker
              open={showReadingPicker}
              initialReferences={selectedReadingReferences}
              onClose={handleCloseReadingPicker}
              onApply={handleApplyReadingReferences}
            />
            <HistorySessionPicker
              open={showHistoryPicker}
              onClose={handleCloseHistoryPicker}
              onApply={handleApplyHistorySessions}
            />
            <MyAgentsPicker
              open={showAgentsPicker}
              onClose={handleCloseAgentsPicker}
              onApply={handleApplyAgentSessions}
            />
            <QuestionBankPicker
              open={showQuestionBankPicker}
              initialSelected={selectedQuestionEntries}
              onClose={handleCloseQuestionBankPicker}
              onApply={handleApplyQuestionEntries}
            />
            <MemoryPicker
              open={showMemoryPicker}
              initialFiles={selectedMemoryFiles}
              onClose={handleCloseMemoryPicker}
              onApply={handleApplyMemoryFiles}
            />
            <SaveToNotebookModal
              open={showSaveModal && (!learningNoteSelection || Boolean(learningNote))}
              payload={learningNote?.payload ?? chatSavePayload}
              messages={learningNote?.modalMessages ?? chatSaveMessages}
              onClose={handleCloseSaveModal}
            />
            {(attachments.length > 0 || previewSource) && (
              <FilePreviewDrawer
                open={previewSource !== null}
                source={previewSource}
                onClose={handleClosePreview}
              />
            )}
            {/* A blank embedded sidebar has no trace to warm. This also keeps the
                idle import out of the canvas's offline note-taking path. */}
            {(!embedded || viewerPanelOpen || capabilityNeedsConfig || state.sessionId ||
              state.messages.length > 0 || attachments.length > 0) && <SessionViewerPanel
              taskDraftIds={draftTaskIds}
              onTaskDraftChange={ids => setDraftTaskSelections(value => ({ ...value, [state.sessionKey]: ids }))}
              ref={viewerPanelRef}
              open={viewerPanelOpen && previewSource === null}
              sessionId={state.sessionId}
              activity={sessionActivity}
              configSection={capabilityConfigSection}
              onClose={() => setViewerOpen(false)}
              onAutoOpen={() => setViewerOpen(true)}
            />}
            {modelConnectOpen && <OnDemandModelConnection
              onClose={() => setModelConnectOpen(false)}
              onConnected={(result) => {
                setLLMSelection({ profile_id: result.profile_id, model_id: result.model_id });
                setModelConnectOpen(false);
                setModelConnectedNotice(true);
                composerRef.current?.querySelector("textarea")?.focus({ preventScroll: true });
                void refreshLLMOptions({ force: true });
              }}
            />}
          </div>
        </ChatSurface>
  );

  return <ResourceReuseContext.Provider value={resourceReuse}>
    <QuizFollowupProvider>
      <GeogebraTabProvider>
        <QuizFollowupBridge viewerPanelRef={viewerPanelRef} />
        <GeogebraTabBridge viewerPanelRef={viewerPanelRef} />
        <SubagentTabWatcher messages={state.messages} viewerPanelRef={viewerPanelRef} />
        {bench ? <ChatWorkbench bench={bench} course={courseId} workspace={scopedChatWorkspace}
          right={conversation} restore={() => setPinned({ ...bench, source: undefined })}
          close={() => {
            void flushConversationDraft().then(() => {
              if (bench.lab) setDismissed(bench.lab.turnId);
              setPinned(null);
            }).catch(() => notify(t("Could not save the draft. Free browser storage before switching workspaces."), { tone: "error" }));
          }}
          ask={text => {
            const editor = composerRef.current?.querySelector("textarea");
            if (!editor || editor.value.trim() || attachments.length || awaitingUserReply) {
              notify(studioLabel("请先处理当前草稿。", "Finish your draft first."));
              return;
            }
            handlePrefillComposer(text);
            askPort.focus();
          }} /> : conversation}
      </GeogebraTabProvider>
    </QuizFollowupProvider>
    </ResourceReuseContext.Provider>;
}

/**
 * Bridges the SessionViewerPanel's imperative ``openQuizFollowupTab`` into
 * the QuizFollowupController so descendants (QuizViewer) can call
 * ``controller.openFollowupTab(...)`` without prop-drilling the panel ref
 * through several layers of components.
 */
function QuizFollowupBridge({
  viewerPanelRef,
}: {
  viewerPanelRef: React.MutableRefObject<SessionViewerPanelHandle | null>;
}) {
  const controller = useQuizFollowupController();
  useEffect(() => {
    controller.setOpenTabHandler((ctx) => {
      viewerPanelRef.current?.openQuizFollowupTab(ctx);
    });
    return () => controller.setOpenTabHandler(null);
  }, [controller, viewerPanelRef]);
  return null;
}

/**
 * Same shape as QuizFollowupBridge, for the GeoGebra-tab opener exposed
 * to in-message CTAs (the ``ggbscript`` markdown fence becomes a card
 * that calls ``controller.openTab(...)`` here).
 */
function GeogebraTabBridge({
  viewerPanelRef,
}: {
  viewerPanelRef: React.MutableRefObject<SessionViewerPanelHandle | null>;
}) {
  const controller = useGeogebraTabOpener();
  useEffect(() => {
    if (!controller) return;
    controller.setOpenHandler((payload) => {
      viewerPanelRef.current?.openGeogebraTab(payload);
    });
    return () => controller.setOpenHandler(null);
  }, [controller, viewerPanelRef]);
  return null;
}

/**
 * Watches the turn's messages for connected-subagent runs and mirrors each
 * (grouped by the consult's call id) into its own side-viewer tab — opening +
 * focusing the panel when a consult starts, then live-refreshing as the
 * agent's native events stream in. Keeps the chat trace compact while the full
 * run shows in the sidebar.
 */
function SubagentTabWatcher({
  messages,
  viewerPanelRef,
}: {
  messages: { events?: StreamEvent[] }[];
  viewerPanelRef: React.MutableRefObject<SessionViewerPanelHandle | null>;
}) {
  useEffect(() => {
    // Group by turn so all of one turn's consults (DeepTutor may ask the agent
    // several questions in a row, each its own tool call) land in one tab as a
    // single running dialogue; fall back to the call id when no turn is set.
    const groups = new Map<string, { label: string; events: StreamEvent[] }>();
    for (const msg of messages) {
      for (const ev of msg.events ?? []) {
        const meta = (ev.metadata ?? {}) as Record<string, unknown>;
        if (meta.trace_kind !== "subagent_event") continue;
        const key = String(meta.turn_id || meta.call_id || meta.trace_id || "");
        if (!key) continue;
        const existing = groups.get(key);
        const label = String(
          meta.subagent_name || existing?.label || "Subagent",
        );
        if (existing) {
          existing.label = label;
          existing.events.push(ev);
        } else {
          groups.set(key, { label, events: [ev] });
        }
      }
    }
    for (const [key, group] of groups) {
      viewerPanelRef.current?.openSubagentTab(key, group.label, group.events);
    }
  }, [messages, viewerPanelRef]);
  return null;
}

/**
 * Header action button that auto-collapses to icon-only when the chat
 * column gets squeezed (Viewer panel open, narrow viewport, etc.). The
 * The shared tooltip keeps the full hint available on pointer, keyboard and
 * touch. Optional `active` paints the button with a primary tint, used by the
 * panel-toggle buttons to surface their on/off state.
 */
// Claude-style icon-only header action: bare 16px glyph, function revealed
// by an instant tooltip; active state gets a primary tint.
function HeaderActionButton({
  onClick,
  disabled,
  active,
  icon: Icon,
  label,
  title,
}: {
  onClick: () => void;
  disabled?: boolean;
  active?: boolean;
  icon: LucideIcon;
  label: string;
  title?: string;
}) {
  return (
    <Tooltip label={title ?? label} side="bottom">
      <button
        onClick={onClick}
        disabled={disabled}
        aria-label={label}
        aria-pressed={active}
        className={`inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg transition-[background-color,color,transform] duration-150 active:scale-90 disabled:cursor-not-allowed disabled:opacity-40 ${
          active
            ? "bg-[var(--primary)]/10 text-[var(--primary)]"
            : "text-[var(--muted-foreground)] hover:bg-[var(--muted)]/55 hover:text-[var(--foreground)] disabled:hover:bg-transparent disabled:hover:text-[var(--muted-foreground)]"
        }`}
      >
        <Icon size={16} strokeWidth={1.7} className="shrink-0" />
      </button>
    </Tooltip>
  );
}
