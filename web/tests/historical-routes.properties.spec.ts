import { readdirSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import fc from "fast-check";
import { unstable_getResponseFromNextConfig } from "next/experimental/testing/server";
import { normalizeAppPath } from "next/dist/shared/lib/router/utils/app-paths";
import { getRouteRegex } from "next/dist/shared/lib/router/utils/route-regex";
import { NextRequest } from "next/server";
import { expect, it, vi } from "vitest";

import WatchingPage from "@/app/(workspace)/learning/watching/page";
import { legacySettingsDestination } from "@/features/settings/navigation/settings-pages";
import { SETTINGS_ALIASES } from "@/features/settings/navigation/settings-nav";
import { courseWorkbenchHref, studyLibraryHref } from "@/lib/study-desk-routes";
import { courseScope, scopedCourseId, studioConversationHref, studioReturnPath } from "@/lib/studio-conversation";
import { proxy } from "../proxy";

const navigate = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ redirect: (url: string) => { navigate(url); } }));
const origin = "http://localhost:3000";
const word = fc.stringMatching(/^[a-zA-Z0-9_-]{1,14}$/);
const value = fc.array(fc.constantFrom("a", " ", "é", "文", "&", "+", "#", "/", "%"), { minLength: 1, maxLength: 9 }).map(parts => parts.join(""));
const nodeRequire = createRequire(path.resolve("package.json"));
const config = nodeRequire(path.resolve("next.config.js"));
const appPages = readdirSync(path.resolve("app"), { recursive: true, encoding: "utf8" })
  .filter(file => /(?:^|[/\\])page\.tsx$/.test(file))
  .map(file => getRouteRegex(normalizeAppPath("/" + file.replaceAll("\\", "/").replace(/\.tsx$/, ""))).re);
const exists = (pathname: string) => appPages.some(route => route.test(pathname));
const request = (url: URL, method = "GET") => proxy(new NextRequest(url, { method, headers: { host: "localhost:3000" } }));

it("P1-02/P2-13 use one real course container and retain its identity through the desk, canvas and chat URLs", () => {
  fc.assert(fc.property(word, word, value, value, fc.constantFrom("GET", "HEAD"), (id, workspace, note, fragment, method) => {
    const query = new URLSearchParams({ dt_workspace: workspace, note });
    for (const [old, canonical] of [["/study-desk", "/courses"], ["/study-desk/" + encodeURIComponent("course:" + id), "/courses/" + id]]) {
      const response = request(new URL(old + "?" + query, origin), method);
      expect(response.status).toBe(307);
      const destination = new URL(response.headers.get("location")!);
      expect(destination.pathname).toBe(canonical);
      expect(exists(destination.pathname)).toBe(true);
      expect([...destination.searchParams]).toEqual([...query]);
    }
    const library = new URL(studyLibraryHref("course:" + id, workspace, note), origin);
    expect([library.pathname, library.searchParams.get("conversation")]).toEqual(["/courses/" + id, note]);
    const workbench = new URL(courseWorkbenchHref(id, workspace), origin);
    expect(request(workbench, method).headers.get("location")).toBeNull();
    for (const embedded of [false, true]) {
      const conversation = new URL(studioConversationHref({ workspace, scope: courseScope(id), embedded }), origin);
      expect(exists(conversation.pathname)).toBe(true);
      expect(conversation.pathname).toBe(embedded ? "/studio" : "/chat");
      expect(scopedCourseId(conversation.searchParams.get("scope")!)).toBe(id);
      expect(conversation.searchParams.get("course")).toBe(id);
      expect(conversation.searchParams.get("dt_workspace")).toBe(workspace);
    }
    library.hash = fragment;
    const back = new URL(studioReturnPath(library.pathname + library.search + library.hash)!, origin);
    expect([back.pathname, back.searchParams.get("conversation"), back.hash]).toEqual([library.pathname, note, library.hash]);
  }), { numRuns: 36 });
});

it("P0-04/P1-20 resolve historical model aliases and unknown keys with encoded fragments and current profile scope", () => {
  fc.assert(fc.property(word, value, value, (unknown, profile, workspace) => {
    const root = new URLSearchParams({ dt_workspace: workspace, profile: "older" });
    for (const [key, expected] of [...Object.entries(SETTINGS_ALIASES), ["unknown-" + unknown, "general"]]) {
      const fragment = "#" + encodeURIComponent(key) + "?" + new URLSearchParams({ profile });
      const target = new URL(legacySettingsDestination(fragment, "?" + root), origin);
      expect(target.pathname).toBe("/settings/" + expected);
      expect(target.searchParams.get("profile")).toBe(profile);
      expect(target.searchParams.get("dt_workspace")).toBe(workspace);
      expect(exists(target.pathname)).toBe(true);
    }
  }), { numRuns: 24 });
});

it("P2-09/P2-16 resolve every retired generation landing and old journal or watching bookmark to the correct student destination", async () => {
  const retired = [
    ["/partners", "/chat"], ["/co-writer", "/chat"], ["/agents", "/chat"],
    ["/admin/users", "/settings"], ["/space/mcp", "/settings"], ["/space/cli-apps", "/settings"],
    ["/learning/mastery", "/studio/plan"], ["/mastery", "/studio/plan"],
    ["/learning/books", "/courses"], ["/books", "/courses"],
  ];
  await fc.assert(fc.asyncProperty(word, value, fc.boolean(), async (workspace, label, nested) => {
    const query = new URLSearchParams({ dt_workspace: workspace, q: label });
    for (const [old, canonical] of [...retired.map(([old, destination]) => [old + (nested ? "/saved-" + workspace : ""), destination]), ["/learning/journal", "/space/journal"]]) {
      const response = await unstable_getResponseFromNextConfig({ url: origin + old + "?" + query, nextConfig: config });
      expect(response.status, old).toBe(307);
      const target = new URL(response.headers.get("location")!);
      expect(target.pathname).toBe(canonical);
      expect(exists(target.pathname)).toBe(true);
      expect([...target.searchParams]).toEqual([...query]);
    }
    await WatchingPage({ searchParams: Promise.resolve(Object.fromEntries(query)) });
    const watching = new URL(navigate.mock.lastCall![0], origin);
    expect(watching.pathname).toBe("/learning/reading");
    expect([...watching.searchParams]).toEqual([...query]);
    expect(exists(watching.pathname)).toBe(true);
    for (const orphan of ["/avatar-preview", "/history"]) {
      expect(exists(orphan)).toBe(false);
      const response = await unstable_getResponseFromNextConfig({ url: origin + orphan + "?" + query, nextConfig: config });
      expect(response.headers.has("location")).toBe(false);
    }
  }), { numRuns: 10 });
});
