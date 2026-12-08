import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { CourseStudyPlan } from "@/features/learner-studio/CourseStudyPlan";
import type { StudyPlan } from "@/lib/study-plan-api";

const fixture = vi.hoisted(() => ({
  getStudyPlan: vi.fn(),
  confirmStudyPlan: vi.fn(),
}));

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
vi.mock("@/lib/study-plan-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/study-plan-api")>()),
  getStudyPlan: fixture.getStudyPlan,
  confirmStudyPlan: fixture.confirmStudyPlan,
}));

function plan(overrides: Partial<StudyPlan> = {}): StudyPlan {
  return {
    course_id: "course-1",
    course_name: "Algorithms",
    generated_at: "2026-11-08T10:00:00+08:00",
    plan_version: "v1",
    timezone: "Asia/Shanghai",
    exam: { unit_id: "u2", title: "Final exam", date: "2026-12-15", days: 37 },
    basis: { has_syllabus: true, has_weights: true, has_mastery: false },
    items: [
      {
        point_id: "kp_a",
        material_id: "cm_1",
        title: "Binary search depends on sorted input",
        page: 1,
        page_kind: "page",
        unit_id: "u1",
        unit_title: "Bounds",
        weight: 40,
        mastery: null,
        priority: 40,
        reason: "考纲权重 40%",
        diagnosis: "claimed",
        minutes: 25,
        due: "2026-11-09",
      },
      {
        point_id: "kp_b",
        material_id: "cm_1",
        title: "Each miss halves the range",
        page: 2,
        page_kind: "page",
        unit_id: null,
        unit_title: null,
        weight: null,
        mastery: null,
        priority: 0,
        reason: "无权重",
        diagnosis: "undiagnosed",
        minutes: 25,
        due: "2026-11-10",
      },
    ],
    notes: ["有 1 个知识点没有对应的考纲权重，排在最后"],
    ...overrides,
  };
}

beforeEach(() => {
  fixture.getStudyPlan.mockReset();
  fixture.confirmStudyPlan.mockReset();
  fixture.confirmStudyPlan.mockResolvedValue({
    board: { cards: [], colors: {}, session_links: [], revision: 1 },
    plan_version: "v1",
    created_card_ids: ["card-1", "card-2"],
    existing_card_ids: [],
  });
});

it("shows what each rank was computed from, not just an order", async () => {
  fixture.getStudyPlan.mockResolvedValue(plan());
  render(<CourseStudyPlan courseId="course-1" />);

  expect(await screen.findByText("Binary search depends on sorted input")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Export to calendar" })).toHaveAttribute("download", "study-plan.ics");
  expect(
    screen.getByText("Weight 40% — confirmed, but nothing has measured it yet."),
  ).toBeTruthy();
  expect(screen.getByText("No syllabus weight — diagnose it first.")).toBeTruthy();
  expect(screen.getByText("Final exam · Dec 15")).toBeTruthy();
  expect(fixture.getStudyPlan).toHaveBeenCalledWith("course-1", undefined, "");
});

it("creates nothing until the student confirms the plan in its original workspace and timezone", async () => {
  fixture.getStudyPlan.mockResolvedValue(plan());
  render(<CourseStudyPlan courseId="course-1" workspaceId="recovered-course" />);
  await screen.findByText("Binary search depends on sorted input");

  expect(fixture.confirmStudyPlan).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Add the first three to Today" }));

  await waitFor(() =>
    expect(fixture.confirmStudyPlan).toHaveBeenCalledWith("course-1", {
      expected_plan_version: "v1",
      limit: 3,
      tz: "Asia/Shanghai",
      workspace_id: "recovered-course",
    }),
  );
  expect(fixture.getStudyPlan).toHaveBeenCalledWith("course-1", undefined, "recovered-course");
  expect(await screen.findByText("2 tasks in Today")).toBeTruthy();
});

it("a second confirm reuses the same cards instead of duplicating them", async () => {
  fixture.getStudyPlan.mockResolvedValue(plan());
  fixture.confirmStudyPlan.mockResolvedValue({
    board: { cards: [], colors: {}, session_links: [], revision: 1 },
    plan_version: "v1",
    created_card_ids: [],
    existing_card_ids: ["card-1", "card-2"],
  });
  render(<CourseStudyPlan courseId="course-1" />);
  await screen.findByText("Binary search depends on sorted input");

  await userEvent.click(screen.getByRole("button", { name: "Add the first three to Today" }));

  expect(await screen.findByText("2 tasks in Today")).toBeTruthy();
});

it("refetches the plan when the course changed since it was read", async () => {
  const conflict = Object.assign(new Error("plan_changed"), { status: 409 });
  fixture.getStudyPlan
    .mockResolvedValueOnce(plan())
    .mockResolvedValueOnce(plan({ plan_version: "v2" }));
  fixture.confirmStudyPlan.mockRejectedValue(conflict);
  render(<CourseStudyPlan courseId="course-1" />);
  await screen.findByText("Binary search depends on sorted input");

  await userEvent.click(screen.getByRole("button", { name: "Add the first three to Today" }));

  await waitFor(() => expect(fixture.getStudyPlan).toHaveBeenCalledTimes(2));
  expect(await screen.findByText("The plan changed. Review the new one.")).toBeTruthy();
  expect(fixture.confirmStudyPlan).toHaveBeenCalledTimes(1);
});

it("keeps the plan readable when the task board refuses a write", async () => {
  fixture.getStudyPlan.mockResolvedValue(plan());
  fixture.confirmStudyPlan.mockRejectedValue(new Error("offline"));
  render(<CourseStudyPlan courseId="course-1" />);
  await screen.findByText("Binary search depends on sorted input");

  await userEvent.click(screen.getByRole("button", { name: "Add the first three to Today" }));

  expect(await screen.findByRole("alert")).toBeTruthy();
});

it("says why there is nothing to plan instead of inventing items", async () => {
  fixture.getStudyPlan.mockResolvedValue(
    plan({ items: [], exam: null, notes: ["还没有可读的课件"] }),
  );
  render(<CourseStudyPlan courseId="course-1" />);

  expect(await screen.findByText("还没有可读的课件")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Add the first three to Today" })).toBeNull();
});
