import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import MemoryRunPanel from "@/components/memory/MemoryRunPanel";
import { apiFetch } from "@/lib/api";

const run = vi.hoisted(() => ({
  run: null, events: [], status: "idle", error: "", isRunning: false,
  start: vi.fn(), cancel: vi.fn(), undo: vi.fn(), clear: vi.fn(),
}));

vi.mock("@/components/memory/useMemoryRun", () => ({ useMemoryRun: () => run }));
vi.mock("@/shared/ui/Tooltip", () => ({ default: ({ children }: { children: ReactNode }) => children }));
vi.mock("@/lib/api", () => ({ apiFetch: vi.fn(), apiUrl: (path: string) => path }));
vi.mock("@/lib/llm-options", () => ({ listLLMOptions: async () => ({ options: [], active: null }) }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    i18n: { language: "en" },
    t: (key: string, interpolations?: { msg: string }) => key.replace("{{msg}}", interpolations?.msg ?? ""),
  }),
}));

const resetLabel = "Reset memory (delete md + seen-id state)";
const resetAttempt = vi.fn<() => Promise<Response>>();

beforeEach(() => {
  resetAttempt.mockReset();
  vi.mocked(apiFetch).mockImplementation(async (path) => {
    if (String(path).endsWith("/reset")) return resetAttempt();
    return Response.json({
      update: { l2_budget: 10, l3_budget: 10 },
      audit: { l2_budget: 10, l3_budget: 10 },
      dedup: { iterations: 1, auto_after_update: false },
    });
  });
});

it("cancels safely, admits one reset at a time, and keeps failures available to retry", async () => {
  let finishRequest!: (response: Response) => void;
  resetAttempt
    .mockImplementationOnce(() => new Promise((resolve) => { finishRequest = resolve; }))
    .mockResolvedValueOnce(Response.json({ reset: true }));
  const updated = vi.fn();
  render(<MemoryRunPanel layer="L2" docKey="chat" onDocUpdated={updated} />);

  const resetButton = screen.getByRole("button", { name: resetLabel });
  fireEvent.click(resetButton);
  fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
  expect(resetAttempt).not.toHaveBeenCalled();

  fireEvent.click(resetButton);
  const dialog = screen.getByRole("alertdialog");
  const confirm = within(dialog).getByRole("button", { name: "Reset" });
  act(() => {
    confirm.click();
    confirm.click();
  });
  expect(resetAttempt).toHaveBeenCalledTimes(1);
  expect(within(dialog).getByRole("button", { name: "Resetting…" })).toBeDisabled();
  expect(within(dialog).getByRole("button", { name: "Cancel" })).toBeDisabled();

  await act(async () => finishRequest(new Response("Storage unavailable", { status: 503 })));
  expect(within(dialog).getByRole("alert")).toHaveTextContent("Reset failed: Storage unavailable");
  expect(run.clear).not.toHaveBeenCalled();

  fireEvent.click(within(dialog).getByRole("button", { name: "Reset" }));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
  expect(resetAttempt).toHaveBeenCalledTimes(2);
  expect(apiFetch).toHaveBeenCalledWith("/api/memory/doc/L2/chat/reset", { method: "POST" });
  expect(run.clear).toHaveBeenCalledTimes(1);
  expect(updated).toHaveBeenCalledTimes(1);
});

it("closes a stale confirmation and leaves the newly selected document alone", async () => {
  let finishRequest!: (response: Response) => void;
  resetAttempt.mockImplementationOnce(() => new Promise((resolve) => { finishRequest = resolve; }));
  const updated = vi.fn();
  const view = render(<MemoryRunPanel layer="L2" docKey="chat" onDocUpdated={updated} />);

  fireEvent.click(screen.getByRole("button", { name: resetLabel }));
  fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Reset" }));
  view.rerender(<MemoryRunPanel layer="L2" docKey="book" onDocUpdated={updated} />);
  expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();

  await act(async () => finishRequest(Response.json({ reset: true })));
  expect(apiFetch).toHaveBeenCalledWith("/api/memory/doc/L2/chat/reset", { method: "POST" });
  expect(apiFetch).not.toHaveBeenCalledWith("/api/memory/doc/L2/book/reset", expect.anything());
  expect(run.clear).not.toHaveBeenCalled();
  expect(updated).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: resetLabel })).toBeEnabled();
});
