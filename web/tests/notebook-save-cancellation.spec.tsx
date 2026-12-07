// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import SaveToNotebookModal from "@/components/notebook/SaveToNotebookModal";
import { apiFetch } from "@/lib/api";
import { buildConversationNotebookSave } from "@/lib/conversation-notebook-save";
import type { MessageItem } from "@/features/chat/ChatStateAdapter";

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/components/common/PickerShell", () => ({ default: ({ open, children }: { open: boolean; children: React.ReactNode }) => open ? <div>{children}</div> : null }));
vi.mock("@/components/common/PickerHeader", () => ({ default: () => null }));
vi.mock("@/lib/notebook-api", () => ({ listNotebooks: async () => [{ id: "notes", name: "My notes", record_count: 0 }], createNotebook: vi.fn() }));
vi.mock("@/lib/api", () => ({ apiUrl: (url: string) => url, apiFetch: vi.fn() }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const payload = { recordType: "chat" as const, title: "Title", userQuery: "Question", output: "Answer" };

it("allows another save after closing an in-flight save and reopening", async () => {
  vi.mocked(apiFetch).mockImplementation((_url, options) => new Promise((_resolve, reject) => {
    options?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
  }));
  const onClose = vi.fn();
  const view = render(<SaveToNotebookModal open payload={payload} onClose={onClose} />);
  fireEvent.click(await screen.findByText("My notes"));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(apiFetch).toHaveBeenCalledTimes(1));
  await act(async () => view.rerender(<SaveToNotebookModal open={false} payload={payload} onClose={onClose} />));
  view.rerender(<SaveToNotebookModal open payload={payload} onClose={onClose} />);
  fireEvent.click(await screen.findByText("My notes"));
  await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).not.toBeDisabled());
});

it("aborts a pending save when the dialog component unmounts", async () => {
  let signal: AbortSignal | null = null;
  vi.mocked(apiFetch).mockImplementation((_url, options) => {
    signal = options?.signal ?? null;
    return new Promise(() => undefined);
  });
  const view = render(<SaveToNotebookModal open payload={payload} onClose={vi.fn()} />);
  fireEvent.click(await screen.findByText("My notes"));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(apiFetch).toHaveBeenCalledTimes(1));
  view.unmount();
  expect((signal as AbortSignal | null)?.aborted).toBe(true);
});

it("keeps successful saves and their callbacks working", async () => {
  vi.mocked(apiFetch).mockResolvedValue(new Response('data: {"type":"result","added_to_notebooks":["notes"],"summary":"Saved summary"}\n\n'));
  const onClose = vi.fn();
  const onSaved = vi.fn();
  render(<SaveToNotebookModal open payload={payload} onClose={onClose} onSaved={onSaved} />);
  fireEvent.click(await screen.findByText("My notes"));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledWith({ summary: "Saved summary" }));
  expect(onClose).toHaveBeenCalledTimes(1);
});

it("saves only selected settled course citations and retries with the same request identity", async () => {
  const source = (point: string, kind: string, page: number) => ({
    point_id: point, material_id: point + "-material", version: "v1", title: point, page_kind: kind, page,
  });
  const slide = source("kp_slide", "slide", 1);
  const pdf = source("kp_pdf", "page", 2);
  const event = (citations: unknown[]): NonNullable<MessageItem["events"]>[number] => ({
    type: "result",
    timestamp: 1,
    content: "",
    source: "chat",
    stage: "",
    metadata: { course_citations: { course_id: "course", citations } },
  });
  const save = buildConversationNotebookSave([
    { role: "user", content: "Typed source marker [kp_text]" },
    { role: "assistant", content: "Keep this answer", events: [event([slide, pdf, slide])] },
    { role: "assistant", content: "Skip this answer", events: [event([source("kp_excluded", "page", 3)])] },
  ], { source: "chat", fallbackTitle: "Chat", sessionId: "session", activeCapability: "chat", language: "en" });
  vi.mocked(apiFetch)
    .mockResolvedValueOnce(new Response('data: {"type":"error","detail":"Storage unavailable"}\n\n'))
    .mockResolvedValueOnce(new Response('data: {"type":"result","added_to_notebooks":["notes"],"summary":"","summary_status":"unavailable"}\n\n'));
  const close = vi.fn();
  render(<SaveToNotebookModal open payload={save.payload} messages={save.modalMessages} onClose={close} />);
  fireEvent.click(await screen.findByText("My notes"));
  fireEvent.click(screen.getByRole("button", { name: /Skip this answer/ }));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Storage unavailable");
  expect(screen.getByRole("button", { name: /Keep this answer/ })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", { name: /Skip this answer/ })).toHaveAttribute("aria-pressed", "false");
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(close).toHaveBeenCalledOnce());
  const requests = vi.mocked(apiFetch).mock.calls.map(([, options]) => JSON.parse(String(options?.body)));
  expect(requests[0]).toEqual(requests[1]);
  expect(requests[0].output).toBe("## User\nTyped source marker [kp_text]\n\n## Assistant\nKeep this answer");
  expect(requests[0].metadata.course_citations).toEqual([
    { course_id: "course", ...slide }, { course_id: "course", ...pdf },
  ]);
});

it("attributes an edited answer's sources to the original and excludes them when the edit is unchecked", async () => {
  const answer: MessageItem = {
    role: "assistant",
    content: "Original conclusion",
    events: [{
      type: "result", timestamp: 1, content: "", source: "chat", stage: "",
      metadata: { course_citations: { course_id: "course", citations: [{
        point_id: "kp_original", material_id: "material", version: "v1", title: "Original passage", page_kind: "page", page: 1,
      }] } },
    }],
  };
  const save = buildConversationNotebookSave([{ role: "user", content: "Question" }, answer], {
    source: "chat", fallbackTitle: "Chat", sessionId: "session", activeCapability: "chat", language: "en",
    editedAnswer: { message: answer, text: "My conclusion" },
  });
  vi.mocked(apiFetch).mockImplementation(async () => new Response('data: {"type":"error","detail":"Storage unavailable"}\n\n'));
  render(<SaveToNotebookModal open payload={save.payload} messages={save.modalMessages} onClose={vi.fn()} />);
  fireEvent.click(await screen.findByText("My notes"));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await screen.findByRole("alert");
  const readRequest = (index: number) => JSON.parse(String(vi.mocked(apiFetch).mock.calls[index][1]?.body));
  expect(readRequest(0).output).toBe("## User\nQuestion\n\n## Your edit\nMy conclusion");
  expect(readRequest(0).metadata).toMatchObject({
    edited_answer: true,
    original_answer_course_citations: [{ course_id: "course", point_id: "kp_original", page: 1 }],
  });
  expect(readRequest(0).metadata).not.toHaveProperty("course_citations");
  fireEvent.click(screen.getByRole("button", { name: /Your edit.*My conclusion/ }));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(apiFetch).toHaveBeenCalledTimes(2));
  expect(readRequest(1).output).toBe("## User\nQuestion");
  expect(readRequest(1).metadata).not.toHaveProperty("edited_answer");
  expect(readRequest(1).metadata).not.toHaveProperty("original_answer_course_citations");
});
