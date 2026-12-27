import { useRef, useState } from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { MessageSquare } from "lucide-react";

import ChatComposer from "@/components/chat/home/ChatComposer";
import { fileToPendingAttachment, selectAttachmentFiles, type PendingAttachment } from "@/features/chat/controllers/pending-attachments";
import type { CapabilityDef } from "@/features/capabilities/presentation";
import type { readWorkspaceDraft, saveWorkspaceDraft, WorkspaceDraft } from "@/lib/workspace-drafts";

const drafts = vi.hoisted(() => ({
  read: vi.fn<typeof readWorkspaceDraft>(),
  save: vi.fn<typeof saveWorkspaceDraft>(),
}));

vi.mock("@/lib/workspace-drafts", () => ({
  readWorkspaceDraft: drafts.read,
  saveWorkspaceDraft: drafts.save,
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

const activeCap: CapabilityDef = {
  value: "",
  label: "Chat",
  description: "Flexible conversation with any tool",
  icon: MessageSquare,
  allowedTools: [],
};

// Drop queued once-mocks so a test whose re-read never happens (e.g. on the
// pre-fix code, where the switch chain rejects first) cannot leak its
// responses into the next test.
beforeEach(() => {
  drafts.read.mockReset();
  drafts.save.mockReset();
});

function Harness({ onSend = () => {}, onAddFiles = () => {}, attachments = [], draftSlot }: {
  onSend?: (content: string) => void;
  onAddFiles?: (files: File[]) => void;
  attachments?: PendingAttachment[];
  draftSlot?: string;
}) {
  const composerRef = useRef<HTMLDivElement>(null);
  const capMenuRef = useRef<HTMLDivElement>(null);
  const capBtnRef = useRef<HTMLButtonElement>(null);
  const spaceMenuRef = useRef<HTMLDivElement>(null);
  const spaceBtnRef = useRef<HTMLButtonElement>(null);
  const dragCounter = useRef(0);
  return (
    <ChatComposer
      composerRef={composerRef}
      capMenuRef={capMenuRef}
      capBtnRef={capBtnRef}
      spaceMenuRef={spaceMenuRef}
      spaceBtnRef={spaceBtnRef}
      dragCounter={dragCounter}
      dragging={false}
      capMenuOpen={false}
      spaceMenuOpen={false}
      hasMessages={false}
      draftSlot={draftSlot}
      attachments={attachments}
      attachmentError={null}
      activeCap={activeCap}
      knowledgeBases={[]}
      llmOptions={[]}
      activeLLMDefault={null}
      llmSelection={null}
      llmOptionsLoading={false}
      llmOptionsError={false}
      selectedNotebookRecords={[]}
      selectedBookReferences={[]}
      selectedHistorySessions={[]}
      selectedAgentSessions={[]}
      selectedQuestionEntries={[]}
      notebookReferenceGroups={[]}
      selectedPersona={null}
      selectedMemoryFiles={[]}
      selectedKnowledgeBases={[]}
      isStreaming={false}
      isVisualizeMode={false}
      capabilityNeedsConfig={false}
      capabilityConfigConfirmed={false}
      onRequestConfigConfirm={() => {}}
      capabilities={[activeCap]}
      onSetCapMenuOpen={() => {}}
      onSetSpaceMenuOpen={() => {}}
      onToggleKB={() => {}}
      onSelectLLM={() => {}}
      onSelectNotebookPicker={() => {}}
      onSelectBookPicker={() => {}}
      onSelectHistoryPicker={() => {}}
      onSelectAgentsPicker={() => {}}
      onSelectQuestionBankPicker={() => {}}
      onSelectPersonaPicker={() => {}}
      onSelectMemoryPicker={() => {}}
      onClearPersona={() => {}}
      onToggleMemoryFile={() => {}}
      onSend={onSend}
      onRemoveAttachment={() => {}}
      onRemoveHistory={() => {}}
      onRemoveAgent={() => {}}
      onRemoveBookReference={() => {}}
      onRemoveNotebook={() => {}}
      onRemoveQuestion={() => {}}
      onDragEnter={() => {}}
      onDragLeave={() => {}}
      onDragOver={() => {}}
      onDrop={() => {}}
      onPaste={() => {}}
      onAddFiles={onAddFiles}
      onSelectCapability={() => {}}
      onCancelStreaming={() => {}}
    />
  );
}

function switchWorkspace(): Promise<void>[] {
  const pending: Promise<void>[] = [];
  act(() => {
    window.dispatchEvent(
      new CustomEvent<Promise<void>[]>("deeptutor:before-workspace-switch", {
        detail: pending,
      }),
    );
  });
  return pending;
}

it.each([undefined, { text: "earlier draft", attachments: [] }])(
  "preserves the other course tab's new autosave on untouched switch and unmount (%#)",
  async (original) => {
    let stored: WorkspaceDraft | undefined = original;
    drafts.read.mockImplementation(async () => stored);
    drafts.save.mockImplementation(async draft => { stored = draft; });
    const slot = "study-desk:course:math:old-session";
    const first = render(<Harness draftSlot={slot} />);
    const untouched = render(<Harness draftSlot={slot} />);
    await act(async () => {});
    fireEvent.change(within(first.container).getByRole("textbox"), { target: { value: "new draft" } });
    await waitFor(() => expect(stored?.text).toBe("new draft"));
    expect(within(untouched.container).getByRole("textbox")).toHaveValue(original?.text ?? "");
    first.unmount();
    await Promise.all(switchWorkspace());
    untouched.unmount();
    await act(async () => {});
    expect(drafts.save).toHaveBeenCalledOnce();
    expect(stored).toEqual({ text: "new draft", attachments: [] });
  },
);

it("does not clear a draft that had not yet appeared when a message was sent", async () => {
  let finish!: (value: WorkspaceDraft) => void;
  drafts.read.mockReturnValue(new Promise<WorkspaceDraft>(resolve => { finish = resolve; }));
  drafts.save.mockResolvedValue(undefined);
  render(<Harness draftSlot="/course" />);
  const input = screen.getByRole("textbox");
  fireEvent.change(input, { target: { value: "sent before restore" } });
  fireEvent.keyDown(input, { key: "Enter" });
  await act(async () => { finish({ text: "other tab", attachments: [] }); });
  await Promise.all(switchWorkspace());
  expect(drafts.save).not.toHaveBeenCalled();
  expect(input).toHaveValue("");
});

it("removes only the sent text after merging an early edit with an unseen draft", async () => {
  const original = { text: "other tab", attachments: [] };
  drafts.read.mockResolvedValue(original);
  drafts.save.mockResolvedValue(undefined);
  render(<Harness draftSlot="/course" />);
  const input = screen.getByRole("textbox");
  fireEvent.change(input, { target: { value: "send this" } });
  await waitFor(() => expect(drafts.save).toHaveBeenCalledWith(
    { text: "other tab\nsend this", attachments: [] }, "", "/course", { version: expect.any(Object) },
  ));
  fireEvent.keyDown(input, { key: "Enter" });
  await Promise.all(switchWorkspace());
  expect(drafts.save).toHaveBeenLastCalledWith(original, "", "/course", { version: expect.any(Object) });
});

it("waits for an in-flight autosave when switching without replaying the old text", async () => {
  drafts.read.mockResolvedValue(undefined);
  let finish!: () => void;
  drafts.save.mockReturnValue(new Promise<void>(resolve => { finish = resolve; }));
  render(<Harness draftSlot="/course" />);
  await act(async () => {});
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "edited here" } });
  await waitFor(() => expect(drafts.save).toHaveBeenCalledOnce());
  const switched = vi.fn();
  const pending = Promise.all(switchWorkspace()).then(switched);
  await act(async () => {});
  expect(switched).not.toHaveBeenCalled();
  finish();
  await pending;
  await Promise.all(switchWorkspace());
  expect(drafts.save).toHaveBeenCalledOnce();
});

it("saves a file-only edit but never treats restoring an attachment as another edit", async () => {
  const file = { filename: "notes.pdf", mimeType: "application/pdf", base64: "Zm9v" };
  drafts.read.mockResolvedValue({ text: "", attachments: [file] });
  drafts.save.mockResolvedValue(undefined);
  const view = render(<Harness draftSlot="/course" />);
  await act(async () => {});
  view.rerender(<Harness draftSlot="/course" attachments={[{ ...file, type: "file" }]} />);
  await Promise.all(switchWorkspace());
  expect(drafts.save).not.toHaveBeenCalled();
  view.rerender(<Harness draftSlot="/course" attachments={[]} />);
  await Promise.all(switchWorkspace());
  expect(drafts.save).toHaveBeenCalledOnce();
  expect(drafts.save).toHaveBeenLastCalledWith(
    { text: "", attachments: [] }, "", "/course", { version: expect.any(Object) },
  );
});

it("keeps filtered-out draft files through a partial restore, edits and explicit removal", async () => {
  const first = { filename: "notes.pdf", mimeType: "application/pdf", base64: "QQ==" };
  const second = { ...first, filename: "larger.pdf", base64: "QkI=" };
  drafts.read.mockResolvedValue({ text: "original", attachments: [first, second] });
  drafts.save.mockResolvedValue(undefined);
  const onAddFiles = vi.fn();
  const view = render(<Harness draftSlot="/course" onAddFiles={onAddFiles} />);
  await act(async () => {});
  // The current attachment quota only admits the first file.
  const { accepted, rejected } = selectAttachmentFiles(onAddFiles.mock.calls[0][0], 0, { maxFileBytes: 2, maxTotalBytes: 2 });
  expect(rejected).toEqual([{ name: second.filename, reason: "quota" }]);
  const attachments = await Promise.all(accepted.map(fileToPendingAttachment));
  view.rerender(<Harness draftSlot="/course" attachments={attachments} />);
  await Promise.all(switchWorkspace());
  expect(drafts.save).not.toHaveBeenCalled();
  expect(screen.getByRole("alert")).toHaveTextContent(second.filename);
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "edited" } });
  await Promise.all(switchWorkspace());
  expect(drafts.save).toHaveBeenLastCalledWith(
    { text: "edited", attachments: [first, second] }, "", "/course", { version: expect.any(Object) },
  );
  view.rerender(<Harness draftSlot="/course" attachments={[]} />);
  await Promise.all(switchWorkspace());
  expect(drafts.save).toHaveBeenLastCalledWith(
    { text: "edited", attachments: [second] }, "", "/course", { version: expect.any(Object) },
  );
  fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  await Promise.all(switchWorkspace());
  expect(drafts.save).toHaveBeenLastCalledWith(
    { text: "edited", attachments: [] }, "", "/course", { version: expect.any(Object) },
  );
});

it.each([false, true])("keeps files added during send admission on the next switch (initial file=%s)", async initial => {
  const first = { filename: "same.pdf", type: "file", mimeType: "application/pdf", base64: "QQ==" };
  const next = { ...first };
  const sent = initial ? [first] : [];
  drafts.read.mockResolvedValue(undefined);
  drafts.save.mockResolvedValue(undefined);
  let finish!: (accepted: boolean) => void;
  const onSend = vi.fn(() => new Promise<boolean>(resolve => { finish = resolve; }));
  const view = render(<Harness draftSlot="/course" onSend={onSend} attachments={sent} />);
  await act(async () => {});
  const input = screen.getByRole("textbox");
  fireEvent.change(input, { target: { value: "send now" } });
  fireEvent.keyDown(input, { key: "Enter" });
  view.rerender(<Harness draftSlot="/course" onSend={onSend} attachments={[...sent, next]} />);
  await act(async () => { finish(true); });
  await Promise.all(switchWorkspace());
  expect(input).toHaveValue("");
  expect(drafts.save).toHaveBeenLastCalledWith(
    { text: "", attachments: [{ filename: next.filename, mimeType: next.mimeType, base64: next.base64 }] },
    "", "/course", { version: expect.any(Object) },
  );
});

it("keeps a conflicting local edit visible and refuses the switch instead of discarding it", async () => {
  drafts.read.mockResolvedValue({ text: "shared", attachments: [] });
  drafts.save.mockRejectedValue(new DOMException("Changed", "VersionError"));
  render(<Harness draftSlot="/course" />);
  await act(async () => {});
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "my edit" } });
  expect(await screen.findByRole("alert")).toHaveTextContent("A newer draft was saved in another tab");
  await act(async () => {
    await expect(Promise.all(switchWorkspace())).rejects.toMatchObject({ name: "VersionError" });
  });
  expect(screen.getByRole("textbox")).toHaveValue("my edit");
});

it("clears an admitted message once using the same version that was restored", async () => {
  drafts.read.mockResolvedValue({ text: "ready to send", attachments: [] });
  drafts.save.mockResolvedValue(undefined);
  const onSend = vi.fn();
  render(<Harness draftSlot="/course" onSend={onSend} />);
  await act(async () => {});
  fireEvent.keyDown(screen.getByRole("textbox"), { key: "Enter" });
  await Promise.all(switchWorkspace());
  expect(onSend).toHaveBeenCalledWith("ready to send");
  expect(drafts.save).toHaveBeenCalledExactlyOnceWith(
    { text: "", attachments: [] }, "", "/course", { version: expect.any(Object) },
  );
  expect(drafts.save.mock.calls[0][3]?.version).toBe(drafts.read.mock.calls[0][2]);
});

it.each([false, true])("clears /chat and versions the next draft under the assigned URL (early replace=%s)", async early => {
  const previous = location.href;
  history.replaceState(null, "", "/chat");
  try {
    drafts.read.mockResolvedValueOnce({ text: "first turn", attachments: [] }).mockResolvedValue(undefined);
    drafts.save.mockResolvedValue(undefined);
    let finish!: (accepted: boolean) => void;
    render(<Harness onSend={() => new Promise<boolean>(resolve => { finish = resolve; })} />);
    await act(async () => {});
    const input = screen.getByRole("textbox");
    fireEvent.keyDown(input, { key: "Enter" });
    if (early) history.replaceState(null, "", "/chat/assigned");
    await act(async () => { finish(true); });
    if (!early) history.replaceState(null, "", "/chat/assigned");
    fireEvent.change(input, { target: { value: "next question" } });
    await act(async () => { await Promise.all(switchWorkspace()); });
    expect(drafts.read.mock.calls.map(call => call[1])).toEqual(["/chat", "/chat/assigned"]);
    expect(drafts.save.mock.calls.map(([draft, , path]) => [draft.text, path])).toEqual([
      ["", "/chat"], ["next question", "/chat/assigned"],
    ]);
    expect(drafts.read.mock.calls[0][2]).not.toBe(drafts.read.mock.calls[1][2]);
    drafts.save.mock.calls.forEach((call, i) => expect(call[3]?.version).toBe(drafts.read.mock.calls[i][2]));
  } finally {
    history.replaceState(null, "", previous);
  }
});

it("keeps the workspace switch usable when restore failed and nothing new was typed", async () => {
  drafts.read.mockRejectedValue(new Error("indexeddb unavailable"));
  drafts.save.mockResolvedValue(undefined);
  render(<Harness />);

  const pending = switchWorkspace();

  await expect(Promise.all(pending)).resolves.toBeDefined();
  expect(drafts.save).not.toHaveBeenCalled();
});

it("saves newly typed text merged with the stored draft when switching after a failed restore", async () => {
  drafts.read
    .mockRejectedValueOnce(new Error("indexeddb unavailable"))
    .mockResolvedValueOnce({ text: "stored draft", attachments: [] });
  drafts.save.mockResolvedValue(undefined);
  render(<Harness />);
  await act(async () => {});

  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: "typed after failure" },
  });
  const pending = switchWorkspace();

  await expect(Promise.all(pending)).resolves.toBeDefined();
  expect(drafts.save).toHaveBeenCalledTimes(1);
  expect(drafts.save).toHaveBeenCalledWith({
    text: "stored draft\ntyped after failure",
    attachments: [],
  }, undefined, "/", { version: expect.any(Object) });
});

it("keeps typed text on a retried switch after the first merge save failed", async () => {
  drafts.read
    .mockRejectedValueOnce(new Error("indexeddb unavailable"))
    .mockResolvedValueOnce(undefined);
  drafts.save
    .mockRejectedValueOnce(new Error("QuotaExceededError"))
    .mockResolvedValue(undefined);
  render(<Harness />);
  await act(async () => {});

  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: "typed after failure" },
  });
  let pending = switchWorkspace();
  await expect(Promise.all(pending)).rejects.toBeDefined();

  pending = switchWorkspace();
  await expect(Promise.all(pending)).resolves.toBeDefined();
  expect(drafts.save).toHaveBeenCalledTimes(2);
  expect(drafts.save).toHaveBeenLastCalledWith({
    text: "typed after failure",
    attachments: [],
  }, undefined, "/", { version: expect.any(Object) });
});

it("keeps typed text when the stored draft has attachments but no text", async () => {
  const storedAttachments = [
    { filename: "notes.pdf", base64: "Zm9v", mimeType: "application/pdf" },
  ];
  drafts.read
    .mockRejectedValueOnce(new Error("indexeddb unavailable"))
    .mockResolvedValueOnce({ text: "", attachments: storedAttachments });
  drafts.save.mockResolvedValue(undefined);
  render(<Harness />);
  await act(async () => {});

  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: "typed after failure" },
  });
  const pending = switchWorkspace();

  await expect(Promise.all(pending)).resolves.toBeDefined();
  expect(drafts.save).toHaveBeenCalledTimes(1);
  expect(drafts.save).toHaveBeenCalledWith({
    text: "typed after failure",
    attachments: storedAttachments,
  }, undefined, "/", { version: expect.any(Object) });
});

it("rejects the switch when a re-read of the stored draft still fails after new input", async () => {
  drafts.read.mockRejectedValue(new Error("indexeddb unavailable"));
  drafts.save.mockResolvedValue(undefined);
  render(<Harness />);
  await act(async () => {});

  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: "typed after failure" },
  });
  const pending = switchWorkspace();

  await expect(Promise.all(pending)).rejects.toBeDefined();
  expect(drafts.save).not.toHaveBeenCalled();
});

it("does not clear the stored draft when the user sends text after a failed restore", async () => {
  drafts.read.mockRejectedValue(new Error("indexeddb unavailable"));
  drafts.save.mockResolvedValue(undefined);
  const onSend = vi.fn();
  render(<Harness onSend={onSend} />);
  await act(async () => {});

  const input = screen.getByRole("textbox");
  fireEvent.change(input, { target: { value: "typed after failed restore" } });
  fireEvent.keyDown(input, { key: "Enter" });

  expect(onSend).toHaveBeenCalledWith("typed after failed restore");
  expect(drafts.save).not.toHaveBeenCalled();
});

it("still saves the composer content on workspace switch after a successful restore", async () => {
  drafts.read.mockResolvedValue(undefined);
  drafts.save.mockResolvedValue(undefined);
  render(<Harness />);

  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: "saved on switch" },
  });
  const pending = switchWorkspace();

  await expect(Promise.all(pending)).resolves.toBeDefined();
  expect(drafts.save).toHaveBeenCalledWith({
    text: "saved on switch",
    attachments: [],
  }, undefined, "/", { version: expect.any(Object) });
});

it("restores a page JPEG as a removable file without sending the draft", async () => {
  const onAddFiles = vi.fn();
  const onSend = vi.fn();
  drafts.read.mockResolvedValue({
    text: "Explain this plot",
    attachments: [{ filename: "page-2.jpg", mimeType: "image/jpeg", base64: "/9j/2Q==" }],
  });
  await act(async () => { render(<Harness onAddFiles={onAddFiles} onSend={onSend} />); });
  expect(onAddFiles).toHaveBeenCalledOnce();
  const [file] = onAddFiles.mock.calls[0][0];
  expect(file).toBeInstanceOf(File);
  expect(file).toMatchObject({ name: "page-2.jpg", type: "image/jpeg", size: 4 });
  expect(onSend).not.toHaveBeenCalled();
});

const source = {
  kind: "course_page_snapshot", courseId: "math", materialId: "book", version: "v1", page: 7, snapshotId: "snapshot",
} as const;

it("keeps the page source through File conversion, editing and a second save alongside an identical user upload", async () => {
  const own = { filename: "page-7.jpg", mimeType: "image/jpeg", base64: "/9j/2Q==" };
  const page = { ...own, source };
  drafts.read.mockResolvedValue({ text: "Explain page seven", attachments: [page, own] });
  drafts.save.mockResolvedValue(undefined);

  const converted = vi.fn();
  function ComposerWithFiles() {
    const [attachments, setAttachments] = useState<PendingAttachment[]>([]);
    return <Harness draftSlot="/course" attachments={attachments} onAddFiles={async files => {
      const next = await Promise.all(files.map(fileToPendingAttachment));
      converted(next);
      setAttachments(next);
    }} />;
  }
  render(<ComposerWithFiles />);
  await waitFor(() => expect(screen.getByRole("textbox")).toHaveValue("Explain page seven"));
  await waitFor(() => expect(converted).toHaveBeenCalledOnce());
  expect(converted.mock.calls[0][0][0].source).toEqual(source);
  expect(converted.mock.calls[0][0][1]).not.toHaveProperty("source");
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Explain it again" } });
  await waitFor(() => expect(drafts.save).toHaveBeenCalledWith(
    { text: "Explain it again", attachments: [page, own] }, "", "/course", { version: expect.any(Object) },
  ));
  await Promise.all(switchWorkspace());
  expect(drafts.save).toHaveBeenLastCalledWith(
    { text: "Explain it again", attachments: [page, own] }, "", "/course", { version: expect.any(Object) },
  );
});

it.each([{ source }, {}])("warns about an unavailable page after a refresh and preserves the reminder on autosave (%#)", async meta => {
  const missing = { filename: "page-7.jpg", mimeType: "image/jpeg", ...meta };
  const onAddFiles = vi.fn();
  drafts.read.mockResolvedValue({ text: "Explain this image", attachments: [missing] });
  drafts.save.mockResolvedValue(undefined);
  render(<Harness draftSlot="/course" onAddFiles={onAddFiles} />);
  const notice = await screen.findByRole("alert");
  expect(notice).toHaveTextContent("Reattach them before sending.");
  expect(notice).toHaveTextContent("page-7.jpg");
  expect(onAddFiles).not.toHaveBeenCalled();
  expect(drafts.save).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Explain this image again" } });
  await waitFor(() => expect(drafts.save).toHaveBeenCalledWith(
    { text: "Explain this image again", attachments: [missing] }, "", "/course", { version: expect.any(Object) },
  ));
  fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByRole("alert")).toBeNull();
  await waitFor(() => expect(drafts.save).toHaveBeenLastCalledWith(
    { text: "Explain this image again", attachments: [] }, "", "/course", { version: expect.any(Object) },
  ));
});
