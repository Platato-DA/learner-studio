import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { CourseFollowUpChips } from "@/features/chat/components/CourseFollowUpChips";

const api = vi.hoisted(() => ({ listCourseMaterials: vi.fn() }));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, unknown>) =>
      Object.entries(values ?? {}).reduce(
        (text, [name, value]) => text.replaceAll(`{{${name}}}`, String(value)),
        key,
      ),
    i18n: { language: "en", resolvedLanguage: "en" },
  }),
}));

vi.mock("@/lib/course-materials-api", () => api);

// The card's job is to hand a point to practice; grading belongs to that
// surface's own spec, so it is stubbed at the import boundary.
vi.mock("@/features/learner-studio/CoursePractice", () => ({
  CoursePractice: ({ courseId, pointId }: { courseId: string; pointId: string }) => (
    <div data-testid="practice-card">{`${courseId}:${pointId}`}</div>
  ),
}));

it("stays hidden when the conversation is not bound to a course", () => {
  const onPrefill = vi.fn();

  const { container } = render(
    <CourseFollowUpChips courseId="" isStreaming={false} onPrefill={onPrefill} />,
  );

  expect(container).toBeEmptyDOMElement();
  expect(screen.queryByRole("button")).toBeNull();
});

it("stays hidden while a reply is streaming", () => {
  const onPrefill = vi.fn();

  const { container } = render(
    <CourseFollowUpChips courseId="course-1" isStreaming onPrefill={onPrefill} />,
  );

  expect(container).toBeEmptyDOMElement();
});

it("offers the three follow-ups and only pre-fills the composer", async () => {
  const user = userEvent.setup();
  const onPrefill = vi.fn();

  render(<CourseFollowUpChips courseId="course-1" isStreaming={false} onPrefill={onPrefill} />);

  expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual([
    "Explain it another way",
    "Give an example",
    "Test me",
  ]);

  await user.click(screen.getByRole("button", { name: "Explain it another way" }));

  // One call, carrying the question: nothing here can send it.
  expect(onPrefill).toHaveBeenCalledTimes(1);
  expect(onPrefill).toHaveBeenCalledWith("Explain this another way.");
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button", { name: /send/i })).toBeNull();

  await user.click(screen.getByRole("button", { name: "Give an example" }));

  expect(onPrefill).toHaveBeenCalledTimes(2);
  expect(onPrefill).toHaveBeenNthCalledWith(2, "Give me an example of this.");
});

it("opens the practice card from 'Test me' instead of writing to the composer", async () => {
  const user = userEvent.setup();
  const onPrefill = vi.fn();
  api.listCourseMaterials.mockResolvedValue({
    materials: [
      {
        id: "cm_1",
        filename: "lecture-03.pdf",
        page_kind: "page",
        knowledge_points: [
          {
            id: "kp_1",
            title: "Confidence intervals",
            summary: "",
            page: 12,
            status: "confirmed",
            evidence: [],
            syllabus_matches: [],
            chapter_id: "",
            confirmed_at: 0,
            terms: [],
          },
          {
            id: "kp_old",
            title: "A point from an older version",
            summary: "",
            page: 4,
            status: "stale",
            evidence: [],
            syllabus_matches: [],
            chapter_id: "",
            confirmed_at: 0,
            terms: [],
          },
        ],
      },
    ],
    capability: { formats: [], max_pages: 0, ocr: false },
  });

  render(<CourseFollowUpChips courseId="course-1" isStreaming={false} onPrefill={onPrefill} />);

  await user.click(screen.getByRole("button", { name: "Test me" }));

  const dialog = await screen.findByRole("dialog");
  expect(onPrefill).not.toHaveBeenCalled();
  const point = await within(dialog).findByRole("button", { name: /Confidence intervals/ });
  // A point the file has moved past is not offered: its card could not grade.
  expect(
    within(dialog).queryByRole("button", { name: /older version/ }),
  ).not.toBeInTheDocument();

  await user.click(point);
  expect(await screen.findByTestId("practice-card")).toHaveTextContent("course-1:kp_1");

  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
