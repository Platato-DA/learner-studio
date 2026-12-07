import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import KbFilesTab from "@/components/knowledge/KbFilesTab";
import KbDocumentList from "@/components/knowledge/KbDocumentList";
import { uploadKnowledgeBaseFiles } from "@/features/knowledge/api/client";
import { knowledgeFileRevision } from "@/lib/knowledge-file-events";
import { knowledgeProvenanceLabel, type KnowledgeBase } from "@/lib/knowledge-helpers";
import type { FilePreviewSource } from "@/components/chat/preview/previewerFor";

const fixture = vi.hoisted(() => ({ fetch: vi.fn(), mobile: true }));
vi.mock("@/lib/api", () => ({ apiUrl: (url: string) => url, apiFetch: fixture.fetch }));
vi.mock("@/hooks/useDevice", () => ({ useDevice: () => ({ isMobile: fixture.mobile }) }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({
  t: (key: string) => key === "just now" ? "刚刚" : key,
  i18n: { language: "zh" },
}) }));
vi.mock("@/components/knowledge/KbFilePreview", () => ({ default: ({ source, onToggleFileList }: { source: FilePreviewSource | null; onToggleFileList: () => void }) => <div data-testid="preview">
  <span>{source ? `Preview: ${source.filename}` : "No selected preview"}</span>
  <button type="button" onClick={onToggleFileList}>Back to file list</button>
</div> }));
vi.mock("@/components/knowledge/KbVisualCoverage", () => ({ default: () => null }));

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

it("updates a mounted raw file tree after synchronous upload, clears stale previews and switches phone panes", async () => {
  const kb: KnowledgeBase = { id: "account:kb:mutation", name: "mutation", status: "source_ready", metadata: { source_reading: true } };
  let files = [{ name: "law-a.md", modified: Date.now() / 1000 - 90 }];
  fixture.fetch.mockImplementation(async (url, options) => {
    if (options?.method === "POST") {
      files = [...files, { name: "stem-a.md", modified: Date.now() / 1000 }];
      return json({ task_id: null, status: "source_ready" });
    }
    return json({ files });
  });
  const { container } = render(<KbFilesTab kb={kb} />);
  expect(await screen.findByText("law-a.md")).toBeInTheDocument();
  expect(screen.getByText(/分钟前/)).toBeInTheDocument();
  fireEvent.click(screen.getByText("law-a.md").closest("button")!);
  expect(container.querySelector(".dt-kb-files")).toHaveAttribute("data-mobile-view", "preview");
  expect(screen.getByText("Preview: law-a.md")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Back to file list" }));
  expect(container.querySelector(".dt-kb-files")).toHaveAttribute("data-mobile-view", "files");
  await act(async () => { await uploadKnowledgeBaseFiles(kb.id!, [new File(["vector"], "stem-a.md")]); });
  expect(await screen.findByText("stem-a.md")).toBeInTheDocument();
  expect(screen.getByText("law-a.md")).toBeInTheDocument();
  expect(screen.getByText("No selected preview")).toBeInTheDocument();
  expect(screen.getByText(/刚刚/)).toBeInTheDocument();
  expect(knowledgeFileRevision(kb.id!)).toBeGreaterThan(0);
  expect(container.querySelector(".dt-kb-files")).toHaveAttribute("data-mobile-view", "files");
});

it("does not replace a refreshed file list with an older request that finishes late", async () => {
  let resolveOld!: (response: Response) => void;
  fixture.fetch.mockReturnValueOnce(new Promise<Response>(resolve => { resolveOld = resolve; }));
  fixture.fetch.mockResolvedValue(json({ files: [{ name: "new.md" }] }));
  const props = { kbName: "account:kb:late-list", selectedFile: null, onSelect: vi.fn(), collapsed: false, onToggleCollapsed: vi.fn() };
  const { rerender } = render(<KbDocumentList {...props} refreshKey={0} />);
  await waitFor(() => expect(fixture.fetch).toHaveBeenCalled());
  rerender(<KbDocumentList {...props} refreshKey={1} />);
  expect(await screen.findByText("new.md")).toBeInTheDocument();
  await act(async () => { resolveOld(json({ files: [{ name: "old.md" }] })); });
  expect(screen.getByText("new.md")).toBeInTheDocument();
  expect(screen.queryByText("old.md")).toBeNull();
});

it("never announces a failed upload as a file change and translates only provenance enums", async () => {
  const kbRef = "account:kb:failed-upload";
  const before = knowledgeFileRevision(kbRef);
  fixture.fetch.mockResolvedValue(json({ detail: "No write" }, 409));
  await expect(uploadKnowledgeBaseFiles(kbRef, [new File(["x"], "x.md")])).rejects.toThrow("No write");
  expect(knowledgeFileRevision(kbRef)).toBe(before);
  const translate = (key: string) => key === "Account library" ? "账户资源库" : "工作区资料库";
  expect(knowledgeProvenanceLabel("Account library", translate)).toBe("账户资源库");
  expect(knowledgeProvenanceLabel("Workspace library", translate)).toBe("工作区资料库");
  expect(knowledgeProvenanceLabel("My Account library notes", translate)).toBe("My Account library notes");
});
