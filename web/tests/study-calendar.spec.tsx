import type { ComponentProps } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import fc from "fast-check";

import StudyCalendar from "@/features/learner-studio/StudyCalendar";
import type { StudyCourse } from "@/lib/courses-api";
import type { PlanItem, StudyPlan } from "@/lib/study-plan-api";
import type { TaskBoard, TaskCard } from "@/lib/task-board-api";

const mocks = vi.hoisted(() => ({
  getStudyActivity: vi.fn(),
  getStudyPlan: vi.fn(),
  confirmStudyPlan: vi.fn(),
  updateTaskCard: vi.fn(),
  refreshTaskBoard: vi.fn(),
  courses: [] as StudyCourse[],
  board: null as TaskBoard | null,
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("dt_workspace=workspace-a&course=logic"),
}));
vi.mock("next/link", () => ({
  default: (props: ComponentProps<"a">) => <a {...props} />,
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ i18n: { language: "en" } }),
}));
vi.mock("@/features/learner-studio/shared", () => ({
  primaryClass: "",
  secondaryClass: "",
  useAccountEpoch: () => 1,
  useStudioCourses: () => ({ courses: mocks.courses, loading: false, error: false, retry: vi.fn() }),
}));
vi.mock("@/lib/study-reflection-api", () => ({ getStudyActivity: mocks.getStudyActivity }));
vi.mock("@/lib/study-plan-api", async (original) => ({
  ...await original<typeof import("@/lib/study-plan-api")>(),
  getStudyPlan: mocks.getStudyPlan,
  confirmStudyPlan: mocks.confirmStudyPlan,
}));
vi.mock("@/lib/task-board-api", () => ({ updateTaskCard: mocks.updateTaskCard }));
vi.mock("@/lib/task-board-store", () => ({
  useTaskBoard: () => ({ board: mocks.board, error: false }),
  refreshTaskBoard: mocks.refreshTaskBoard,
}));

const course: StudyCourse = {
  id: "logic", name: "Logic", description: "", color: "", created_at: 0, updated_at: 0,
  default_capability: "", default_persona: "", agent_notes: "", instructions: "", resources: [],
  status: "active", archived_at: 0,
  syllabus: [
    { id: "exam-1", title: "Proofs exam", position: 1, topics: [], covered: false, exam_date: "2026-11-20" },
    { id: "exam-2", title: "Reasoning exam", position: 2, topics: [], covered: false, exam_date: "2026-11-25" },
  ],
};
const item: PlanItem = {
  point_id: "point-a", material_id: "notes-a", title: "Contrapositive",
  page: 2, page_kind: "page", unit_id: "exam-1", unit_title: null,
  weight: null, mastery: null, priority: 0, reason: "", diagnosis: "undiagnosed", minutes: 25, due: "2026-11-17",
};
const plan: StudyPlan = {
  course_id: "logic", course_name: "Logic", generated_at: "2026-11-15T10:00:00-05:00", plan_version: "preview-v1",
  timezone: "America/New_York", exam: { unit_id: "exam-1", title: "Proofs exam", date: "2026-11-20", days: 5 },
  basis: { has_syllabus: true, has_weights: false, has_mastery: false }, items: [item], notes: [],
};
const task: TaskCard = {
  id: "task-a", title: "Revise proofs", note: "", status: "todo", archived: false,
  created_at: "2026-11-15T10:00:00Z", updated_at: "v1",
  workspace_id: "workspace-a", course_id: "logic", due_at: "2026-11-17",
};

async function renderCalendar() {
  await act(async () => { render(<StudyCalendar />); });
}

async function click(name: string) {
  await act(async () => { fireEvent.click(screen.getByRole("button", { name })); });
}

describe("study calendar", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 10, 15, 12));
    mocks.courses = [course];
    mocks.board = {
      cards: [
        task,
        { ...task, id: "outside", title: "Another workspace’s task", workspace_id: "workspace-b", due_at: "2026-11-16" },
        { ...task, id: "skipped", title: "Skipped task", skipped: true, due_at: "2026-11-16" },
      ],
      colors: { todo: "", doing: "", done: "" }, revision: 1, session_links: [],
    };
    vi.clearAllMocks();
    mocks.getStudyActivity.mockImplementation((start: string) => Promise.resolve({
      activity_dates: start === "2026-11-01" ? ["2026-11-12"] : [],
    }));
    mocks.getStudyPlan.mockResolvedValue(plan);
    mocks.confirmStudyPlan.mockResolvedValue({
      created_card_ids: ["new"], existing_card_ids: ["already-recorded"], updated_card_ids: [],
      board: { cards: [], colors: { todo: "", doing: "", done: "" }, revision: 2, session_links: [] },
    });
  });

  afterEach(() => vi.useRealTimers());

  it("opens the earliest affected calendar day for generated confirmation receipts", async () => {
    const itemReceipt = fc.record({
      daysAhead: fc.integer({ min: 0, max: 800 }),
      state: fc.constantFrom("new", "changed", "existing"),
    });
    await fc.assert(fc.asyncProperty(fc.array(itemReceipt, { minLength: 1, maxLength: 5 }), async entries => {
      const cards = entries.map((entry, index) => ({
        ...task, id: "confirmed-" + index,
        due_at: new Date(Date.UTC(2026, 10, 15 + entry.daysAhead)).toISOString().slice(0, 10),
      }));
      const idsFor = (state: string) => cards.filter((_, i) => entries[i].state === state).map(card => card.id);
      const confirmed = { ...mocks.board!, cards, revision: 5 };
      mocks.confirmStudyPlan.mockImplementation(async () => {
        mocks.board = confirmed;
        return { board: confirmed, created_card_ids: idsFor("new"), updated_card_ids: idsFor("changed"),
          existing_card_ids: [...idsFor("changed"), ...idsFor("existing")] };
      });
      const rendered = render(<StudyCalendar />);
      try {
        await screen.findByLabelText("Proposed date for Contrapositive");
        await click("Confirm schedule");
        const active = entries.filter(entry => entry.state !== "existing");
        const earliest = Math.min(...(active.length ? active : entries).map(entry => entry.daysAhead));
        const day = new Date(2026, 10, 15 + earliest, 12);
        const month = day.toLocaleString("en-US", { month: "long", year: "numeric" });
        const label = day.toLocaleString("en-US", { month: "long", day: "numeric", year: "numeric" });
        expect(await screen.findByRole("heading", { level: 1, name: month })).toBeVisible();
        expect(screen.getByRole("button", { name: new RegExp(label + ",") })).toHaveAttribute("aria-pressed", "true");
      } finally {
        rendered.unmount();
      }
    }), { numRuns: 18 });
  });

  it("exports a manually scheduled task after a fresh visit even without a proposal", async () => {
    mocks.getStudyPlan.mockResolvedValue({ ...plan, items: [] });
    await renderCalendar();
    expect(await screen.findByText(/No course points are ready to schedule/)).toBeVisible();
    const link = screen.getByRole("link", { name: "Export .ics" });
    expect(link).toHaveAttribute("download", "study-plan.ics");
    const href = new URL(link.getAttribute("href")!, "http://calendar.local");
    expect(href.pathname).toBe("/api/learner/study-plan/logic/calendar.ics");
    expect(href.searchParams.get("dt_workspace")).toBe("workspace-a");
    expect(mocks.confirmStudyPlan).not.toHaveBeenCalled();
  });

  it("hides export for a proposal with only other-course, closed or unscheduled cards", async () => {
    mocks.board = { ...mocks.board!, cards: [
      { ...task, course_id: "another" }, { ...task, id: "closed", status: "done" },
      { ...task, id: "waiting", due_at: null },
    ] };
    await renderCalendar();
    expect(await screen.findByLabelText("Proposed date for Contrapositive")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Export .ics" })).toBeNull();
  });

  it("shows actual dates, all syllabus exams and only this workspace’s open tasks", async () => {
    await renderCalendar();
    expect(await screen.findByRole("button", { name: /November 12, 2026, study recorded/i })).toBeVisible();
    expect(screen.getByRole("link", { name: "Start studying" })).toHaveAttribute(
      "href", "/studio/study?course=logic&task=task-a&dt_workspace=workspace-a",
    );
    expect(screen.queryByText("Another workspace’s task")).not.toBeInTheDocument();
    expect(screen.queryByText("Skipped task")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /November 20, 2026, 1 exam or deadline/i }));
    expect(screen.getByText("Proofs exam · Logic · Exam")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: /November 25, 2026, 1 exam or deadline/i }));
    expect(screen.getByText("Reasoning exam · Logic · Exam")).toBeVisible();
    await click("Next month");
    expect(screen.getByRole("heading", { level: 1, name: "December 2026" })).toBeVisible();
    await waitFor(() => expect(mocks.getStudyActivity).toHaveBeenCalledWith(
      "2026-12-01", "2026-12-31", expect.any(AbortSignal), "workspace-a",
    ));
    await click("Today");
    expect(screen.getByRole("heading", { level: 1, name: "November 2026" })).toBeVisible();
  });

  it("uses an accessible date picker, writes only the explicitly confirmed version and jumps to the earliest card", async () => {
    const confirmedBoard = {
      cards: [
        { ...task, id: "new", due_at: "2026-12-02T15:59:59+00:00" },
        { ...task, id: "already-recorded", due_at: "2026-12-03T15:59:59+00:00" },
      ],
      colors: { todo: "", doing: "", done: "" }, revision: 2, session_links: [],
    };
    mocks.confirmStudyPlan.mockImplementation(() => {
      mocks.board = confirmedBoard;
      return Promise.resolve({
        created_card_ids: ["new"], existing_card_ids: ["already-recorded"], updated_card_ids: ["already-recorded"],
        board: confirmedBoard,
      });
    });
    await renderCalendar();
    expect(screen.getByRole("heading", { level: 1, name: "November 2026" })).toBeVisible();
    const input = await screen.findByLabelText("Proposed date for Contrapositive");
    expect(input).toHaveAttribute("min", "2026-11-15");
    expect(input).toHaveAttribute("max", "2026-11-19");
    fireEvent.change(input, { target: { value: "2026-11-18" } });
    expect(screen.getByRole("button", { name: /November 18, 2026, 1 unconfirmed/i })).toHaveAttribute("aria-pressed", "true");
    expect(mocks.confirmStudyPlan).not.toHaveBeenCalled();

    await click("Confirm schedule");
    expect(await screen.findByText("Added 1, Rescheduled 1; earliest on December 2, 2026.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Export .ics" })).toHaveAttribute("download", "study-plan.ics");
    expect(screen.getByRole("heading", { level: 1, name: "December 2026" })).toBeVisible();
    expect(screen.getByRole("button", { name: /December 2, 2026, 1 task/i })).toHaveAttribute("aria-pressed", "true");
    expect(mocks.confirmStudyPlan).toHaveBeenCalledExactlyOnceWith("logic", {
      expected_plan_version: "preview-v1", workspace_id: "workspace-a", tz: "America/New_York", limit: 3,
      due_overrides: [{ material_id: "notes-a", point_id: "point-a", due: "2026-11-18" }],
    });
  });

  it("lands on the existing card when confirmation is repeated without any change", async () => {
    const confirmedBoard = {
      cards: [{ ...task, id: "already-recorded", due_at: "2026-12-04T15:59:59+00:00" }],
      colors: { todo: "", doing: "", done: "" }, revision: 2, session_links: [],
    };
    mocks.confirmStudyPlan.mockImplementation(() => {
      mocks.board = confirmedBoard;
      return Promise.resolve({
        created_card_ids: [], existing_card_ids: ["already-recorded"], updated_card_ids: [],
        board: confirmedBoard,
      });
    });
    await renderCalendar();
    await click("Confirm schedule");
    expect(await screen.findByText("Kept 1 previously scheduled tasks; earliest on December 4, 2026.")).toBeVisible();
    expect(screen.getByRole("heading", { level: 1, name: "December 2026" })).toBeVisible();
  });

  it("treats dragging as a proposal and refuses dates beyond the available range", async () => {
    await renderCalendar();
    const input = await screen.findByLabelText("Proposed date for Contrapositive");
    const proposal = input.closest("li")!;
    const dataTransfer = { setData: vi.fn(), effectAllowed: "" };
    fireEvent.dragStart(proposal, { dataTransfer });
    fireEvent.drop(screen.getByRole("button", { name: /November 22, 2026/i }), { dataTransfer });
    expect(await screen.findByText("Choose an available date from today through the last day before the exam.")).toBeVisible();
    expect(input).toHaveValue("2026-11-17");
    expect(mocks.confirmStudyPlan).not.toHaveBeenCalled();

    fireEvent.dragStart(proposal, { dataTransfer });
    fireEvent.drop(screen.getByRole("button", { name: /November 19, 2026/i }), { dataTransfer });
    expect(input).toHaveValue("2026-11-19");
    expect(mocks.confirmStudyPlan).not.toHaveBeenCalled();
  });

  it("reloads a stale draft without confirming it a second time", async () => {
    mocks.confirmStudyPlan.mockRejectedValueOnce(Object.assign(new Error("plan_changed"), { status: 409 }));
    mocks.getStudyPlan.mockResolvedValueOnce(plan).mockResolvedValueOnce({ ...plan, plan_version: "preview-v2" });
    await renderCalendar();
    await click("Confirm schedule");
    expect(await screen.findByText("The plan changed. Review the refreshed proposal before confirming.")).toBeVisible();
    expect(mocks.confirmStudyPlan).toHaveBeenCalledTimes(1);
    await click("Confirm schedule");
    expect(mocks.confirmStudyPlan.mock.calls[1]?.[1].expected_plan_version).toBe("preview-v2");
  });

  it("applies a task edit only after confirmation and uses the receipt for undo", async () => {
    mocks.updateTaskCard.mockResolvedValue({ cards: [{ ...task, updated_at: "v2", due_at: "2026-11-19" }] });
    await renderCalendar();
    fireEvent.click(screen.getByRole("button", { name: /November 17, 2026/i }));
    fireEvent.click(screen.getByRole("button", { name: "Change date" }));
    fireEvent.change(screen.getByLabelText("New task date"), { target: { value: "2026-11-19" } });
    expect(mocks.updateTaskCard).not.toHaveBeenCalled();
    await click("Confirm");
    expect(await screen.findByText("New date saved.")).toBeVisible();
    expect(mocks.updateTaskCard.mock.calls[0]).toEqual(["task-a", { due_at: "2026-11-19", expected_updated_at: "v1" }]);
    await click("Undo last change");
    expect(await screen.findByText("Change undone.")).toBeVisible();
    expect(mocks.updateTaskCard.mock.calls[1]).toEqual(["task-a", { due_at: "2026-11-17", skipped: false, expected_updated_at: "v2" }]);
  });

  it("moves the selected day with the keyboard and confirms skipping separately", async () => {
    mocks.updateTaskCard.mockResolvedValue({ cards: [{ ...task, updated_at: "v2", skipped: true }] });
    await renderCalendar();
    const today = screen.getByRole("button", { name: /November 15, 2026/i });
    today.focus();
    fireEvent.keyDown(today, { key: "ArrowRight" });
    const next = screen.getByRole("button", { name: /November 16, 2026/i });
    expect(next).toHaveFocus();
    expect(next).toHaveAttribute("aria-pressed", "true");
    fireEvent.keyDown(next, { key: "ArrowRight" });
    expect(screen.getByRole("button", { name: /November 17, 2026/i })).toHaveFocus();
    await click("Skip");
    expect(mocks.updateTaskCard).not.toHaveBeenCalled();
    await click("Confirm");
    expect(await screen.findByText("Task skipped.")).toBeVisible();
    expect(mocks.updateTaskCard).toHaveBeenCalledExactlyOnceWith("task-a", { skipped: true, expected_updated_at: "v1" });
  });
});
