import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import CourseDetailPage from "@/app/(utility)/courses/[courseId]/page";
import { ApiError } from "@/shared/api/errors";
import type { CourseState, StudyCourse } from "@/lib/courses-api";

vi.mock("@/features/learner-studio/CourseTasks", () => ({ CourseTasks: () => null }));
vi.mock("@/features/learner-studio/CourseStudyPlan", () => ({ CourseStudyPlan: () => null }));
vi.mock("@/features/learner-studio/CourseReviewPack", () => ({ CourseReviewPack: () => null }));

const fixture = vi.hoisted(() => ({
  listCourses: vi.fn(),
  getCourseState: vi.fn(),
  listAllSessions: vi.fn(),
  routerPush: vi.fn(),
  saveWorkspaceDraft: vi.fn(),
  materialsReadiness: {
    courseId: "course-1",
    ready: true,
    busy: false,
    reason: null as string | null,
    knowledgePointCount: 3,
  },
}));

// The panel's own rendering is not under test here; what matters is the
// readiness it reports up, which is what the page's gating and labels read.
vi.mock("@/features/learner-studio/CourseMaterials", async () => {
  const React = await import("react");
  return {
    CourseMaterials: (props: {
      courseId: string;
      onReadinessChange?: (state: {
        courseId: string;
        ready: boolean;
        busy: boolean;
        reason: string | null;
        knowledgePointCount: number;
      }) => void;
    }) => {
      React.useEffect(() => {
        props.onReadinessChange?.({
          ...fixture.materialsReadiness,
          courseId: props.courseId,
        });
      }, []);
      return null;
    },
  };
});

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: fixture.routerPush }),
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
}));
vi.mock("@/lib/session-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/session-api")>()),
  listAllSessions: (...args: unknown[]) => fixture.listAllSessions(...args),
}));
vi.mock("@/lib/workspace-drafts", () => ({
  readWorkspaceDraft: vi.fn().mockResolvedValue(null),
  saveWorkspaceDraft: (...args: unknown[]) =>
    fixture.saveWorkspaceDraft(...args),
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

function makeState(): CourseState {
  return {
    course: makeCourse(),
    resources: [],
    sessions: { active: 0, archived: 0, recent: [] },
    mastery: { paths: [] },
    question_bank: { total: 0, wrong: 0, weak_categories: [] },
    reading: { workspaces: [] },
    syllabus: { total: 0, covered: 0, next: null, units: [] },
  } as unknown as CourseState;
}

const apiError = (status: number, message: string) =>
  new ApiError({ code: "course", message, retryable: true, scope: "network", status });

beforeEach(() => {
  window.history.replaceState({}, "", "/courses/course-1");
  fixture.listCourses.mockReset();
  fixture.getCourseState.mockReset();
  fixture.listAllSessions.mockReset();
  fixture.listAllSessions.mockResolvedValue([]);
  fixture.routerPush.mockReset();
  fixture.saveWorkspaceDraft.mockReset();
  fixture.saveWorkspaceDraft.mockResolvedValue(undefined);
  fixture.materialsReadiness = {
    courseId: "course-1",
    ready: true,
    busy: false,
    reason: null,
    knowledgePointCount: 3,
  };
});

it("renders the course even when the shelf list request fails", async () => {
  fixture.listCourses.mockRejectedValue(
    new DOMException("The account or workspace changed.", "AbortError"),
  );
  fixture.getCourseState.mockResolvedValue(makeState());

  render(<CourseDetailPage />);

  // The aggregate is the page's source of truth; a supporting request failing
  // is not evidence that the course does not exist. The heading, not the rail
  // label, is the assertion: the rail legitimately repeats the course name.
  expect(
    await screen.findByRole("heading", { name: "Linear Algebra" }),
  ).toBeInTheDocument();
  expect(screen.queryByText("Course not found")).toBeNull();
  expect(screen.queryByText("Could not load this course")).toBeNull();
});

it("says the course is missing only when the course itself answers 404", async () => {
  fixture.listCourses.mockResolvedValue([makeCourse()]);
  fixture.getCourseState.mockRejectedValue(apiError(404, "Course not found"));

  render(<CourseDetailPage />);

  expect(await screen.findByText("Course not found")).toBeInTheDocument();
});

it("offers a retry for a failed course load and reloads it", async () => {
  fixture.listCourses.mockRejectedValue(new Error("offline"));
  fixture.getCourseState.mockRejectedValueOnce(apiError(503, "unavailable"));

  render(<CourseDetailPage />);

  const error = await screen.findByRole("alert");
  expect(error).toHaveTextContent("Could not load this course");

  fixture.getCourseState.mockResolvedValueOnce(makeState());
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));

  await waitFor(() =>
    expect(
      screen.getByRole("heading", { name: "Linear Algebra" }),
    ).toBeInTheDocument(),
  );
  expect(fixture.getCourseState).toHaveBeenCalledTimes(2);
});

it("keeps the course when only the conversation list fails", async () => {
  fixture.listCourses.mockResolvedValue([makeCourse()]);
  fixture.getCourseState.mockResolvedValue(makeState());
  fixture.listAllSessions.mockRejectedValue(new Error("offline"));

  render(<CourseDetailPage />);

  expect(
    await screen.findByRole("heading", { name: "Linear Algebra" }),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Conversations" }));
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("Conversations could not load");
});

it("shows the chat rail with recent course conversations", async () => {
  fixture.listCourses.mockResolvedValue([makeCourse()]);
  fixture.getCourseState.mockResolvedValue(makeState());
  fixture.listAllSessions.mockResolvedValue([
    {
      session_id: "session-1",
      id: "session-1",
      title: "Eigenvalue basics",
      created_at: 1,
      updated_at: 10,
      message_count: 4,
      last_message: "",
      preferences: { course_id: "course-1" },
    },
  ]);

  render(<CourseDetailPage />);

  const rail = await screen.findByRole("complementary", { name: "Tutor conversation" });
  expect(within(rail).getByText("Course conversation")).toBeInTheDocument();
  expect(
    within(rail).getByRole("link", { name: "Eigenvalue basics" }),
  ).toBeInTheDocument();
  // Grounded while material is readable: the ask action keeps its own name.
  expect(
    screen.getByRole("link", { name: "Ask about this course" }),
  ).toBeInTheDocument();
});

it("warns that answers cannot cite the course while material is missing", async () => {
  fixture.listCourses.mockResolvedValue([makeCourse()]);
  fixture.getCourseState.mockResolvedValue(makeState());
  fixture.materialsReadiness = {
    courseId: "course-1",
    ready: false,
    busy: false,
    reason: "no-materials",
    knowledgePointCount: 0,
  };

  render(<CourseDetailPage />);

  await waitFor(() =>
    expect(
      screen.getByRole("link", { name: "Ask about this course" }),
    ).toHaveAccessibleDescription("No readable course material yet — answers can't cite this course."),
  );
});

it("stages a rail question in the course draft and opens the scoped chat", async () => {
  fixture.listCourses.mockResolvedValue([makeCourse()]);
  fixture.getCourseState.mockResolvedValue(makeState());

  render(<CourseDetailPage />);

  const rail = await screen.findByRole("complementary", { name: "Tutor conversation" });
  fireEvent.change(
    within(rail).getByLabelText("Question about Linear Algebra"),
    { target: { value: "What is an eigenvalue?" } },
  );
  fireEvent.click(
    within(rail).getByRole("button", { name: "Open chat with draft" }),
  );

  await waitFor(() =>
    expect(fixture.saveWorkspaceDraft).toHaveBeenCalledWith(
      { text: "What is an eigenvalue?", attachments: [] },
      "",
      expect.stringMatching(/^\/question-draft\/[0-9a-f-]{36}$/),
      { assertCurrent: expect.any(Function) },
    ),
  );
  expect(fixture.routerPush).toHaveBeenCalledWith(
    "/chat?scope=course%3Acourse-1&course=course-1&return=%2Fcourses%2Fcourse-1%23materials&from=studio&dt_workspace=&draft=" + fixture.saveWorkspaceDraft.mock.calls[0][2].split("/").pop(),
  );
});

it("keeps the question on the page when staging fails", async () => {
  fixture.listCourses.mockResolvedValue([makeCourse()]);
  fixture.getCourseState.mockResolvedValue(makeState());
  fixture.saveWorkspaceDraft.mockRejectedValue(new Error("idb unavailable"));

  render(<CourseDetailPage />);

  const rail = await screen.findByRole("complementary", { name: "Tutor conversation" });
  fireEvent.change(
    within(rail).getByLabelText("Question about Linear Algebra"),
    { target: { value: "What is an eigenvalue?" } },
  );
  fireEvent.click(
    within(rail).getByRole("button", { name: "Open chat with draft" }),
  );

  await waitFor(() =>
    expect(
      within(rail).getByRole("alert"),
    ).toHaveTextContent(
      "Couldn't stage your question. Copy it and open the chat directly.",
    ),
  );
  expect(within(rail).getByLabelText("Question about Linear Algebra")).toHaveValue("What is an eigenvalue?");
  expect(fixture.routerPush).not.toHaveBeenCalled();
});
