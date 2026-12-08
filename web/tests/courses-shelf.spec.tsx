// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import fc from "fast-check";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import CoursesShelf from "@/components/courses/CoursesShelf";
import { initI18n } from "@/i18n/init";

initI18n("en");

const fixture = vi.hoisted(() => ({
  listCourses: vi.fn(),
  createSampleCourse: vi.fn(),
  createCourse: vi.fn(),
  listAllSessions: vi.fn(),
  assign: vi.fn(),
}));

vi.mock("@/lib/courses-api", () => ({
  DEFAULT_COURSE_COLORS: ["#C65D2E"],
  listCourses: fixture.listCourses,
  createCourse: fixture.createCourse,
  createSampleCourse: fixture.createSampleCourse,
}));

vi.mock("@/lib/session-api", () => ({
  listAllSessions: (...args: unknown[]) => fixture.listAllSessions(...args),
}));

const sample = {
  course: { id: "sample-course-1", name: "Sample", description: "" },
  material: { id: "material-1", status: "ready", page_count: 2 },
};

beforeEach(() => {
  vi.clearAllMocks();
  fixture.listAllSessions.mockResolvedValue([]);
  window.history.replaceState(null, "", "/courses?dt_workspace=study");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("courses shelf", () => {
  it("shows an authorization failure instead of an empty shelf", async () => {
    fixture.listCourses.mockRejectedValue(
      new Error("This learning account cannot use the reading surface.")
    );
    render(<CoursesShelf />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "This learning account cannot use the reading surface."
    );
    expect(
      screen.queryByRole("button", { name: "Create your first course" })
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Try the sample course")).toBeNull();
  });

  it("keeps the first-course card and offers the sample entry when there are no courses", async () => {
    fixture.listCourses.mockResolvedValue([]);
    render(<CoursesShelf />);

    expect(await screen.findByText("Create your first course")).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Try the sample course" })
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Create a course" })
    ).not.toBeInTheDocument();
  });

  it("opens the create dialog when the studio hands off with new=1", async () => {
    window.history.replaceState(null, "", "/courses?new=1&dt_workspace=study");
    fixture.listCourses.mockResolvedValue([]);
    render(<CoursesShelf />);

    expect(await screen.findByRole("dialog")).toBeVisible();
    expect(window.location.search).toBe("?dt_workspace=study");
  });

  it("accepts a goal without a material and preserves subject and schedule", async () => {
    window.history.replaceState(null, "", "/courses?new=goal&dt_workspace=study");
    vi.stubGlobal("location", { ...window.location, assign: fixture.assign });
    fixture.listCourses.mockResolvedValue([]);
    fixture.createCourse.mockImplementation(async (input) => ({ ...input, id: "regression-goal", syllabus: [], resources: [] }));
    render(<CoursesShelf />);
    const title = await screen.findByLabelText("Goal name");
    fireEvent.change(title, { target: { value: "Learn regression analysis" } });
    expect(screen.getByRole("button", { name: "Create goal" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("What do you want to be able to do?"), { target: { value: "Explain residual plots." } });
    fireEvent.change(screen.getByLabelText("Subject pack"), { target: { value: "stem" } });
    fireEvent.change(screen.getByLabelText("Target date (optional)"), { target: { value: "2027-01-21" } });
    fireEvent.change(screen.getByLabelText("Minutes per week (optional)"), { target: { value: "90" } });
    fireEvent.click(screen.getByRole("button", { name: "Create goal" }));
    await waitFor(() => expect(fixture.createCourse).toHaveBeenCalledWith(expect.objectContaining({
      name: "Learn regression analysis",
      kind: "goal",
      subject_family: "stem",
      goal: { description: "Explain residual plots.", deadline: "2027-01-21", weekly_minutes: 90 },
    })));
    expect(fixture.assign).toHaveBeenCalledWith("/courses/regression-goal?dt_workspace=study");
  });

  it("builds the sample course and hands off to the created course", async () => {
    vi.stubGlobal("location", { ...window.location, assign: fixture.assign });
    fixture.listCourses.mockResolvedValue([]);
    let settle: (value: typeof sample) => void = () => {};
    fixture.createSampleCourse.mockReturnValue(
      new Promise((resolve) => {
        settle = resolve;
      })
    );
    render(<CoursesShelf />);

    fireEvent.click(
      await screen.findByRole("button", { name: "Try the sample course" })
    );
    // While the sample is building the button is the only progress signal, so
    // it must carry both the label and the busy state.
    const busy = await screen.findByRole("button", {
      name: "Building the sample…",
    });
    expect(busy).toBeDisabled();
    expect(busy).toHaveAttribute("aria-busy", "true");
    expect(fixture.createSampleCourse).toHaveBeenCalledTimes(1);

    await act(async () => {
      settle(sample);
    });
    await waitFor(() =>
      expect(fixture.assign).toHaveBeenCalledWith(
        "/courses/sample-course-1?dt_workspace=study"
      )
    );
  });

  it("keeps the sample entry retryable when the build fails", async () => {
    vi.stubGlobal("location", { ...window.location, assign: fixture.assign });
    fixture.listCourses.mockResolvedValue([]);
    fixture.createSampleCourse.mockRejectedValue(new Error("Unavailable"));
    render(<CoursesShelf />);

    fireEvent.click(
      await screen.findByRole("button", { name: "Try the sample course" })
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The sample course could not be built."
    );
    expect(fixture.assign).not.toHaveBeenCalled();
    const retry = screen.getByRole("button", { name: "Try the sample course" });
    expect(retry).toBeEnabled();
    expect(retry).toHaveAttribute("aria-busy", "false");
  });
  it("searches names in real time and switches between recent and all-course ordering", async () => {
    const course = (id: string, name: string) => ({
      id,
      name,
      description: "",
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
    });
    fixture.listCourses.mockResolvedValue([
      { ...course("zeta", "Zeta Biology"), resources: [
        { kind: 'course_material', ref_id: 'paper-1' },
        { kind: 'course_material', ref_id: 'paper-1' },
      ] },
      course("alpha", "Alpha Algebra"),
    ]);
    fixture.listAllSessions.mockResolvedValue([
      { session_id: "s-z", updated_at: 200, preferences: { course_id: "zeta" } },
      { session_id: "s-a", updated_at: 100, preferences: { course_id: "alpha" } },
    ]);
    render(<CoursesShelf />);

    const alpha = await screen.findByText("Alpha Algebra");
    const zeta = screen.getByText("Zeta Biology");
    expect(zeta.closest('a')).toHaveTextContent('1 file');
    expect(zeta.closest('a')?.querySelector('time')).toHaveAttribute('datetime', new Date(200_000).toISOString());
    expect(alpha.compareDocumentPosition(zeta) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Recently active" }));
    expect(screen.getByText("Zeta Biology").compareDocumentPosition(screen.getByText("Alpha Algebra")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText("Search course names"), {
      target: { value: "alpha" },
    });
    expect(screen.getByText("Alpha Algebra")).toBeInTheDocument();
    expect(screen.queryByText("Zeta Biology")).toBeNull();

    fireEvent.change(screen.getByPlaceholderText("Search course names"), {
      target: { value: "nothing" },
    });
    expect(await screen.findByText("No courses match this search.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(screen.getByText("Zeta Biology")).toBeInTheDocument();
  });

});

it("P2-11 filters generated course names and preserves alphabetical or recent activity order in search", async () => {
  await fc.assert(fc.asyncProperty(fc.uniqueArray(fc.integer({ min: 1, max: 80 }), { minLength: 3, maxLength: 7 }), fc.boolean(),
    async (values, chinese) => {
      const prefix = chinese ? "统计" : "Study";
      const courses = values.map((value, i) => ({
        id: `c${value}`, name: `${i % 2 === 0 ? prefix : "Algebra"} ${value}`, description: "", color: "#C65D2E",
        created_at: 1, updated_at: 1, resources: [], syllabus: [], status: "active", archived_at: 0,
      }));
      fixture.listCourses.mockResolvedValue(courses);
      fixture.listAllSessions.mockResolvedValue(courses.map((course, i) => ({ session_id: `s${i}`, updated_at: i + 1, preferences: { course_id: course.id } })));
      const surface = render(<CoursesShelf />);
      try {
        await screen.findByText(courses[0].name);
        const query = screen.getByRole("textbox", { name: "Search courses" });
        fireEvent.change(query, { target: { value: `  ${prefix.toUpperCase()} ` } });
        const visible = () => Array.from(surface.container.querySelectorAll<HTMLAnchorElement>('a[href*="/courses/c"]'))
          .map(el => courses.find(course => new URL(el.href).pathname === `/courses/${course.id}`)?.name);
        const matching = courses.filter(c => c.name.startsWith(prefix)).map(c => c.name);
        expect(visible()).toEqual([...matching].sort((a, b) => a.localeCompare(b)));
        fireEvent.click(screen.getByRole("button", { name: "Recently active" }));
        await waitFor(() => expect(visible()).toEqual([...matching].reverse()));
        fireEvent.change(query, { target: { value: "no such subject" } });
        expect(screen.getByText("No courses match this search.")).toBeVisible();
        fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
        expect(visible()).toEqual(courses.map(c => c.name).reverse());
      } finally { surface.unmount(); }
    }), { numRuns: 12, seed: 211 });
});
