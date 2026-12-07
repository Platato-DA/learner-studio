import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { CourseScopeNotice } from "@/components/chat/home/CourseScopeNotice";
import type { StudyCourse } from "@/lib/courses-api";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function makeCourse(id: string, name: string): StudyCourse {
  return {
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
  };
}

it("states the general scope and offers the picker while unbound", () => {
  render(
    <CourseScopeNotice
      courses={[makeCourse("course-1", "Linear Algebra")]}
      courseId=""
      onSelect={() => {}}
    />,
  );

  expect(
    screen.getByText(
      "General chat — answers won't cite any course material.",
    ),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: /Pick a course/ }),
  ).toBeInTheDocument();
});

it("says a stale course is unavailable and still offers the picker", () => {
  render(
    <CourseScopeNotice
      courses={[makeCourse("course-1", "Linear Algebra")]}
      courseId="course-gone"
      onSelect={() => {}}
      unavailable
    />,
  );

  expect(
    screen.getByText(
      "This course is unavailable. Choose a course to continue.",
    ),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: /Pick a course/ }),
  ).toBeInTheDocument();
  expect(screen.queryByText(/General chat/)).toBeNull();
});

it("renders nothing once a course is bound", () => {
  const { container } = render(
    <CourseScopeNotice
      courses={[makeCourse("course-1", "Linear Algebra")]}
      courseId="course-1"
      onSelect={() => {}}
    />,
  );

  expect(container).toBeEmptyDOMElement();
  expect(
    screen.queryByText(
      "General chat — answers won't cite any course material.",
    ),
  ).toBeNull();
});

it("selecting a course from the notice binds it", () => {
  const onSelect = vi.fn();
  render(
    <CourseScopeNotice
      courses={[makeCourse("course-1", "Linear Algebra")]}
      courseId=""
      onSelect={onSelect}
    />,
  );

  fireEvent.click(screen.getByRole("button", { name: /Pick a course/ }));
  fireEvent.click(
    screen.getByRole("menuitemradio", { name: /Linear Algebra/ }),
  );

  expect(onSelect).toHaveBeenCalledWith("course-1");
});
