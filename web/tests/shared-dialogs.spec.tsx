import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { expect, it, vi } from "vitest";
import Modal from "@/components/common/Modal";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

it("returns focus through two layers without resetting the original trigger", async () => {
  function Course() {
    const [source, setSource] = useState(false);
    const [practice, setPractice] = useState(false);
    return (
      <>
        <button onClick={() => setSource(true)}>Open handout</button>
        <Modal isOpen={source} suspended={practice} onClose={() => setSource(false)} title="Handout">
          <button onClick={() => setPractice(true)}>Practise this point</button>
        </Modal>
        <Modal isOpen={practice} onClose={() => setPractice(false)} title="Practice">
          <label>Answer <input /></label>
        </Modal>
      </>
    );
  }
  render(<Course />);
  const open = screen.getByRole("button", { name: "Open handout" });
  open.focus();
  fireEvent.click(open);
  const handout = screen.getByRole("dialog", { name: "Handout" });
  expect(within(handout).getByRole("button", { name: "Close" })).toHaveFocus();
  const start = screen.getByRole("button", { name: "Practise this point" });
  start.focus();
  fireEvent.click(start);
  const practice = screen.getByRole("dialog", { name: "Practice" });
  expect(within(practice).getByRole("button", { name: "Close" })).toHaveFocus();
  const answer = screen.getByRole("textbox", { name: "Answer" });
  answer.focus();
  fireEvent.keyDown(answer, { key: "Escape" });
  await waitFor(() => expect(start).toHaveFocus());
  fireEvent.keyDown(start, { key: "Escape" });
  await waitFor(() => expect(open).toHaveFocus());
});

it("contains focus while confirmation is pending and returns focus to retry", async () => {
  const cancel = vi.fn();
  const confirmation = (busy: boolean) => (
    <>
      <button>Background action</button>
      <ConfirmDialog
        open
        title="Remove course material?"
        confirmLabel="Remove material"
        busyLabel="Removing…"
        busy={busy}
        onCancel={cancel}
        onConfirm={() => undefined}
      />
    </>
  );
  const { rerender } = render(confirmation(false));
  const dialog = screen.getByRole("alertdialog");
  await waitFor(() => expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus());
  within(dialog).getByRole("button", { name: "Remove material" }).focus();
  rerender(confirmation(true));
  expect(dialog).toContainElement(document.activeElement as HTMLElement);
  fireEvent.keyDown(document.activeElement as HTMLElement, { key: "Tab" });
  expect(dialog).toContainElement(document.activeElement as HTMLElement);
  fireEvent.keyDown(document.activeElement as HTMLElement, { key: "Escape" });
  expect(cancel).not.toHaveBeenCalled();
  rerender(confirmation(false));
  expect(within(dialog).getByRole("button", { name: "Remove material" })).toHaveFocus();
});
