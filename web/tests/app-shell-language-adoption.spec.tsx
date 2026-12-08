// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { AppShellProvider, useAppShell } from "@/context/AppShellContext";
import {
  LANGUAGE_STORAGE_KEY,
  RESPONSE_LANGUAGE_STORAGE_KEY,
} from "@/context/app-shell-storage";
import { apiFetch } from "@/lib/api";
import { THEME_STORAGE_KEY } from "@/lib/theme";
import { updateRecoveryPrincipal } from "@/lib/recovery-principal";

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(),
  apiUrl: (path: string) => path,
}));

function LanguageProbe() {
  const { language, languageReady } = useAppShell();
  return <output data-testid="language" data-ready={languageReady}>{language}</output>;
}

function ThemeProbe() {
  const { theme, setTheme } = useAppShell();
  return <>
    <output data-testid="theme">{theme}</output>
    <button type="button" onClick={() => setTheme("light")}>Choose Cream</button>
  </>;
}

beforeEach(() => {
  localStorage.clear();
  vi.mocked(apiFetch).mockReset();
  vi.mocked(apiFetch).mockResolvedValue({
    ok: true,
    json: async () => ({ language: "zh", response_language: "fr" }),
  } as Response);
});

afterEach(() => {
  cleanup();
  updateRecoveryPrincipal(null);
});

it("adopts Chinese UI and French output preferences from the server on a new browser", async () => {
  render(<AppShellProvider><LanguageProbe /></AppShellProvider>);

  await waitFor(() => {
    expect(screen.getByTestId("language")).toHaveTextContent("zh");
    expect(screen.getByTestId("language")).toHaveAttribute("data-ready", "true");
  });
  expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe("zh");
  expect(localStorage.getItem(RESPONSE_LANGUAGE_STORAGE_KEY)).toBe("fr");
});

it("keeps a browser's Chinese UI choice while adopting its missing output preference", async () => {
  localStorage.setItem(LANGUAGE_STORAGE_KEY, "zh");
  vi.mocked(apiFetch).mockResolvedValue({
    ok: true,
    json: async () => ({ language: "en", response_language: "uk" }),
  } as Response);
  render(<AppShellProvider><LanguageProbe /></AppShellProvider>);

  await waitFor(() => {
    expect(screen.getByTestId("language")).toHaveTextContent("zh");
    expect(screen.getByTestId("language")).toHaveAttribute("data-ready", "true");
  });
  expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe("zh");
  expect(localStorage.getItem(RESPONSE_LANGUAGE_STORAGE_KEY)).toBe("uk");
});


it("shows Chinese immediately while a new browser waits for saved settings", async () => {
  let resolve!: (response: Response) => void;
  vi.mocked(apiFetch).mockReturnValue(new Promise<Response>((done) => { resolve = done; }));
  render(<AppShellProvider><LanguageProbe /></AppShellProvider>);
  expect(screen.getByTestId("language")).toHaveTextContent("zh");
  expect(screen.getByTestId("language")).toHaveAttribute("data-ready", "true");
  expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBeNull();
  await act(async () => resolve({ ok: true, json: async () => ({ language: "en" }) } as Response));
  expect(screen.getByTestId("language")).toHaveTextContent("en");
});

it("shows a saved interface choice without waiting for a missing response-language request", async () => {
  localStorage.setItem(LANGUAGE_STORAGE_KEY, "zh");
  vi.mocked(apiFetch).mockReturnValue(new Promise<Response>(() => {}));
  render(<AppShellProvider><LanguageProbe /></AppShellProvider>);
  expect(screen.getByTestId("language")).toHaveTextContent("zh");
  expect(screen.getByTestId("language")).toHaveAttribute("data-ready", "true");
});

it("does not overwrite a browser choice made while the settings request was pending", async () => {
  let resolve!: (response: Response) => void;
  vi.mocked(apiFetch).mockReturnValue(new Promise<Response>((done) => { resolve = done; }));
  function ChooseLanguage() {
    const { setLanguage } = useAppShell();
    return <button onClick={() => setLanguage("zh")}>choose Chinese</button>;
  }
  render(<AppShellProvider><LanguageProbe /><ChooseLanguage /></AppShellProvider>);
  await act(async () => screen.getByRole("button").click());
  await act(async () => resolve({ ok: true, json: async () => ({ language: "en" }) } as Response));
  expect(screen.getByTestId("language")).toHaveTextContent("zh");
  expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe("zh");
});

it("does not write stale settings after the provider has unmounted", async () => {
  let resolve!: (response: Response) => void;
  vi.mocked(apiFetch).mockReturnValue(new Promise<Response>((done) => { resolve = done; }));
  const view = render(<AppShellProvider><LanguageProbe /></AppShellProvider>);
  view.unmount();
  await act(async () => resolve({ ok: true, json: async () => ({ language: "en" }) } as Response));
  expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBeNull();
});

it("adopts the account theme when the browser has no choice, even with both languages saved", async () => {
  localStorage.setItem(LANGUAGE_STORAGE_KEY, "en");
  localStorage.setItem(RESPONSE_LANGUAGE_STORAGE_KEY, "en");
  vi.mocked(apiFetch).mockResolvedValue({
    ok: true,
    json: async () => ({ theme: "glass" }),
  } as Response);
  render(<AppShellProvider><ThemeProbe /></AppShellProvider>);

  await waitFor(() => expect(screen.getByTestId("theme")).toHaveTextContent("glass"));
  expect(localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();
  expect(document.documentElement).toHaveClass("dark", "theme-glass");
});

it("loads the signed-in account theme after painting a pre-session default", async () => {
  vi.mocked(apiFetch).mockResolvedValueOnce({
    ok: true,
    json: async () => ({ theme: "dark" }),
  } as Response).mockResolvedValueOnce({
    ok: true,
    json: async () => ({ theme: "glass" }),
  } as Response);
  render(<AppShellProvider><ThemeProbe /></AppShellProvider>);
  await waitFor(() => expect(screen.getByTestId("theme")).toHaveTextContent("dark"));
  act(() => updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: "learner" }));
  await waitFor(() => expect(screen.getByTestId("theme")).toHaveTextContent("glass"));
  expect(localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();
});

it("keeps the browser theme chosen while the account preference is loading", async () => {
  let resolve!: (response: Response) => void;
  vi.mocked(apiFetch).mockReturnValue(new Promise<Response>((done) => { resolve = done; }));
  render(<AppShellProvider><ThemeProbe /></AppShellProvider>);
  await act(async () => screen.getByRole("button", { name: "Choose Cream" }).click());
  await act(async () => resolve({ ok: true, json: async () => ({ theme: "glass" }) } as Response));

  expect(screen.getByTestId("theme")).toHaveTextContent("light");
  expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");
  expect(document.documentElement).not.toHaveClass("theme-glass");
});
