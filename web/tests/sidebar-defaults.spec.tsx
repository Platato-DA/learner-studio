// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { beforeEach, expect, it } from "vitest";
import {
  readNavLayout,
  writeNavLayout,
  resolveNavLayout,
} from "@/lib/sidebar-layout";
import {
  PRIMARY_NAV_HREFS,
  DEFAULT_COLLAPSED_NAV,
  SECONDARY_NAV,
  isNavActive,
  navVisibleUnderPolicy,
} from "@/components/sidebar/nav-entries";

beforeEach(() => localStorage.clear());

it("new profiles start with today, courses and tasks while optional tools remain reachable", () => {
  expect(readNavLayout()).toBeNull();
  const resolved = resolveNavLayout(
    PRIMARY_NAV_HREFS,
    readNavLayout(),
    DEFAULT_COLLAPSED_NAV
  );
  expect(resolved.visible).toEqual(["/studio", "/courses", "/tasks"]);
  // /learning/today is no longer a sidebar destination: the studio home owns
  // Today, and the manual-study subviews stay reachable through Review plan.
  expect(resolved.collapsed).toEqual([
    "/chat", "/knowledge-bases", "/learning", "/notebooks",
    "/learning/practice", "/space/chat-history", "/space", "/kanban",
  ]);
  expect([...resolved.visible, ...resolved.collapsed]).toEqual(PRIMARY_NAV_HREFS);
  expect(resolved.customized).toBe(false);
  expect(SECONDARY_NAV.map(item => item.href)).toEqual(["/settings"]);
});

it("only the most specific destination is active and new libraries retain policy restrictions", () => {
  expect(isNavActive("/learning/practice", "/learning")).toBe(false);
  expect(isNavActive("/learning/practice", "/learning/practice")).toBe(true);
  expect(isNavActive("/learning/mastery/path", "/learning")).toBe(true);
  expect(isNavActive("/space/chat-history", "/space")).toBe(false);
  expect(isNavActive("/space/chat-history", "/space/chat-history")).toBe(true);
  expect(isNavActive("/learning-other", "/learning")).toBe(false);
  expect(navVisibleUnderPolicy("/knowledge-bases", ["chat"])).toBe(false);
  expect(navVisibleUnderPolicy("/notebooks", ["reading"])).toBe(false);
  expect(navVisibleUnderPolicy("/knowledge-bases", null)).toBe(true);
});

it("storage round trips an intentionally expanded layout without reapplying defaults", () => {
  writeNavLayout({ order: PRIMARY_NAV_HREFS, collapsed: [] });
  expect(readNavLayout()).toEqual({ order: PRIMARY_NAV_HREFS, collapsed: [] });
  expect(
    resolveNavLayout(PRIMARY_NAV_HREFS, readNavLayout(), DEFAULT_COLLAPSED_NAV)
      .collapsed
  ).toEqual([]);
});
