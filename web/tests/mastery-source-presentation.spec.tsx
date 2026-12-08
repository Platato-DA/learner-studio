// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { StreamEvent } from "@/features/chat/model/protocol";
import { MasterySourcePresentation } from "@/components/chat/home/MasterySourcePresentation";
import { ChatMessageList } from "@/features/chat/messages/ChatMessageList";

const apiFetch = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ apiFetch, apiUrl: (url: string) => url }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key, i18n: { language: "en", resolvedLanguage: "en" } }) }));

const preview = "/api/knowledge-bases/course/source-page?document=lecture.pdf&page=7&digest=abc";
function event(sources: unknown[]): StreamEvent {
  return { type: "sources", source: "chat", stage: "responding", content: "",
    timestamp: 1, metadata: { sources } };
}

beforeEach(() => {
  apiFetch.mockReset().mockResolvedValue({ ok: true, headers: new Headers(),
    arrayBuffer: async () => new ArrayBuffer(4) });
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:source-page");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
});

describe("Explicit Mastery source presentation", () => {
  it.each(["teaching", "reveal"])("renders authenticated %s pages from shared-loop events and replay", async presentation => {
    const sources = event([{ title: "Lecture page 7", preview_url: preview, presentation }]);
    const { rerender, unmount } = render(<MasterySourcePresentation events={[sources, sources]} />);
    expect(await screen.findByRole("img", { name: "Lecture page 7" })).toHaveAttribute("src", "blob:source-page");
    expect(apiFetch).toHaveBeenCalledWith(preview, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    rerender(<MasterySourcePresentation events={[sources]} />);
    expect(apiFetch).toHaveBeenCalledTimes(1);
    unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:source-page");
  });

  it("never fetches private, denied, legacy, external, or non-source rows", () => {
    const marked = { title: "Page", presentation: "teaching", preview_url: preview };
    const wrongType = { ...event([marked]), type: "tool_result" } as StreamEvent;
    render(<MasterySourcePresentation events={[wrongType, event([
      { ...marked, presentation: undefined }, { ...marked, presentation: "inspect" },
      { ...marked, presentation: "denied" }, { ...marked, preview_url: "https://tracker.invalid/pixel" },
      { ...marked, preview_url: "//tracker.invalid/pixel" },
      { ...marked, preview_url: "/api/knowledge-bases/course/../source-page?page=1" },
      { ...marked, preview_url: "/api/knowledge-bases/course/source-page/extra?page=1" },
    ])]} />);
    expect(apiFetch).not.toHaveBeenCalled();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("shows a failed authenticated fetch without exposing a direct image URL", async () => {
    apiFetch.mockResolvedValue({ ok: false, status: 403 });
    render(<MasterySourcePresentation events={[event([{ title: "Page", presentation: "teaching", preview_url: preview }])]} />);
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Failed to load image."));
    expect(screen.queryByRole("img")).toBeNull();
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });

  it("does not allocate an image URL when a response finishes after unmount", async () => {
    let resolve!: (value: ArrayBuffer) => void;
    const bytes = new Promise<ArrayBuffer>(done => { resolve = done; });
    apiFetch.mockResolvedValue({ ok: true, headers: new Headers(), arrayBuffer: () => bytes });
    const { unmount } = render(<MasterySourcePresentation events={[event([
      { title: "Page", presentation: "teaching", preview_url: preview },
    ])]} />);
    await act(async () => {});
    unmount();
    await act(async () => { resolve(new ArrayBuffer(4)); await bytes; });
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });
});

const prefix = "\ufeff标题\n🙂 ";
const cited = "期限为10日。";
const originalText = prefix + cited + "\n";
function selected(filename = "rules.md") {
  return {
    presentation: "teaching",
    source_ref: {
      kind: "selected_text", kb_ref: "course", document_key: filename,
      source_digest: "a".repeat(64), text_digest: "b".repeat(64), parser_signature: "utf8-original/1",
      char_start: 0, char_end: Array.from(originalText).length, line_start: 1, line_end: 3,
      ...(filename.endsWith(".pdf") ? { page_index: 6 } : {}),
    },
    quote: cited,
    quote_location: { char_start: Array.from(prefix).length, char_end: Array.from(prefix + cited).length, line_start: 2, line_end: 2 },
  };
}

describe("Versioned original-text presentation", () => {
  it("reads text only on request and highlights the saved Unicode character span without PDF pages", async () => {
    apiFetch.mockResolvedValue({ ok: true, arrayBuffer: async () => new TextEncoder().encode(originalText).buffer });
    render(<MasterySourcePresentation events={[event([selected(), selected()])]} />);
    expect(apiFetch).not.toHaveBeenCalled();
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.queryByText(/Page/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Read cited original" }));
    const original = await screen.findByLabelText("Original source evidence");
    expect(original.querySelector("mark")).toHaveTextContent(cited);
    expect(original.textContent).toBe(originalText);
    expect(apiFetch).toHaveBeenCalledWith(`/api/knowledge-bases/course/files/rules.md?source_digest=${"a".repeat(64)}`, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });

  it("shows expired evidence on 409 and never displays the replacement file", async () => {
    apiFetch.mockResolvedValue({ ok: false, status: 409 });
    render(<MasterySourcePresentation events={[event([selected()])]} />);
    fireEvent.click(screen.getByRole("button", { name: "Read cited original" }));
    expect(await screen.findByRole("status")).toHaveTextContent("This source has changed. Prepare the lesson again.");
    expect(screen.queryByLabelText("Original source evidence")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("does not guess a location if the retrieved text differs from the saved exact quote", async () => {
    apiFetch.mockResolvedValue({ ok: true, arrayBuffer: async () => new TextEncoder().encode(originalText.replace("10", "11")).buffer });
    render(<MasterySourcePresentation events={[event([selected()])]} />);
    fireEvent.click(screen.getByRole("button", { name: "Read cited original" }));
    expect(await screen.findByRole("status")).toHaveTextContent("The saved quotation no longer matches this text.");
    expect(screen.queryByLabelText("Original source evidence")).toBeNull();
  });

  it("opens a verified PDF at its actual page and releases its binary URL on unmount", async () => {
    const { unmount } = render(<MasterySourcePresentation events={[event([selected("rules.pdf")])]} />);
    fireEvent.click(screen.getByRole("button", { name: "Read cited original" }));
    expect(await screen.findByRole("link", { name: /Open original PDF/ })).toHaveAttribute("href", "blob:source-page#page=7");
    expect(screen.queryByRole("img")).toBeNull();
    unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:source-page");
  });

  it("removes previously opened PDF links when a later question blocks source browsing", async () => {
    const sources = [event([selected("rules.pdf")])];
    const { rerender } = render(<MasterySourcePresentation events={sources} />);
    fireEvent.click(screen.getByRole("button", { name: "Read cited original" }));
    await screen.findByRole("link", { name: /Open original PDF/ });
    rerender(<MasterySourcePresentation events={sources} blocked />);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText(cited)).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Please submit this answer or end the current practice");
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:source-page");
  });

  it("uses the whole transcript to block an older source card until a later verdict arrives", async () => {
    const posed: StreamEvent = { type: "tool_result", source: "mastery_path", stage: "responding", content: "", timestamp: 2,
      metadata: { tool_metadata: { mastery_question: { question_id: "later-question", prompt: "Explain the rule independently.", question_type: "short" } } } };
    const older = { id: 1, role: "assistant" as const, content: "", parentMessageId: null,
      capability: "mastery_path", events: [event([selected()])] };
    const current = { id: 2, role: "assistant" as const, content: "", parentMessageId: 1,
      capability: "mastery_path", events: [posed] };
    const props = { isStreaming: false, onCopyAssistantMessage: async () => undefined, onRegenerateMessage: () => undefined };
    const { rerender } = render(<ChatMessageList {...props} messages={[older, current]} />);
    expect(await screen.findByText("Please submit this answer or end the current practice before checking the original source.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Read cited original" })).toBeNull();
    const graded: StreamEvent = { ...posed, metadata: { tool_metadata: { mastery_grade: { result: { question_id: "later-question", is_correct: true, final: true } } } } };
    rerender(<ChatMessageList {...props} messages={[older, current, { id: 3, role: "assistant", content: "", parentMessageId: 2, capability: "mastery_path", events: [graded] }]} />);
    expect(await screen.findByRole("button", { name: "Read cited original" })).toBeEnabled();
  });


});
