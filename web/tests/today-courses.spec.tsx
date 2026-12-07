import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { TodayCourses } from "@/components/manual-study/TodayCourses";
import type { TodayAgenda } from "@/lib/today-api";

const fixture = vi.hoisted(() => ({ getTodayAgenda: vi.fn() }));

vi.mock("@/lib/today-api", async importOriginal => ({
  ...(await importOriginal<typeof import("@/lib/today-api")>()),
  getTodayAgenda: fixture.getTodayAgenda,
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

function agenda(overrides: Partial<TodayAgenda> = {}): TodayAgenda {
  return {
    today: "2026-11-08",
    timezone: "Asia/Shanghai",
    courses: [],
    totals: { courses: 0, open_tasks: 0, due_today: 0, to_review: 0, exams_this_week: 0 },
    ...overrides,
  };
}

beforeEach(() => fixture.getTodayAgenda.mockReset());

it("lists each course with its exam and checked points", async () => {
  fixture.getTodayAgenda.mockResolvedValue(
    agenda({
      courses: [
        {
          course_id: "course-1",
          name: "数据结构",
          color: "#C65D2E",
          status: "active",
          points: { total: 8, confirmed: 3, to_review: 5 },
          materials: 1,
          exam: { unit_id: "u2", title: "期中", date: "2026-11-20", days: 12, weight: 40 },
          open_tasks: 1,
          due: [],
          due_today: [],
        },
      ],
    }),
  );
  render(<TodayCourses />);
  expect(await screen.findByRole("link", { name: "数据结构" })).toHaveAttribute(
    "href",
    "/courses/course-1",
  );
  expect(screen.getByText("3 of 8 points checked")).toBeInTheDocument();
  expect(screen.getByText(/期中 · exam Nov 20/)).toBeInTheDocument();
});

it("shows a proof-free course without inventing numbers", async () => {
  fixture.getTodayAgenda.mockResolvedValue(
    agenda({
      courses: [
        {
          course_id: "c2",
          name: "线性代数",
          color: "#000",
          status: "active",
          points: null,
          materials: 0,
          exam: null,
          open_tasks: 0,
          due: [],
          due_today: [],
        },
      ],
    }),
  );
  render(<TodayCourses />);
  expect(await screen.findByRole("link", { name: "线性代数" })).toBeInTheDocument();
  expect(screen.queryByText(/points checked/)).toBeNull();
});

it("stays out of the way with no courses", async () => {
  fixture.getTodayAgenda.mockResolvedValue(agenda());
  const { container } = render(<TodayCourses />);
  await waitFor(() => expect(fixture.getTodayAgenda).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});

it("offers a retry when the agenda cannot be read", async () => {
  fixture.getTodayAgenda.mockRejectedValueOnce(new Error("offline"));
  fixture.getTodayAgenda.mockResolvedValue(agenda({ courses: [] }));
  render(<TodayCourses />);
  const retry = await screen.findByRole("button", { name: "Retry" });
  fireEvent.click(retry);
  await waitFor(() => expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument());
  expect(fixture.getTodayAgenda).toHaveBeenCalledTimes(2);
});
