import { createRequire } from "node:module";
import path from "node:path";

import { NextRequest } from "next/server";
import { expect, it } from "vitest";

import { proxy } from "../proxy";

const nodeRequire = createRequire(path.join(process.cwd(), "package.json"));

function response(pathname: string, headers?: Record<string, string>) {
  return proxy(new NextRequest("http://localhost:3000" + pathname, {
    headers: { host: "localhost:3000", ...headers },
  }));
}

it("redirects the root and leaves query-sensitive study navigation out of path redirects", async () => {
  const nextConfig = nodeRequire(path.resolve(process.cwd(), "next.config.js"));
  const redirects = await nextConfig.redirects();
  expect(redirects[0]).toEqual({ source: "/", destination: "/studio", permanent: false });
  expect(redirects.some((entry: { source: string }) => entry.source === "/learning/today")).toBe(false);
});

it("preserves the scope on a bare document request and opens qualified practice and notebook views", () => {
  for (const suffix of ["", "?dt_workspace=scope-a"]) {
    const redirected = response("/learning/today" + suffix);
    expect(redirected.status).toBe(307);
    expect(redirected.headers.get("location")).toBe("http://localhost:3000/studio" + suffix);
  }
  for (const query of ["view=note&dt_workspace=scope-a", "status=all&view=library", "view=practice"]) {
    expect(response("/learning/today?" + query).headers.has("location")).toBe(false);
  }
});

it("never caches a studio redirect for a query-independent RSC page shell", () => {
  for (const req of [
    response("/learning/today", { RSC: "1", "Next-Router-Prefetch": "1" }),
    response("/learning/today?_rsc=cache-key"),
    response("/learning/today?view=library", { RSC: "1" }),
  ]) {
    expect(req.status).toBe(200);
    expect(req.headers.has("location")).toBe(false);
  }
});


it("keeps explicit workbench documents and RSC requests in Study Desk while old course bookmarks redirect", () => {
  for (const query of ["?view=desk", "?view=desk&_rsc=preload", "?_rsc=preload"]) {
    expect(response("/study-desk/course%3Alogic" + query).headers.get("location")).toBeNull();
  }
  expect(response("/study-desk/course%3Alogic", { rsc: "1" }).headers.get("location")).toBeNull();
  const old = response("/study-desk/course%3Alogic?dt_workspace=study");
  expect(old.status).toBe(307);
  expect(new URL(old.headers.get("location")!).pathname).toBe("/courses/logic");
  expect(old.headers.get("cache-control")).toContain("no-store");
});
