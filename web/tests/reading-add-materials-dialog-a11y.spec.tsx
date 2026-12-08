import fc from "fast-check";
import React, { useState } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AddMaterialsDialog } from "@/components/reading/library/AddMaterialsDialog";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock("@/components/watching/WatchingBrowser", () => ({
  WatchingBrowser: ({ onDismiss }: { onDismiss(): void }) => (
    <div>
      <button type="button" onClick={onDismiss}>
        Close Invidious browser
      </button>
      <button type="button">Invidious search</button>
    </div>
  ),
}));

vi.mock("@/lib/reading-api", () => ({
  uploadMaterial: vi.fn(),
}));

vi.mock("@/lib/reading-workspace-api", () => ({
  addReadingWorkspaceMaterial: vi.fn(),
  checkReadingDuplicates: vi.fn().mockResolvedValue([]),
  createReadingWorkspace: vi.fn(),
  importReadingUrls: vi.fn(),
  listReadingLibraryMaterials: vi.fn().mockResolvedValue({ materials: [] }),
  readingContentId: vi.fn(),
}));

function Harness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Open materials
      </button>
      {open && (
        <AddMaterialsDialog
          mode="create"
          onClose={() => setOpen(false)}
          onDone={vi.fn()}
        />
      )}
    </>
  );
}

async function openDialog(user: ReturnType<typeof userEvent.setup>) {
  const opener = screen.getByRole("button", { name: "Open materials" });
  opener.focus();
  await user.click(opener);
  const dialog = await screen.findByRole("dialog", { name: "New collection" });
  await waitFor(() =>
    expect(screen.getByPlaceholderText("Optional — taken from the first material")).toHaveFocus(),
  );
  return { opener, dialog };
}

describe("AddMaterialsDialog accessibility", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("labels the modal, traps Tab inside it, closes on Escape, and restores the opener", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const { opener, dialog } = await openDialog(user);

    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog).toHaveAttribute(
      "aria-labelledby",
      screen.getByText("New collection").id,
    );

    const close = screen.getByRole("button", { name: "Close" });
    const cancel = screen.getByRole("button", { name: "Cancel" });
    cancel.focus();
    await user.tab();
    expect(close).toHaveFocus();
    await user.tab({ shift: true });
    expect(cancel).toHaveFocus();

    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "New collection" })).toBeNull(),
    );
    expect(opener).toHaveFocus();
  });

  it("moves focus into the nested Invidious browser and unwinds one layer at a time", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const { opener, dialog } = await openDialog(user);

    const browse = screen.getByRole("button", { name: "Browse Invidious" });
    await user.click(browse);
    const nested = await screen.findByRole("dialog", { name: "Browse Invidious" });
    const nestedClose = await screen.findByRole("button", {
      name: "Close Invidious browser",
    });
    await waitFor(() => expect(nestedClose).toHaveFocus());
    expect(dialog).toHaveAttribute("inert");

    const nestedSearch = screen.getByRole("button", { name: "Invidious search" });
    nestedSearch.focus();
    await user.tab();
    expect(nestedClose).toHaveFocus();
    expect(nested.contains(document.activeElement)).toBe(true);

    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Browse Invidious" })).toBeNull(),
    );
    expect(screen.getByRole("dialog", { name: "New collection" })).toBeInTheDocument();
    await waitFor(() => expect(browse).toHaveFocus());

    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "New collection" })).toBeNull(),
    );
    expect(opener).toHaveFocus();
  });
});

it("P2-04 keeps generated forward/backward Tab sequences in the live materials dialog and restores the opener", async () => {
  await fc.assert(fc.asyncProperty(fc.array(fc.boolean(), { minLength: 1, maxLength: 12 }), async backward => {
    const user = userEvent.setup({ delay: null });
    const surface = render(<Harness />);
    try {
      const { dialog, opener } = await openDialog(user);
      for (const reverse of backward) {
        await user.tab({ shift: reverse });
        expect(dialog.contains(document.activeElement)).toBe(true);
      }
      await user.keyboard("{Escape}");
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(opener).toHaveFocus();
    } finally { surface.unmount(); }
  }), { numRuns: 14, seed: 204 });
});
