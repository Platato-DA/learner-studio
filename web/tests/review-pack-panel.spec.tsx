import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { CourseReviewPack } from "@/features/learner-studio/CourseReviewPack";

const fixture = vi.hoisted(() => ({ fetch: vi.fn() }));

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

const preview = {
  course_id: "course-1",
  course_name: "Algorithms",
  counts: { materials: 1, points: 8, attempts: 3, mistakes: 1, stale_points: 0 },
  materials: [{ filename: "stem-a.pdf", page_count: 2, coverage: "2 readable" }],
  formats: ["md", "csv"],
};

beforeEach(() => {
  vi.stubGlobal("fetch", fixture.fetch);
  fixture.fetch.mockReset();
  window.history.replaceState({}, "", "/courses/course-1?dt_workspace=restored");
});

afterEach(() => window.history.replaceState({}, "", "/"));

it("shows the range before the file leaves the account", async () => {
  fixture.fetch.mockResolvedValue(Response.json(preview));
  render(<CourseReviewPack courseId="course-1" />);

  expect(await screen.findByText("8 points · 3 attempts · 1 mistakes")).toBeTruthy();
  expect(screen.getByText("stem-a.pdf · 2 · 2 readable")).toBeTruthy();
  expect(fixture.fetch).toHaveBeenCalledWith(
    "/api/learner/review-pack/course-1?dt_workspace=restored",
    { cache: "no-store", credentials: "include" },
  );
});

it("links each format to the file the browser downloads", async () => {
  fixture.fetch.mockResolvedValue(Response.json(preview));
  render(<CourseReviewPack courseId="course-1" />);
  await screen.findByText("8 points · 3 attempts · 1 mistakes");

  const csv = screen.getByRole("link", { name: "Download CSV" });
  expect(csv.getAttribute("href")).toBe(
    "/api/learner/review-pack/course-1/download?format=csv&dt_workspace=restored",
  );
  expect(screen.getByRole("link", { name: "Download Markdown" }).hasAttribute("download")).toBe(true);
});

it("offers nothing to download for a course with no points", async () => {
  fixture.fetch.mockResolvedValue(
    Response.json({ ...preview, counts: { ...preview.counts, points: 0 }, materials: [] }),
  );
  render(<CourseReviewPack courseId="course-1" />);
  await screen.findByText("0 points · 3 attempts · 1 mistakes");

  expect(screen.queryByRole("link", { name: "Download Markdown" })).toBeNull();
  expect(screen.getByText("Download CSV").getAttribute("aria-disabled")).toBe("true");
});

it("says the pack could not be prepared and offers a retry", async () => {
  fixture.fetch.mockRejectedValueOnce(new Error("offline"));
  fixture.fetch.mockResolvedValue(Response.json(preview));
  render(<CourseReviewPack courseId="course-1" />);

  expect(await screen.findByText("The review pack could not be prepared.")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(fixture.fetch).toHaveBeenCalledTimes(2));
});

it("shows the exam sprint: uncovered units, weak points, diagnosis and today's practice", async () => {
  fixture.fetch.mockResolvedValue(
    Response.json({
      ...preview,
      counts: { ...preview.counts, uncovered_units: 1, weak_points: 1, diagnosis_points: 1 },
      sprint: {
        uncovered_units: [{ unit_id: "u1", title: "Probability", weight: 60, exam_date: "" }],
        weak_points: [{ point_id: "p1", title: "Correlation is not causation", weight: 40, mastery: 0.2, priority: 32 }],
        diagnosis_points: [{ point_id: "p2", title: "Conditional probability", weight: 60 }],
        today_practice: [
          { point_id: "p1", title: "Correlation is not causation", weight: 40, mastery: 0.2, reason: "weak" },
          { point_id: "p2", title: "Conditional probability", weight: 60, reason: "diagnose" },
        ],
        unweighted_points: 1,
      },
    }),
  );
  render(<CourseReviewPack courseId="course-1" />);

  expect(await screen.findByText("Exam sprint")).toBeTruthy();
  expect(screen.getByText(/Probability · 60% weight/)).toBeTruthy();
  expect(screen.getByText(/Correlation is not causation · 40% weight · 20% mastery/)).toBeTruthy();
  expect(screen.getByText(/Conditional probability · 60% weight · not measured/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Open course practice" }).getAttribute("href")).toContain("/courses/course-1");
  expect(screen.getByText("unweightedSprint")).toBeTruthy();
});
