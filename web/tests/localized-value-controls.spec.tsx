import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import KbIndexingRun from "@/components/knowledge/KbIndexingRun";
import { VoiceModelFields } from "@/components/settings/VoiceModelFields";
import en from "@/locales/en/app.json";
import zh from "@/locales/zh/app.json";
import { apiFetch } from "@/shared/api/client";

vi.mock("@/shared/api/client", () => ({ apiFetch: vi.fn() }));

it.each(["en", "zh"] as const)("shows localized examples and elapsed time in %s without changing the input value", async language => {
  const i18n = createInstance();
  await i18n.init({ lng: language, resources: { en: { app: en }, zh: { app: zh } },
    defaultNS: "app", keySeparator: false, interpolation: { escapeValue: false } });
  vi.mocked(apiFetch).mockResolvedValue(new Response(JSON.stringify({ run: {
    task_id: "example", state: "finished", phase: "complete", started_at: 100, finished_at: 112,
    last_activity_at: 112, last_progress_at: 112, recovery: "", documents: {},
  } })));
  const update = vi.fn();
  const { container } = render(<I18nextProvider i18n={i18n}>
    <VoiceModelFields service="stt" provider="volcengine_speech" model={{ id: "local", name: "Local", model: "local" }}
      update={update} disabled={false} />
    <KbIndexingRun kbName="Synthetic" />
  </I18nextProvider>);
  const id = "volc.bigasr.auc_turbo";
  const value = screen.getByPlaceholderText((language === "zh" ? "例如 " : "e.g. ") + id);
  fireEvent.change(value, { target: { value: id } });
  expect(update).toHaveBeenCalledExactlyOnceWith("resource_id", id);
  fireEvent.click(container.querySelector("summary")!);
  expect(await screen.findByText(language === "zh" ? /^运行时长: 12 秒/ : /^Runtime: 12 s/)).toBeVisible();
});
