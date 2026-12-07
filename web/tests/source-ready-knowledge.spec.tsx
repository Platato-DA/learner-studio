import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import CreateKbModal from "@/components/knowledge/CreateKbModal";
import KbStatusBadge from "@/components/knowledge/KbStatusBadge";
import { kbCanUploadDocuments, kbCanReindex, kbDetailSections, kbHasLiveProgress, kbProvider, type KnowledgeBase } from "@/lib/knowledge-helpers";
import { getKnowledgeUploadPolicy } from "@/features/knowledge/api/client";

const fixture = vi.hoisted(() => ({ embedding: vi.fn(), llm: vi.fn(), fetch: vi.fn() }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/lib/api", () => ({ apiUrl: (url: string) => url, apiFetch: fixture.fetch }));
vi.mock("@/hooks/useEmbeddingModels", () => ({ useEmbeddingModels: fixture.embedding }));
vi.mock("@/hooks/useLLMOptions", () => ({ useLLMOptions: fixture.llm }));
vi.mock("@/components/common/Modal", () => ({ default: ({ children, footer, title }: { children: ReactNode; footer: ReactNode; title: string }) => <div role="dialog" aria-label={title}>{children}{footer}</div> }));
vi.mock("@/components/knowledge/FileDropZone", () => ({ default: ({ onChange }: { onChange: (files: File[]) => void }) => <button type="button" onClick={() => onChange([new File(["课堂规则"], "lesson.md", { type: "text/markdown" })])}>Choose sample</button> }));

const sourceKb: KnowledgeBase = {
  name: "course", status: "source_ready",
  metadata: { source_only: true, source_reading: true, reading_status: "stored", index_ready: false },
  statistics: { rag_initialized: false, index_ready: false, raw_documents: 1, index_versions: [] },
};

it("stores originals without mounting model selectors and permits a name plus file submission", async () => {
  const onCreate = vi.fn().mockResolvedValue(undefined);
  const onClose = vi.fn();
  render(<CreateKbModal isOpen onClose={onClose} providers={[]}
    uploadPolicy={{ source_reading: true, extensions: [".pdf", ".md", ".txt"], accept: ".pdf,.md,.txt", max_file_size_bytes: 5_242_880, max_files: 12 }}
    onCreate={onCreate} onConnectLinkedFolder={vi.fn()} onConnectObsidian={vi.fn()}
    onConnectLightRagServer={vi.fn()} onConnectWeKnora={vi.fn()} onConnectMarginNote4={vi.fn()} onConnectIma={vi.fn()} />);
  fireEvent.change(screen.getByRole("textbox", { name: "Knowledge base name" }), { target: { value: "Course originals" } });
  fireEvent.click(screen.getByRole("button", { name: "Choose sample" }));
  expect(screen.getByRole("button", { name: "Create" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "Create" }));
  await waitFor(() => expect(onCreate).toHaveBeenCalledTimes(1));
  expect(onCreate.mock.calls[0][0]).toEqual({ name: "Course originals", provider: "llamaindex", files: [expect.any(File)], storageWorkspaceId: "" });
  expect(fixture.embedding).not.toHaveBeenCalled();
  expect(fixture.llm).not.toHaveBeenCalled();
  expect(onClose).toHaveBeenCalledTimes(1);
});

it("labels stored originals separately, permits append and exposes no rebuild or linked-source tabs", () => {
  render(<KbStatusBadge kb={sourceKb} />);
  expect(screen.getByText("Originals stored")).toBeInTheDocument();
  expect(screen.queryByText("Ready")).toBeNull();
  expect(kbProvider(sourceKb)).toBe("selected-text");
  expect(kbCanUploadDocuments(sourceKb, false)).toBe(true);
  expect(kbCanReindex(sourceKb)).toBe(false);
  expect(kbHasLiveProgress({ ...sourceKb, progress: { stage: "processing_documents" } })).toBe(false);
  expect(kbDetailSections(sourceKb)).toEqual(["files", "add", "settings"]);
  expect(kbCanUploadDocuments({ ...sourceKb, read_only: true }, false)).toBe(false);
});

it("retains the server source-reading policy without re-adding image extensions", async () => {
  fixture.fetch.mockResolvedValue({ ok: true, json: async () => ({ source_reading: true, extensions: [".pdf", ".md", ".markdown", ".txt"], accept: ".pdf,.md,.markdown,.txt", max_file_size_bytes: 5_242_880, max_files: 12 }) });
  const policy = await getKnowledgeUploadPolicy({ force: true });
  expect(policy.source_reading).toBe(true);
  expect(policy.max_files).toBe(12);
  expect(policy.extensions).toEqual([".markdown", ".md", ".pdf", ".txt"]);
  expect(policy.accept).not.toMatch(/image|png|jpg/);
});
