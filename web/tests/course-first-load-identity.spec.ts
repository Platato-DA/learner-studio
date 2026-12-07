import { beforeEach, expect, it, vi } from "vitest";

// The reported failure: a course page asks for its data before
// `/api/auth/status` has answered, that answer then names the very session the
// request was already made under, and the request is thrown away as "the
// active account changed". `vi.resetModules()` keeps each case at a cold start.
const fixture = vi.hoisted(() => ({ fetch: vi.fn() }));

vi.mock("@/shared/api/client", () => ({
  apiFetch: fixture.fetch,
  apiUrl: (path: string) => path,
}));

const response = (value: unknown) => ({ ok: true, json: async () => value }) as Response;

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/courses?dt_workspace=study");
});

it("keeps the course list requested before the first identity answer", async () => {
  const { listCourses } = await import("@/lib/courses-api");
  const { updateRecoveryPrincipal } = await import("@/lib/recovery-principal");

  let finish!: (value: Response) => void;
  fixture.fetch.mockReturnValue(new Promise<Response>((resolve) => { finish = resolve; }));

  const pending = listCourses({ force: true });
  // `/api/auth/status` lands while the list is in flight.
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: "a" });
  finish(response({ courses: [{ id: "sample", name: "Sample course" }] }));

  await expect(pending).resolves.toEqual([
    expect.objectContaining({ id: "sample", name: "Sample course" }),
  ]);
});

it("still discards a late list when the account really changes", async () => {
  const { listCourses } = await import("@/lib/courses-api");
  const { updateRecoveryPrincipal } = await import("@/lib/recovery-principal");

  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: "a" });
  let finish!: (value: Response) => void;
  fixture.fetch.mockReturnValue(new Promise<Response>((resolve) => { finish = resolve; }));

  const pending = listCourses({ force: true });
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: "b" });
  finish(response({ courses: [{ id: "private-a", name: "Private course A" }] }));

  await expect(pending).rejects.toThrow("active account changed");
});
