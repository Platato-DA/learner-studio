import { beforeEach, expect, it, vi } from "vitest";

type Deferred = {
  resolve: (value: Response) => void;
  reject: (error: unknown) => void;
  promise: Promise<Response>;
};

function deferred(): Deferred {
  let resolve!: (value: Response) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<Response>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { resolve, reject, promise };
}

function response(ok = true, detail = "", status?: number): Response {
  return {
    ok,
    status: status ?? (ok ? 200 : 500),
    json: async () => ({ detail }),
  } as Response;
}

async function loadModule() {
  vi.resetModules();
  return await import("@/context/ui-preferences");
}

beforeEach(() => {
  localStorage.clear();
  document.documentElement.className = "";
});

it("serializes rapid same-field writes so the last click is the final backend write", async () => {
  const { updateUiPreference } = await loadModule();
  const calls: Array<{ body: string; gate: Deferred }> = [];
  const fetcher = vi.fn(async (_url: unknown, init?: RequestInit) => {
    const gate = deferred();
    calls.push({ body: String(init?.body), gate });
    return gate.promise;
  }) as never;

  const first = updateUiPreference("theme", "dark", "snow", { fetcher });
  const second = updateUiPreference("theme", "glass", "dark", { fetcher });
  await vi.waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0].body).toBe(JSON.stringify({ theme: "dark" }));
  expect(calls).toHaveLength(1);

  calls[0].gate.resolve(response());
  await vi.waitFor(() => expect(calls).toHaveLength(2));
  expect(calls[1].body).toBe(JSON.stringify({ theme: "glass" }));
  calls[1].gate.resolve(response());
  await Promise.all([first, second]);
  expect(localStorage.getItem("deeptutor-theme")).toBe("glass");
  expect(document.documentElement).toHaveClass("dark", "theme-glass");
});

it("rolls back the final failed intent and exposes the backend error", async () => {
  const { updateUiPreference } = await loadModule();
  localStorage.setItem("deeptutor-theme", "snow");
  const fetcher = vi.fn(async () => response(false, "interface.json is read-only")) as never;

  await expect(
    updateUiPreference("theme", "dark", "snow", { fetcher }),
  ).rejects.toThrow("interface.json is read-only");
  expect(localStorage.getItem("deeptutor-theme")).toBe("snow");
  expect(document.documentElement).toHaveClass("theme-snow");
  expect(document.documentElement).not.toHaveClass("dark");
});

it("does not let an older failed write roll back a newer in-flight choice", async () => {
  const { updateUiPreference } = await loadModule();
  const gates: Deferred[] = [];
  const fetcher = vi.fn(async () => {
    const gate = deferred();
    gates.push(gate);
    return gate.promise;
  }) as never;

  const first = updateUiPreference("theme", "dark", "snow", { fetcher }).catch((error) => error);
  const second = updateUiPreference("theme", "glass", "dark", { fetcher });
  await vi.waitFor(() => expect(gates).toHaveLength(1));
  gates[0].reject(new Error("offline"));
  await vi.waitFor(() => expect(gates).toHaveLength(2));
  gates[1].resolve(response());
  await second;
  await first;
  expect(localStorage.getItem("deeptutor-theme")).toBe("glass");
  expect(document.documentElement).toHaveClass("theme-glass");
});

it("keeps the local choice on HTTP 401 with keepLocalOnUnauthorized and rebases rollback onto it", async () => {
  const { updateUiPreference } = await loadModule();
  localStorage.setItem("deeptutor-theme", "snow");
  const calls: Array<{ body: string; gate: Deferred }> = [];
  const fetcher = vi.fn(async (_url: unknown, init?: RequestInit) => {
    const gate = deferred();
    calls.push({ body: String(init?.body), gate });
    return gate.promise;
  }) as never;

  const first = updateUiPreference("theme", "dark", "snow", {
    fetcher,
    keepLocalOnUnauthorized: true,
  });
  const second = updateUiPreference("theme", "glass", "dark", {
    fetcher,
    keepLocalOnUnauthorized: true,
  }).catch((error) => error);
  await vi.waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0].body).toBe(JSON.stringify({ theme: "dark" }));

  calls[0].gate.resolve(response(false, "unauthorized", 401));
  await expect(first).resolves.toBeUndefined();
  expect(localStorage.getItem("deeptutor-theme")).toBe("glass");

  await vi.waitFor(() => expect(calls).toHaveLength(2));
  calls[1].gate.resolve(response(false, "interface.json is read-only", 500));
  const failure = await second;
  expect(failure).toBeInstanceOf(Error);
  expect((failure as Error).message).toBe("interface.json is read-only");
  expect(localStorage.getItem("deeptutor-theme")).toBe("dark");
  expect(document.documentElement).toHaveClass("dark");
  expect(document.documentElement).not.toHaveClass("theme-glass");
  expect(document.documentElement).not.toHaveClass("theme-snow");
});

it("still rolls back and rejects on HTTP 500 even with keepLocalOnUnauthorized", async () => {
  const { updateUiPreference } = await loadModule();
  localStorage.setItem("deeptutor-theme", "snow");
  const fetcher = vi.fn(async () => response(false, "interface.json is read-only", 500)) as never;

  await expect(
    updateUiPreference("theme", "dark", "snow", {
      fetcher,
      keepLocalOnUnauthorized: true,
    }),
  ).rejects.toThrow("interface.json is read-only");
  expect(localStorage.getItem("deeptutor-theme")).toBe("snow");
  expect(document.documentElement).toHaveClass("theme-snow");
  expect(document.documentElement).not.toHaveClass("dark");
});

it("still rolls back and rejects on a network failure even with keepLocalOnUnauthorized", async () => {
  const { updateUiPreference } = await loadModule();
  localStorage.setItem("deeptutor-theme", "snow");
  const fetcher = vi.fn(async () => {
    throw new TypeError("fetch failed");
  }) as never;

  await expect(
    updateUiPreference("theme", "dark", "snow", {
      fetcher,
      keepLocalOnUnauthorized: true,
    }),
  ).rejects.toThrow("fetch failed");
  expect(localStorage.getItem("deeptutor-theme")).toBe("snow");
  expect(document.documentElement).toHaveClass("theme-snow");
  expect(document.documentElement).not.toHaveClass("dark");
});

it("still rolls back and rejects on HTTP 401 when the option is absent", async () => {
  const { updateUiPreference } = await loadModule();
  localStorage.setItem("deeptutor-theme", "snow");
  const fetcher = vi.fn(async () => response(false, "unauthorized", 401)) as never;

  await expect(
    updateUiPreference("theme", "dark", "snow", { fetcher }),
  ).rejects.toThrow("unauthorized");
  expect(localStorage.getItem("deeptutor-theme")).toBe("snow");
  expect(document.documentElement).toHaveClass("theme-snow");
  expect(document.documentElement).not.toHaveClass("dark");
});

it("still rolls back and rejects on HTTP 401 when the option is explicitly undefined", async () => {
  const { updateUiPreference } = await loadModule();
  localStorage.setItem("deeptutor-theme", "snow");
  const fetcher = vi.fn(async () => response(false, "unauthorized", 401)) as never;

  await expect(
    updateUiPreference("theme", "dark", "snow", {
      fetcher,
      keepLocalOnUnauthorized: undefined,
    }),
  ).rejects.toThrow("unauthorized");
  expect(localStorage.getItem("deeptutor-theme")).toBe("snow");
  expect(document.documentElement).toHaveClass("theme-snow");
  expect(document.documentElement).not.toHaveClass("dark");
});
