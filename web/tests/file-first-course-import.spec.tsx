import fc from "fast-check";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { useFileFirstCourseImport } from "@/features/learner-studio/StudioQuickAsk";

const fixture = vi.hoisted(() => ({
  createCourse: vi.fn(),
  navigate: vi.fn(),
  deleteCourse: vi.fn(),
  uploadCourseMaterial: vi.fn(),
  importCourseWithMaterial: vi.fn(),
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "en" } }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/courses-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/courses-api")>()),
  createCourse: fixture.createCourse,
  deleteCourse: fixture.deleteCourse,
}));
vi.mock("@/lib/course-materials-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/course-materials-api")>()),
  uploadCourseMaterial: fixture.uploadCourseMaterial,
  importCourseWithMaterial: fixture.importCourseWithMaterial,
}));
vi.mock("@/lib/workspace-drafts", () => ({ saveWorkspaceDraft: vi.fn() }));
vi.mock("@/lib/recovery-principal", () => ({ recoveryPrincipalEpoch: () => 0 }));
vi.mock("@/lib/workspace-scope", () => ({
  activeWorkspaceId: () => "study",
  scopedUrl: (path: string) => path,
}));

beforeEach(() => {
  vi.clearAllMocks();
});

function Harness({ existing = false }: { existing?: boolean }) {
  const fileImport = useFileFirstCourseImport({ scope: "study", navigate: fixture.navigate, target: existing ? { id: "existing" } : null });
  const choose = () => fileImport.chooseFiles([
    new File(["%PDF-1.4\ncontent"], "lecture.pdf", { type: "application/pdf" }),
  ]);
  const oversize = new File(["x"], "large.pdf");
  Object.defineProperty(oversize, "size", { value: 26_214_401 });
  return (
    <div>
      {fileImport.input}
      <button type="button" onClick={choose}>import</button>
      <button type="button" onClick={fileImport.retry}>retry</button>
      <button type="button" onClick={() => fileImport.chooseFiles([oversize])}>oversize</button>
      {fileImport.failure ? <p role="alert">{fileImport.failure.message}</p> : null}
    </div>
  );
}

it("stays on the picker after an accepted upload fails parsing, then opens the next successful course", async () => {
  fixture.importCourseWithMaterial.mockResolvedValueOnce({
    course: null, material: { reason: "corrupt", status: "failed" },
  }).mockResolvedValueOnce({
    course: { id: "new-course" }, material: { id: "new-material", status: "ready" },
  });
  render(<Harness />);
  fireEvent.click(screen.getByRole("button", { name: "import" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Export a fresh PDF");
  expect(fixture.navigate).not.toHaveBeenCalled();
  expect(fixture.deleteCourse).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "import" }));
  await waitFor(() => expect(fixture.navigate).toHaveBeenCalledExactlyOnceWith("/courses/new-course?material=new-material"));
  expect(fixture.createCourse).not.toHaveBeenCalled();
});

it("refuses an oversize file before any import request", () => {
  render(<Harness />);
  fireEvent.click(screen.getByRole("button", { name: "oversize" }));
  expect(screen.getByRole("alert")).toHaveTextContent("25 MiB");
  expect(fixture.importCourseWithMaterial).not.toHaveBeenCalled();
  expect(fixture.uploadCourseMaterial).not.toHaveBeenCalled();
});

it("keeps a failed original available for recovery in an existing course", async () => {
  fixture.uploadCourseMaterial.mockResolvedValue({ material: { id: "failed-material", status: "failed" } });
  render(<Harness existing />);
  fireEvent.click(screen.getByRole("button", { name: "import" }));
  await waitFor(() => expect(fixture.navigate).toHaveBeenCalledWith("/courses/existing?material=failed-material"));
  expect(fixture.deleteCourse).not.toHaveBeenCalled();
  expect(fixture.importCourseWithMaterial).not.toHaveBeenCalled();
});

it("creates only one course for eight originals and adds the other seven to it", async () => {
  fixture.importCourseWithMaterial.mockResolvedValue({ course: { id: "one" }, material: { id: "first" } });
  fixture.uploadCourseMaterial.mockImplementation(async (_id, file: File) => ({ material: { id: file.name } }));
  render(<Harness />);
  const picker = screen.getByLabelText("Choose courseware file");
  expect(picker).toHaveAttribute("multiple");
  const files = Array.from({ length: 8 }, (_, index) => new File([String(index)], `lecture-${index}.txt`));
  fireEvent.change(picker, { target: { files } });
  await waitFor(() => expect(fixture.navigate).toHaveBeenCalledExactlyOnceWith("/courses/one?material=first"));
  expect(fixture.importCourseWithMaterial).toHaveBeenCalledTimes(1);
  expect(fixture.uploadCourseMaterial.mock.calls.map(([id, file]) => [id, file])).toEqual(files.slice(1).map(file => ["one", file]));
});

it("preserves partial receipts and retries only the failed file in the existing course", async () => {
  fixture.importCourseWithMaterial.mockResolvedValue({ course: { id: "one" }, material: { id: "first" } });
  fixture.uploadCourseMaterial.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce({ material: { id: "second" } });
  render(<Harness />);
  const files = [new File(["first"], "first.txt"), new File(["retry"], "second.txt")];
  fireEvent.change(screen.getByLabelText("Choose courseware file"), { target: { files } });
  expect(await screen.findByRole("link", { name: "Open imported materials" })).toHaveAttribute("href", "/courses/one?material=first");
  expect(screen.getByRole("alert")).toHaveTextContent("second.txt");
  expect(fixture.navigate).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "retry" }));
  await waitFor(() => expect(fixture.navigate).toHaveBeenCalledWith("/courses/one?material=second"));
  expect(fixture.importCourseWithMaterial).toHaveBeenCalledTimes(1);
  expect(fixture.uploadCourseMaterial.mock.calls.map(([id, file]) => [id, file])).toEqual([["one", files[1]], ["one", files[1]]]);
});

it("P1-07 rejects an invalid file anywhere in a batch before invoking any import", async () => {
  await fc.assert(fc.asyncProperty(fc.integer({ min: 1, max: 7 }), fc.nat(6),
    fc.constantFrom("oversize", "unsupported", "empty"), async (count, position, kind) => {
      vi.clearAllMocks();
      const surface = render(<Harness />);
      try {
        const files = Array.from({ length: count }, (_, i) => new File(["text"], `讲义-${i}.txt`));
        const invalid = new File([kind === "empty" ? "" : "x"], kind === "unsupported" ? "example.exe" : "example.pdf");
        if (kind === "oversize") Object.defineProperty(invalid, "size", { value: 25 * 1024 * 1024 + 1 });
        files.splice(position % (files.length + 1), 0, invalid);
        fireEvent.change(screen.getByLabelText("Choose courseware file"), { target: { files } });
        expect(await screen.findByRole("alert")).toBeVisible();
        expect(fixture.importCourseWithMaterial).not.toHaveBeenCalled();
        expect(fixture.uploadCourseMaterial).not.toHaveBeenCalled();
        expect(fixture.createCourse).not.toHaveBeenCalled();
        expect(fixture.navigate).not.toHaveBeenCalled();
      } finally { surface.unmount(); }
    }), { numRuns: 18, seed: 107 });
});

it("P1-21 preserves a failed batch without an empty course and creates one course when retry succeeds", async () => {
  await fc.assert(fc.asyncProperty(fc.integer({ min: 1, max: 8 }), fc.boolean(), async (count, interrupted) => {
    vi.clearAllMocks();
    fixture.importCourseWithMaterial.mockReset();
    if (interrupted) fixture.importCourseWithMaterial.mockRejectedValueOnce(new Error("Disconnected"));
    else for (let i = 0; i < count; i++) {
      fixture.importCourseWithMaterial.mockResolvedValueOnce({ course: null, material: { status: "failed", reason: "corrupt" } });
    }
    fixture.importCourseWithMaterial.mockResolvedValueOnce({ course: { id: "retried" }, material: { id: "first", status: "ready" } });
    fixture.uploadCourseMaterial.mockImplementation(async (_id, file: File) => ({ material: { id: file.name } }));
    const surface = render(<Harness />);
    try {
      const files = Array.from({ length: count }, (_, i) => new File([String(i)], `unit-${i}.txt`));
      const picker = screen.getByLabelText("Choose courseware file");
      fireEvent.change(picker, { target: { files } });
      expect(await screen.findByRole("alert")).toBeVisible();
      expect(fixture.navigate).not.toHaveBeenCalled();
      expect(fixture.createCourse).not.toHaveBeenCalled();
      expect(fixture.uploadCourseMaterial).not.toHaveBeenCalled();
      const corrected = interrupted ? files : files.map(file => new File(["readable"], file.name));
      if (interrupted) fireEvent.click(screen.getByRole("button", { name: "retry" }));
      else fireEvent.change(picker, { target: { files: corrected } });
      await waitFor(() => expect(fixture.navigate).toHaveBeenCalledWith("/courses/retried?material=first"));
      expect(fixture.uploadCourseMaterial.mock.calls.map(([id, file]) => [id, file])).toEqual(corrected.slice(1).map(file => ["retried", file]));
      expect(fixture.importCourseWithMaterial).toHaveBeenCalledTimes(interrupted ? 2 : count + 1);
      if (interrupted) expect(fixture.importCourseWithMaterial.mock.calls[0][2]).toBe(fixture.importCourseWithMaterial.mock.calls[1][2]);
    } finally { surface.unmount(); }
  }), { numRuns: 10, seed: 121 });
});
