import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import StudioAssistant from "@/features/learner-studio/StudioAssistant";

const save = vi.hoisted(() => vi.fn());
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key, i18n: { language: "en" } }) }));
vi.mock("@/lib/profile-api", () => ({ setOwnExplanationStyle: save }));

beforeEach(() => {
  save.mockReset().mockResolvedValue({});
});

function proposal() {
  render(<StudioAssistant />);
  fireEvent.click(screen.getByRole("button", { name: "Start explanations with an example" }));
  return within(screen.getByRole("alertdialog", { name: "Proposed explanation preference" }));
}

it("leaves the preference unchanged when the learner cancels", () => {
  const modal = proposal();
  expect(modal.getByText("Start with a short example, then explain the concept.")).toBeVisible();
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(modal.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(save).not.toHaveBeenCalled();
});

it("keeps confirmation explicit and sends one write on a repeated click", async () => {
  const modal = proposal();
  const confirm = modal.getByRole("button", { name: "Confirm and save preference" });
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  expect(save).toHaveBeenCalledExactlyOnceWith("Start with a short example, then explain the concept.");
  expect(await screen.findByText("Saved to your learner profile.")).toBeVisible();
});
