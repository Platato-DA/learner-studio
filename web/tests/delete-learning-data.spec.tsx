import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { LearningDataDelete } from "@/features/settings/components/LearningDataDelete";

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

const inventory = {
  workspace: "/tmp/home/workspace",
  generated_at: "2026-11-08T20:00:00+00:00",
  course_ids: ["course-1"],
  deletable_scope: [
    "courses",
    "course_materials",
    "knowledge_points",
    "practice_attempts",
    "conversations",
    "practice_review",
    "learner_profile",
    "learner_doubts",
    "study_pages",
    "study_methods",
  ],
  surfaces: [
    { key: "courses", label: "Courses", unit: "courses", count: 1, bytes: 4096, present: true, note: "", detail: {} },
    {
      key: "course_materials",
      label: "Course materials",
      unit: "materials",
      count: 1,
      bytes: 204800,
      present: true,
      note: "",
      detail: { files: 3, pages: 12, readable_pages: 11 },
    },
    {
      key: "knowledge_points",
      label: "Knowledge points",
      unit: "points",
      count: 8,
      bytes: 0,
      present: true,
      note: "Counted inside the course material index.",
      detail: {},
    },
    { key: "practice_attempts", label: "Practice attempts", unit: "attempts", count: 3, bytes: 512, present: true, note: "", detail: { files: 1 } },
    { key: "learner_doubts", label: "Saved questions", unit: "question", count: 2, bytes: 0, present: true, note: "" },
    { key: "study_pages", label: "Study pages", unit: "page", count: 5, bytes: 0, present: true, note: "" },
    { key: "study_methods", label: "Study methods and teaching preference", unit: "preference", count: 6, bytes: 0, present: true, note: "" },
  ],
  totals: { bytes: 209408, surfaces_present: 4 },
  excluded: [
    { key: "notebook", label: "Notebook entries saved from answers", reason: "Remove an entry from the notebook." },
    { key: "task_board", label: "Task-board cards", reason: "Remove a card from the board." },
  ],
};

const outcome = {
  changed: true,
  deleted: {
    courses: { count: 1, bytes: 4096 },
    course_materials: { count: 1, bytes: 204800 },
    practice_attempts: { count: 3, bytes: 512 },
    conversations: { count: 4, bytes: 0 },
    practice_review: { count: 2, bytes: 0 },
    learner_profile: { count: 1, bytes: 0 },
  },
  detached_resources: 1,
  tombstone: "/tmp/home/workspace/learning-data/tombstone-20261108T200001Z-abc123.json",
  note: "Deleted 3 surfaces.",
};

beforeEach(() => {
  window.history.replaceState({}, "", "/settings?dt_workspace=restored");
  vi.stubGlobal("fetch", fixture.fetch);
  fixture.fetch.mockReset();
  fixture.fetch.mockImplementation(async (url: string) => {
    if (String(url).includes("/delete")) return { ok: true, json: async () => outcome };
    return { ok: true, json: async () => inventory };
  });
});

afterEach(() => window.history.replaceState({}, "", "/"));

it("shows what would be deleted before anything is confirmed", async () => {
  render(<LearningDataDelete />);

  expect(await screen.findByText("What is stored")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Delete learning data in the default workspace" })).toBeInTheDocument();
  expect(screen.getByText("Saved questions")).toBeInTheDocument();
  expect(screen.getByText("Study pages")).toBeInTheDocument();
  expect(screen.getByText("Study methods and teaching preference")).toBeInTheDocument();
  expect(screen.getByText("1 stored")).toBeTruthy();
  expect(screen.getByText("11 of 12 pages readable")).toBeTruthy();
  expect(screen.getByText("204.5 KB on disk")).toBeTruthy();
  expect(screen.getByText("Not deleted by this action")).toBeTruthy();
  expect(screen.getByText("Notebook entries saved from answers")).toBeTruthy();
  // The reason is what makes the list useful: "kept" alone leaves the student
  // guessing where to go.
  expect(screen.getByText(/Remove an entry from the notebook\./)).toBeTruthy();
  expect(screen.queryByLabelText("Type delete to confirm")).toBeNull();
  expect(fixture.fetch).toHaveBeenCalledWith(
    "/api/learner/learning-data?dt_workspace=",
    { cache: "no-store", credentials: "include" },
  );
  expect(fixture.fetch).toHaveBeenCalledTimes(1);
});

it("sends the deletion only after the word is typed", async () => {
  render(<LearningDataDelete />);
  await screen.findByText("What is stored");

  await userEvent.click(screen.getByRole("button", { name: "Delete my learning data" }));
  const field = screen.getByLabelText("Type delete to confirm");
  const submit = screen.getByRole("button", { name: "Delete permanently" });
  expect((submit as HTMLButtonElement).disabled).toBe(true);

  await userEvent.type(field, "delet");
  expect((submit as HTMLButtonElement).disabled).toBe(true);
  expect(fixture.fetch).toHaveBeenCalledTimes(1);

  await userEvent.type(field, "e");
  expect((submit as HTMLButtonElement).disabled).toBe(false);
  await userEvent.click(submit);

  await waitFor(() => expect(fixture.fetch).toHaveBeenCalledTimes(3));
  const [url, init] = fixture.fetch.mock.calls[1];
  expect(url).toBe("/api/learner/learning-data/delete?dt_workspace=");
  expect(init?.method).toBe("POST");
  expect(JSON.parse(String(init?.body))).toEqual({
    confirm: "delete",
    scope: inventory.deletable_scope,
  });
  expect(
    await screen.findByText("Deleted. 204.5 KB freed; a record of this deletion was saved."),
  ).toBeTruthy();
  // Rows free no bytes, so they are named by count instead of disappearing
  // into an unqualified "204.5 KB freed".
  expect(
    screen.getByText("4 removed from conversations · 2 removed from the review schedule · Profile cleared"),
  ).toBeTruthy();
});

it("shows the server's refusal and keeps the data", async () => {
  fixture.fetch.mockImplementation(async (url: string) => {
    if (String(url).includes("/delete")) {
      return { ok: false, status: 400, json: async () => ({ detail: "confirmation required" }) };
    }
    return { ok: true, json: async () => inventory };
  });
  render(<LearningDataDelete />);
  await screen.findByText("What is stored");

  await userEvent.click(screen.getByRole("button", { name: "Delete my learning data" }));
  await userEvent.type(screen.getByLabelText("Type delete to confirm"), "delete");
  await userEvent.click(screen.getByRole("button", { name: "Delete permanently" }));

  expect(await screen.findByText("The deletion was refused.")).toBeTruthy();
  expect(screen.getByText("confirmation required")).toBeTruthy();
  expect(screen.queryByText(/freed; a record/)).toBeNull();
});

it("reports an unreadable inventory instead of offering a blind delete", async () => {
  fixture.fetch.mockResolvedValue({ ok: false, status: 503, json: async () => ({}) });
  render(<LearningDataDelete />);

  expect(await screen.findByText("Could not read what is stored.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Delete my learning data" })).toBeNull();
});
