import { act, render, within } from "@testing-library/react";
import fc from "fast-check";
import type { ComponentProps } from "react";
import { expect, it, vi } from "vitest";

import StudyPageWorkspace from "@/features/learner-studio/StudyPageWorkspace";
import { studySections, type StudyPage, type StudySection } from "@/lib/studio-study-api";

const fixture = vi.hoisted(() => ({
  query: new URLSearchParams(), language: "en", open: vi.fn(), generate: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useSearchParams: () => fixture.query, useRouter: () => ({ replace: vi.fn() }) }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ i18n: { language: fixture.language }, t: (key: string) => key }) }));
vi.mock("@/lib/studio-study-api", async original => ({
  ...await original<typeof import("@/lib/studio-study-api")>(),
  getStudyPage: fixture.open, generateStudyPageSection: fixture.generate,
}));
const word = fc.stringMatching(/^[a-z0-9_-]{1,10}$/);
const causeCodes = ["study_block_invalid_response", "study_block_unverified", "study_block_model_unconfigured", "study_block_timeout", "study_block_source_required"] as const;
const selectedCause = fc.constantFrom(...causeCodes);

it("P2-14 gives each of five failed study sections a readable cause and a usable recovery action in either language", async () => {
  await fc.assert(fc.asyncProperty(word, word, fc.shuffledSubarray([...causeCodes], { minLength: 5, maxLength: 5 }), fc.boolean(), selectedCause, async (course, workspace, errors, retryable, recurring) => {
    const build = (section: StudySection, index: number): StudyPage["blocks"][StudySection] => {
      const error = section === "recall" && retryable ? recurring : errors[index];
      return { status: "failed", attempt: index + 1, error, error_detail: {
        code: error, retryable: error !== "study_block_unverified" || retryable,
      } };
    };
    const blocks = Object.fromEntries(studySections.map((section, index) => [section, build(section, index)])) as StudyPage["blocks"];
    const page: StudyPage = {
      id: "lesson-" + course, revision: 1, session_id: "chat-" + course, course_id: course,
      title: "Lesson " + course, source: { kind: "course" }, knowledge_basis: "grounded", estimated_model_calls: 4, blocks,
    };
    fixture.query = new URLSearchParams({ lesson: page.id, course, dt_workspace: workspace });
    fixture.open.mockResolvedValue(page);
    for (const language of ["en", "zh"]) {
      fixture.language = language;
      const surface = render(<StudyPageWorkspace />);
      try {
        await act(async () => { await Promise.resolve(); });
        const alerts = within(surface.container).getAllByRole("alert");
        expect(alerts).toHaveLength(5);
        for (const [index, alert] of alerts.entries()) {
          const block = blocks[studySections[index]];
          const message = alert.querySelector("p")!.textContent!;
          expect(message).not.toMatch(/study_block_|invalid_response|^unverified$/i);
          expect(message, block.error!).not.toMatch(/^This section failed\.|^本块生成失败/);
          expect(message).toMatch(language === "en" ? /[a-z]{4}/i : /[\u4e00-\u9fff]{2}/);
          const card = within(alert.closest("article")!);
          const needsSource = block.error === "study_block_source_required" || (block.error === "study_block_unverified" && !retryable);
          if (needsSource) {
            const destination = new URL((card.getByRole("link", { name: language === "en" ? "Return and choose again" : "返回学习空间重新选择" }) as HTMLAnchorElement).href);
            expect([destination.pathname, destination.searchParams.get("dt_workspace")]).toEqual(["/courses/" + course, workspace]);
          } else {
            expect(card.getByRole("button", { name: language === "en" ? "Retry" : "重试" })).toBeEnabled();
          }
          if (block.error === "study_block_model_unconfigured") {
            expect(card.getByRole("button", { name: language === "en" ? "Connect learning assistant" : "连接学习助手" })).toBeEnabled();
            expect(card.queryByRole("link")).toBeNull();
          } else if (block.error === "study_block_invalid_response") {
            const settings = new URL((card.getByRole("link", { name: language === "en" ? "Check or change model" : "检查或更换模型" }) as HTMLAnchorElement).href);
            expect([settings.pathname, settings.searchParams.get("dt_workspace")]).toEqual(["/settings/llm", workspace]);
          }
        }
        expect(fixture.generate).not.toHaveBeenCalled();
      } finally { surface.unmount(); }
    }
  }), { numRuns: 18 });
});
