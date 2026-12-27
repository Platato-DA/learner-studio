// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useTranslation } from "react-i18next";
import { expect, it, vi } from "vitest";
import { L1View } from "@/components/memory/MemorySection";
import { StudyTags } from "@/components/manual-study/StudyLinks";
import { I18nClientBridge } from "@/i18n/I18nClientBridge";

const shell = vi.hoisted(() => ({ language: "zh", languageReady: false }));
vi.mock("@/context/AppShellContext", () => ({ useAppShell: () => shell }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/memory/l1",
  useSearchParams: () => new URLSearchParams("surface=quiz"),
}));
vi.mock("@/lib/api", () => ({
  apiUrl: (path: string) => path,
  apiFetch: async (path: string) => ({
    json: async () => path.endsWith("/changes") ? { changes: [] } : {
      surface: "quiz", pending_changes: [],
      entities: [{ id: "session-1:q", label: "Practice", content: "Gravity", metadata: { session_id: "session-1" } }],
    },
  }),
}));

it("updates the document metadata and a legacy tag field through startup and language switches", async () => {
  const page = () => <I18nClientBridge>
    <StudyTags tags={["错题", "Algebra"]} text="错题， Algebra, " onChange={vi.fn()} />
  </I18nClientBridge>;
  shell.languageReady = false;
  const view = render(page());
  expect(document.title).toBe("learner studio");
  shell.languageReady = true;
  for (const language of ["en", "zh", "en"]) {
    shell.language = language;
    view.rerender(page());
    await waitFor(() => expect(document.documentElement.lang).toBe(language));
    expect(document.head.querySelectorAll("title")).toHaveLength(1);
    const descriptions = document.head.querySelectorAll<HTMLMetaElement>('meta[name="description"]');
    expect(descriptions).toHaveLength(1);
    expect(document.title).toBe(language === "en" ? "learner studio · Learning workbench" : "learner studio · 学习工作台");
    expect(descriptions[0].content).toContain(language === "en" ? "exams" : "准备考试");
    if (language === "en") expect(descriptions[0].content).not.toMatch(/\p{Script=Han}/u);
    expect(await screen.findByRole("textbox")).toHaveValue(language === "en" ? "Mistakes， Algebra, " : "错题， Algebra, ");
  }
});

function QuizSnapshot() {
  const { t } = useTranslation();
  return <L1View surface="quiz" onSurfaceChange={vi.fn()} focusRef={null}
    onClearFocus={vi.fn()} onToast={vi.fn()} t={t} compact />;
}

it("translates the quiz surface inside the accessible and visible memory link hints", async () => {
  shell.language = "en";
  shell.languageReady = true;
  render(<I18nClientBridge><QuizSnapshot /></I18nClientBridge>);
  const link = await screen.findByRole("link", { name: /Practice/ });
  expect(link).toHaveAttribute("href", "/chat/session-1");
  expect(link).toHaveAccessibleDescription("Open in Question bank");
  fireEvent.pointerEnter(link.parentElement!, { pointerType: "mouse" });
  await waitFor(() => expect(document.body.querySelector('[role="tooltip"].fixed')).toHaveTextContent("Open in Question bank"));
});
