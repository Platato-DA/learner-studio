// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { createRef, type ComponentProps } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { MessageSquare } from "lucide-react";

import ChatComposer from "@/components/chat/home/ChatComposer";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock("@/lib/workspace-drafts", () => ({
  readWorkspaceDraft: async () => null,
  saveWorkspaceDraft: async () => undefined,
}));

function composer(overrides: Partial<ComponentProps<typeof ChatComposer>> = {}) {
  const onSend = vi.fn();
  const onRequestConfigConfirm = vi.fn();
  const noop = () => undefined;
  const props: ComponentProps<typeof ChatComposer> = {
    composerRef: createRef(), capMenuRef: createRef(), capBtnRef: createRef(),
    spaceMenuRef: createRef(), spaceBtnRef: createRef(), dragCounter: { current: 0 },
    dragging: false, capMenuOpen: false, spaceMenuOpen: false, hasMessages: true,
    attachments: [], attachmentError: null,
    activeCap: { value: "", label: "Chat", description: "Chat", icon: MessageSquare,
      allowedTools: [] },
    knowledgeBases: [], llmOptions: [], activeLLMDefault: null, llmSelection: null,
    llmOptionsLoading: false, llmOptionsError: false,
    selectedNotebookRecords: [], selectedBookReferences: [], selectedHistorySessions: [],
    selectedAgentSessions: [], selectedQuestionEntries: [], notebookReferenceGroups: [],
    selectedPersona: null, selectedMemoryFiles: [], selectedKnowledgeBases: [],
    isStreaming: false, isVisualizeMode: false, capabilityNeedsConfig: false,
    capabilityConfigConfirmed: false, onRequestConfigConfirm, capabilities: [],
    onSetCapMenuOpen: noop, onSetSpaceMenuOpen: noop, onToggleKB: noop,
    onSelectLLM: noop, onSelectNotebookPicker: noop, onSelectBookPicker: noop,
    onSelectHistoryPicker: noop, onSelectAgentsPicker: noop, onSelectQuestionBankPicker: noop,
    onSelectPersonaPicker: noop, onSelectMemoryPicker: noop, onClearPersona: noop,
    onToggleMemoryFile: noop, onSend, onRemoveAttachment: noop, onRemoveHistory: noop,
    onRemoveAgent: noop, onRemoveBookReference: noop, onRemoveNotebook: noop,
    onRemoveQuestion: noop, onDragEnter: noop, onDragLeave: noop, onDragOver: noop,
    onDrop: noop, onPaste: noop, onAddFiles: noop, onSelectCapability: noop,
    onCancelStreaming: noop,
    ...overrides,
  };
  render(<ChatComposer {...props} />);
  const input = screen.getByRole("textbox");
  fireEvent.change(input, { target: { value: "Explain limits" } });
  return { input, onSend, onRequestConfigConfirm };
}

it("opens the required configuration on Enter and preserves the unsent draft", async () => {
  const { input, onSend, onRequestConfigConfirm } = composer({ capabilityNeedsConfig: true });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(onRequestConfigConfirm).toHaveBeenCalledOnce());
  expect(onSend).not.toHaveBeenCalled();
  expect(input).toHaveValue("Explain limits");
});

it("sends an answer with Enter while the streaming turn awaits the user", () => {
  const { input, onSend } = composer({ isStreaming: true, awaitingUserReply: true });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onSend).toHaveBeenCalledExactlyOnceWith("Explain limits");
  expect(input).toHaveValue("");
});

it("preserves text while an ordinary turn is streaming and explains the locked submit", () => {
  const { input, onSend } = composer({ isStreaming: true });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onSend).not.toHaveBeenCalled();
  expect(input).toHaveValue("Explain limits");
  expect(screen.getByText("Still replying. Wait a moment, or stop the current answer first.")).toBeVisible();
});

it("sends confirmed configuration and keeps Shift Enter available", () => {
  const { input, onSend } = composer({ capabilityNeedsConfig: true, capabilityConfigConfirmed: true });
  fireEvent.keyDown(input, { key: "Enter", shiftKey: true });
  expect(onSend).not.toHaveBeenCalled();
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onSend).toHaveBeenCalledExactlyOnceWith("Explain limits");
});

it("keeps the original draft while send checks are pending and if they refuse it", async () => {
  let finish!: (accepted: boolean) => void;
  const onSend = vi.fn(() => new Promise<boolean>((resolve) => { finish = resolve; }));
  const { input } = composer({ onSend });
  fireEvent.keyDown(input, { key: "Enter" });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onSend).toHaveBeenCalledExactlyOnceWith("Explain limits");
  expect(input).toHaveValue("Explain limits");
  expect(screen.getByRole("button", { name: "Preparing" })).toHaveAttribute("aria-disabled", "true");
  await act(async () => finish(false));
  expect(input).toHaveValue("Explain limits");
  expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
});

it("preserves a new draft typed while a previous answer is being accepted", async () => {
  let finish!: (accepted: boolean) => void;
  const onSend = vi.fn(() => new Promise<boolean>((resolve) => { finish = resolve; }));
  const { input } = composer({ onSend, isStreaming: true, awaitingUserReply: true });
  fireEvent.keyDown(input, { key: "Enter" });
  fireEvent.change(input, { target: { value: "Why is that?" } });
  await act(async () => finish(true));
  expect(onSend).toHaveBeenCalledExactlyOnceWith("Explain limits");
  expect(input).toHaveValue("Why is that?");
});

it("keeps Stop available while Start is disabled and ignores repeats while cancelling", async () => {
  let finish!: () => void;
  const onCancelStreaming = vi.fn(() => new Promise<void>((resolve) => { finish = resolve; }));
  const { input } = composer({ isStreaming: true, sendDisabled: true, onCancelStreaming });
  fireEvent.click(screen.getByRole("button", { name: "Stop generating" }));
  fireEvent.click(screen.getByRole("button", { name: "Cancelling…" }));
  expect(onCancelStreaming).toHaveBeenCalledOnce();
  expect(input).toHaveValue("Explain limits");
  await act(async () => finish());
  expect(screen.getByRole("button", { name: "Stop generating" })).toBeEnabled();
});

it("shows ongoing generation when the current surface cannot cancel it", () => {
  composer({ isStreaming: true, onCancelStreaming: undefined });
  expect(screen.getByRole("button", { name: "Generating" })).toHaveAttribute("aria-disabled", "true");
  expect(screen.queryByRole("button", { name: "Stop generating" })).not.toBeInTheDocument();
});


it("commits a Chinese IME candidate before allowing plain Enter to submit the full learner text once", async () => {
  const { input, onSend } = composer({});
  fireEvent.compositionStart(input);
  fireEvent.change(input, { target: { value: "为什么两次事件独立？" } });
  fireEvent.keyDown(input, { key: "Enter", keyCode: 229 });
  fireEvent.compositionEnd(input);
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onSend).not.toHaveBeenCalled();
  await new Promise(resolve => setTimeout(resolve, 1));
  fireEvent.keyDown(input, { key: "Enter", shiftKey: true });
  expect(onSend).not.toHaveBeenCalled();
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(onSend).toHaveBeenCalledExactlyOnceWith("为什么两次事件独立？"));
});

it("UX-1 answers Enter and Send while sending is blocked, without sending or clearing the draft", () => {
  const onSendBlocked = vi.fn();
  const { input, onSend } = composer({ sendDisabled: true, onSendBlocked, sendBlockedHint: "Set up a model before sending." });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onSendBlocked).toHaveBeenCalledOnce();
  const send = screen.getByRole("button", { name: "Send" });
  expect(send).toBeEnabled();
  fireEvent.click(send);
  expect(onSendBlocked).toHaveBeenCalledTimes(2);
  expect(onSend).not.toHaveBeenCalled();
  expect(input).toHaveValue("Explain limits");
});

it("keeps a blocked composer silent and disabled when the page offers no explanation", () => {
  const { input, onSend } = composer({ sendDisabled: true });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onSend).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  expect(input).toHaveValue("Explain limits");
});
