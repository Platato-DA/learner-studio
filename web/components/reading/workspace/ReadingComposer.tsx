// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

/**
 * The reading companion's composer — the same one the main chat page and
 * mastery study use, wired through the unified chat context.
 *
 * A reading conversation is a chat session like any other, so it gets the
 * whole composer: attachments, the knowledge-base picker (with real scope
 * activation, not a reading-local facsimile), the model selector, dictation.
 * The one thing specific to this surface is grounding: when the learner has
 * a passage selected, the pending viewport/quote has to reach the backend
 * before the message does, exactly like the retired bespoke textarea did.
 */

import { useCallback, useLayoutEffect, useRef } from "react";
import { COMMAND_CONFIRMATION_FAILED } from "@/features/chat/transport/command-delivery";
import { X } from "lucide-react";
import { useTranslation } from "react-i18next";

import StandaloneComposer, {
  type StandaloneComposerAdmission,
  type StandaloneComposerSubmission,
} from "@/components/chat/home/StandaloneComposer";
import { useChatStateAdapter } from "@/features/chat/ChatStateAdapter";
import { useChatWorkspaces } from "@/hooks/useChatWorkspaces";
import { useComposerResources } from "@/hooks/useComposerResources";
import { useWorkspaceChatActions } from "@/hooks/useWorkspaceChatActions";
import {
  hasPendingAskUser,
  REPLY_SENT_AS_NEW_MESSAGE,
} from "@/lib/ask-user-state";
import { notify } from "@/lib/notifications";
import { getReadingTurnState, setReadingViewport } from "@/lib/reading-turn-state";
import Tooltip from "@/shared/ui/Tooltip";

export function ReadingComposer({
  active = true,
  placeholder,
  placeholderCompletion,
  selection,
  onSent,
  onRemoveSelection,
  linkedSessionIds,
  prefillInputRef,
}: {
  active?: boolean;
  placeholder: string;
  /** Offered question the composer lets the learner take with Tab. */
  placeholderCompletion?: string;
  selection: { quote: string; locator: number } | null;
  /** Clears the pending selection once the message is on its way. */
  onSent: () => void;
  /** The learner dropped the quoted passage before sending. */
  onRemoveSelection: () => void;
  /** Reading-specific "reference these other reading conversations" links. */
  linkedSessionIds: string[];
  /** Lets the reader pane drop a quoted selection's focus into the box. */
  prefillInputRef?: React.MutableRefObject<((text: string, append?: boolean) => void) | null>;
}) {
  const {
    state,
    sendMessage,
    submitUserReply,
    cancelStreamingTurn,
    setKBs,
    setLLMSelection,
    setPersonaSelection,
    setResourceSelection,
  } = useChatStateAdapter();
  const { workspaces } = useChatWorkspaces();
  const resourceCatalog = useComposerResources(state.workspaceId, workspaces);
  const { capabilities, activeCapabilityValue, selectCapability } =
    useWorkspaceChatActions();
  const { t } = useTranslation();
  const sessionKey = state.sessionKey;
  const liveSession = useRef<{ key: string; streaming: boolean; selection: typeof selection } | null>(null);
  useLayoutEffect(() => {
    liveSession.current = { key: sessionKey, streaming: state.isStreaming, selection };
    return () => { liveSession.current = null; };
  }, [selection, sessionKey, state.isStreaming]);

  const awaitingUserReply = hasPendingAskUser(
    state.messages[state.messages.length - 1]?.events,
  );

  const handleSubmit = useCallback(
    async (submission: StandaloneComposerSubmission): Promise<StandaloneComposerAdmission> => {
      if (liveSession.current?.key !== sessionKey) return false;
      const sendAsNewMessage = async () => {
        if (selection) {
          setReadingViewport({
            locator: selection.locator,
            selection: selection.quote,
          });
        }
        // The composer's own "@ reference an earlier session" picker and this
        // surface's persistent linked-conversations list share one wire slot;
        // union them rather than letting either silently win.
        const historyReferences = Array.from(
          new Set([...linkedSessionIds, ...submission.historyReferences]),
        );
        const admitted = await sendMessage(
          submission.content,
          submission.attachments,
          // How many times the companion may consult the selected agent this
          // turn. Absent when no agent is picked, which is the ordinary case.
          submission.subagentBudget
            ? {
                ...(submission.config ?? {}),
                subagent_consult_budget: submission.subagentBudget,
              }
            : submission.config,
          submission.notebookReferences,
          historyReferences,
          { bookReferences: submission.bookReferences, resolveOnAdmission: true },
          submission.questionNotebookReferences,
          submission.persona ?? undefined,
          submission.memoryReferences,
        );
        const viewport = getReadingTurnState();
        if (selection?.quote === viewport.selection && selection.locator === viewport.locator) {
          setReadingViewport({ selection: "" });
        }
        if (admitted && liveSession.current?.key === sessionKey && liveSession.current.selection === selection) onSent();
        return admitted;
      };

      if (awaitingUserReply) {
        if (!submission.content.trim()) return false;
        try {
          if (await submitUserReply({ text: submission.content })) {
            return liveSession.current?.key === sessionKey ? "reply" : false;
          }
        } catch {
          notify(t(COMMAND_CONFIRMATION_FAILED), { tone: "error" });
          return false;
        }
        if (liveSession.current?.key !== sessionKey) return false;
        if (liveSession.current.streaming) {
          notify(t(COMMAND_CONFIRMATION_FAILED), { tone: "error" });
          return false;
        }
        if (!await sendAsNewMessage()) return false;
        notify(t(REPLY_SENT_AS_NEW_MESSAGE));
        return "turn";
      }
      return await sendAsNewMessage() ? "turn" : false;
    },
    [
      awaitingUserReply,
      linkedSessionIds,
      onSent,
      selection,
      sendMessage,
      sessionKey,
      submitUserReply,
      t,
    ],
  );

  return (
    <StandaloneComposer
      active={active}
      capabilities={capabilities}
      activeCapValue={activeCapabilityValue}
      onSelectCapability={selectCapability}
      showCapabilityChip
      hasMessages={state.messages.length > 0}
      isStreaming={state.isStreaming}
      awaitingUserReply={awaitingUserReply}
      selectedKnowledgeBases={state.knowledgeBases}
      onKnowledgeBasesChange={setKBs}
      llmSelection={state.llmSelection}
      onLLMSelectionChange={setLLMSelection}
      personaSelection={state.personaSelection}
      onPersonaSelectionChange={setPersonaSelection}
      resourceCatalog={resourceCatalog}
      resourceSelection={state.resourceSelection}
      onResourceSelectionChange={setResourceSelection}
      onSubmit={handleSubmit}
      onCancelStreaming={cancelStreamingTurn}
      inputPlaceholder={placeholder}
      inputPlaceholderCompletion={placeholderCompletion}
      inputHeader={
        selection ? (
          <QuotedPassage
            quote={selection.quote}
            onRemove={onRemoveSelection}
          />
        ) : null
      }
      prefillInputRef={prefillInputRef}
    />
  );
}

/**
 * The passage the next message is about, inside the box it will be sent from.
 *
 * Drawn the way the sent bubble draws it (a rule and the words, no card), so
 * the quote looks the same before and after it goes.
 */
function QuotedPassage({
  quote,
  onRemove,
}: {
  quote: string;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex items-start gap-1.5 px-4 pt-3">
      <p className="line-clamp-2 min-w-0 flex-1 border-l-2 border-[color-mix(in_srgb,var(--primary)_45%,transparent)] pl-2.5 text-[12.5px] leading-relaxed text-[var(--muted-foreground)]">
        {quote}
      </p>
      <Tooltip label={t("Remove quoted passage")}>
        <button
          type="button"
          aria-label={t("Remove quoted passage")}
          onClick={onRemove}
          className="-mr-1 inline-flex size-6 shrink-0 items-center justify-center rounded-md text-[var(--muted-foreground)] transition hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
        >
          <X size={12} />
        </button>
      </Tooltip>
    </div>
  );
}
