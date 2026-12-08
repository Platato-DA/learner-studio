import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import Geogebra from "@/components/Geogebra";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

afterEach(() => {
  delete window.GGBApplet;
  vi.restoreAllMocks();
});

it("loads the external applet only after keyboard activation and focuses the loaded result", async () => {
  const append = vi.spyOn(document.head, "appendChild").mockImplementation(node => node);
  const user = userEvent.setup();
  const { rerender } = render(<Geogebra title="Parabola" script={"# Heading\nf(x)=x^2"} />);
  const action = screen.getByRole("button", { name: "Load GeoGebra from geogebra.org" });
  expect(append).not.toHaveBeenCalled();
  expect(screen.queryByRole("region", { name: "Parabola" })).toBeNull();
  await user.tab();
  expect(action).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(append).toHaveBeenCalledTimes(1);
  expect(action).toHaveAttribute("aria-disabled", "true");
  const script = append.mock.calls[0][0] as HTMLScriptElement;
  expect(script.src).toBe("https://www.geogebra.org/apps/deployggb.js");

  const evalCommand = vi.fn(() => true);
  window.GGBApplet = class {
    constructor(private readonly params: Record<string, unknown>) {}
    inject() {
      const loaded = this.params.appletOnLoad as (api: { evalCommand: typeof evalCommand }) => void;
      loaded({ evalCommand });
    }
  };
  await act(async () => { script.dispatchEvent(new Event("load")); });
  expect(evalCommand).toHaveBeenCalledExactlyOnceWith("f(x)=x^2");
  expect(screen.getByRole("region", { name: "Parabola" })).toHaveFocus();

  rerender(<Geogebra title="Line" script="f(x)=x" />);
  expect(screen.getByRole("button", { name: "Load GeoGebra from geogebra.org" })).toBeInTheDocument();
  expect(evalCommand).toHaveBeenCalledTimes(1);
});
