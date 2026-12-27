// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import CourseDetailPage from "@/app/(utility)/courses/[courseId]/page";
import type { CourseMaterial } from "@/lib/course-materials-api";
import type { StudyCourse } from "@/lib/courses-api";

vi.mock("@/features/learner-studio/CourseTasks", () => ({ CourseTasks: () => null }));
vi.mock("@/features/learner-studio/CourseGlossary", () => ({ CourseGlossary: () => null }));
vi.mock("@/features/learner-studio/RemovedCourseMaterials", () => ({ RemovedCourseMaterials: () => null }));
vi.mock("@/features/learner-studio/SourceConversationAction", () => ({ SourceConversationAction: () => null }));
vi.mock("@/lib/sample-spaces-api", () => ({ listSampleSpaces: async () => [] }));

const fixture = vi.hoisted(() => ({
  course: null as StudyCourse | null,
  listCourses: vi.fn(),
  getCourseState: vi.fn(),
  deleteCourse: vi.fn(),
  list: vi.fn(),
  upload: vi.fn(),
  remove: vi.fn(),
  status: vi.fn(),
  listAllSessions: vi.fn(),
  push: vi.fn(),
}));

vi.mock("@/lib/course-materials-api", async (original) => ({
  ...await original<typeof import("@/lib/course-materials-api")>(),
  listCourseMaterials: fixture.list,
  uploadCourseMaterial: fixture.upload,
  deleteCourseMaterial: fixture.remove,
  listMaterialPages: async () => ({ pages: [] }),
  listMaterialJobs: async () => ({ jobs: [] }),
  streamMaterialJobEvents: vi.fn(),
}));
vi.mock("@/lib/probability-pilot-api", async (original) => ({
  ...await original<typeof import("@/lib/probability-pilot-api")>(),
  getProbabilityPilotStatus: fixture.status,
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: fixture.push }),
  useParams: () => ({ courseId: "course-1" }),
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: "en", resolvedLanguage: "en" },
  }),
}));
vi.mock("@/lib/courses-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/courses-api")>()),
  listCourses: (...args: unknown[]) => fixture.listCourses(...args),
  getCourseState: (...args: unknown[]) => fixture.getCourseState(...args),
  deleteCourse: (...args: unknown[]) => fixture.deleteCourse(...args),
}));
vi.mock("@/lib/session-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/session-api")>()),
  listAllSessions: (...args: unknown[]) => fixture.listAllSessions(...args),
}));

function makeCourse(): StudyCourse {
  return {
    id: "course-1",
    name: "Linear Algebra",
    description: "Vectors and matrices",
    color: "#C65D2E",
    created_at: 1,
    updated_at: 1,
    instructions: "",
    agent_notes: "",
    default_capability: "",
    default_persona: "",
    resources: [],
    syllabus: [],
    status: "active",
    archived_at: 0,
  };
}

async function openDeleteDialog() {
  fireEvent.click(screen.getByRole("button", { name: "Course actions" }));
  fireEvent.click(screen.getByRole("button", { name: "Delete course" }));
  return screen.findByRole("alertdialog");
}

beforeEach(() => {
  window.history.replaceState({}, "", "/courses/course-1");
  fixture.course = makeCourse();
  fixture.status.mockReset();
  const material: CourseMaterial = {
    id: "cm-1", course_id: "course-1", filename: "英文 论文.pdf", version: "v1",
    size_bytes: 10, page_count: 1, page_kind: "page", parser: "text", parser_signature: "sig",
    status: "ready", reason: "", created_at: 0, updated_at: 0, task_id: "",
    counts: { available: 1, partial: 0, unavailable: 0, ocr: 0 }, chapters: [],
    knowledge_points: [], units: [], alignment_version: "", alignment_source: "",
    alignment_updated_at: 0, resource_id: "",
  };
  let files: CourseMaterial[] = [];
  fixture.list.mockReset().mockImplementation(async () => ({ materials: files, capability: null }));
  fixture.upload.mockReset().mockImplementation(async () => {
    files = [material];
    return { material };
  });
  fixture.remove.mockReset().mockImplementation(async () => { files = []; });
  fixture.listCourses.mockImplementation(async () => [fixture.course!]);
  fixture.listAllSessions.mockImplementation(async () => []);
  fixture.getCourseState.mockImplementation(async () => null);
  fixture.deleteCourse.mockImplementation(async () => undefined);
  fixture.push.mockReset();
});

it("shows a visible error and stays on the course page when deletion fails", async () => {
  fixture.deleteCourse.mockImplementation(async () => {
    throw new Error("offline");
  });
  render(<CourseDetailPage />);
  await screen.findByRole("heading", { level: 1, name: "Linear Algebra" });

  const dialog = await openDeleteDialog();
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Delete course" }),
  );

  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("offline");
  expect(fixture.push).not.toHaveBeenCalled();
  // The dialog stays open so the failure is seen in context and retry is possible.
  expect(screen.getByRole("alertdialog")).toBeInTheDocument();
});

it("navigates back to the course list only after a successful deletion", async () => {
  render(<CourseDetailPage />);
  await screen.findByRole("heading", { level: 1, name: "Linear Algebra" });

  const dialog = await openDeleteDialog();
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Delete course" }),
  );

  await waitFor(() =>
    expect(fixture.push).toHaveBeenCalledWith("/courses?dt_workspace="),
  );
  expect(fixture.deleteCourse).toHaveBeenCalledWith("course-1", { deleteMaterials: false });
  expect(screen.queryByRole("alert")).toBeNull();
});


it("keeps the course workspace when starting a conversation or returning to its shelf", async () => {
  window.history.replaceState({}, "", "/courses/course-1?dt_workspace=math");
  render(<CourseDetailPage />);
  await screen.findByRole("heading", { level: 1, name: "Linear Algebra" });
  expect(screen.getByRole("link", { name: "Ask about this course" })).toHaveAttribute("href", "/chat?scope=course%3Acourse-1&course=course-1&return=%2Fcourses%2Fcourse-1%23materials&from=studio&dt_workspace=math");
  expect(screen.getByRole("link", { name: "Courses" })).toHaveAttribute("href", "/courses?dt_workspace=math");
});


it("defaults to keeping uploaded material files and deletes them only after explicit opt-in", async () => {
  render(<CourseDetailPage />);
  await screen.findByRole("heading", { level: 1, name: "Linear Algebra" });

  const dialog = await openDeleteDialog();
  const checkbox = within(dialog).getByRole("checkbox", {
    name: /Also delete this course's uploaded material files/,
  });
  await waitFor(() => expect(checkbox).toBeEnabled());
  expect(checkbox).not.toBeChecked();
  expect(dialog).toHaveTextContent("course-materials/course-1/");

  fireEvent.click(checkbox);
  expect(checkbox).toBeChecked();
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Delete course" }),
  );

  await waitFor(() =>
    expect(fixture.deleteCourse).toHaveBeenCalledWith("course-1", { deleteMaterials: true }),
  );
});

it("deletes only the course by default and resets the opt-in when the dialog reopens", async () => {
  render(<CourseDetailPage />);
  await screen.findByRole("heading", { level: 1, name: "Linear Algebra" });

  let dialog = await openDeleteDialog();
  let checkbox = within(dialog).getByRole("checkbox", {
    name: /Also delete this course's uploaded material files/,
  });
  await waitFor(() => expect(checkbox).toBeEnabled());
  expect(checkbox).not.toBeChecked();
  fireEvent.click(checkbox);
  expect(checkbox).toBeChecked();
  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());

  dialog = await openDeleteDialog();
  checkbox = within(dialog).getByRole("checkbox", {
    name: /Also delete this course's uploaded material files/,
  });
  await waitFor(() => expect(checkbox).toBeEnabled());
  expect(checkbox).not.toBeChecked();
  fireEvent.click(within(dialog).getByRole("button", { name: "Delete course" }));

  await waitFor(() =>
    expect(fixture.deleteCourse).toHaveBeenCalledWith("course-1", { deleteMaterials: false }),
  );
});

async function uploadPaper() {
  const input = document.querySelector<HTMLInputElement>("input[data-course-material-upload]")!;
  fireEvent.change(input, { target: { files: [new File(["test"], "英文 论文.pdf", { type: "application/pdf" })] } });
  await screen.findByRole("button", { name: "Remove material" });
  expect(fixture.upload).toHaveBeenCalledTimes(1);
}

it("counts uploads and removals without a page refresh and resets permanent deletion", async () => {
  render(<CourseDetailPage />);
  await screen.findByRole("heading", { level: 1, name: "Linear Algebra" });
  await uploadPaper();
  for (let attempt = 0; attempt < 2; attempt++) {
    const dialog = await openDeleteDialog();
    await waitFor(() => expect(dialog).toHaveTextContent("1 uploaded file"));
    const checkbox = within(dialog).getByRole("checkbox");
    expect(checkbox).not.toBeChecked();
    fireEvent.click(checkbox);
    expect(checkbox).toBeChecked();
    expect(dialog).toHaveTextContent("1 uploaded file");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  }
  fireEvent.click(screen.getByRole("button", { name: "Remove material" }));
  const remove = await screen.findByRole("alertdialog");
  fireEvent.click(within(remove).getByRole("button", { name: "Remove" }));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  expect(fixture.remove).toHaveBeenCalledWith("course-1", "cm-1");
  const dialog = await openDeleteDialog();
  await waitFor(() => expect(dialog).toHaveTextContent("0 uploaded files"));
  expect(within(dialog).getByRole("checkbox")).not.toBeChecked();
});

it("never presents an unreadable material list as zero files", async () => {
  render(<CourseDetailPage />);
  await screen.findByRole("heading", { level: 1, name: "Linear Algebra" });
  await uploadPaper();
  fixture.list.mockRejectedValue(new Error("offline"));
  const dialog = await openDeleteDialog();
  await waitFor(() => expect(dialog).toHaveTextContent("Unable to verify the file count"));
  expect(dialog).not.toHaveTextContent("0 uploaded files");
  expect(within(dialog).getByRole("checkbox")).toBeDisabled();
});

it.each([
  ["English Linguistics II", "This is a syntax seminar, not a probability course."],
  ["合同法案例研读", "只读判例，不涉及概率论。"],
  ["English Research Paper", ""],
])("never requests or mounts a probability card for %s", async (name, description) => {
  fixture.course = { ...makeCourse(), name, description, instructions: "概率论基础", subject_family: "stem" };
  render(<CourseDetailPage />);
  await screen.findByRole("heading", { level: 1, name });
  await uploadPaper();
  await act(async () => { fireEvent.focus(window); });
  expect(fixture.status).not.toHaveBeenCalled();
  expect(screen.queryByText("Probability · local pilot")).toBeNull();
});
