import { expect, test, type Page } from "@playwright/test";

import {
  N12_CORE_ROUTES,
  N12_DRAWER_STATIC_ENTRIES,
  N12_DRAWER_STATIC_LINK_LIMIT,
  N12_RETIRED_REDIRECTS,
} from "../n12-navigation-contract";

const viewports = [
  ["desktop", { width: 1440, height: 900 }],
  ["mobile-390x844", { width: 390, height: 844 }],
] as const;

function jsonForApi(pathname: string): unknown {
  if (pathname === "/api/auth/status") {
    return {
      enabled: false,
      authenticated: true,
      user_id: "n12-user",
      username: "n12-user",
      role: "admin",
      is_admin: true,
      learning_policy: null,
    };
  }
  if (pathname === "/api/settings") {
    const emptyServices = Object.fromEntries(
      [
        "llm",
        "task",
        "embedding",
        "search",
        "tts",
        "stt",
        "imagegen",
        "videogen",
      ].map((service) => [
        service,
        { active_profile_id: null, active_model_id: null, profiles: [] },
      ]),
    );
    return {
      ui: {
        theme: "light",
        language: "en",
        response_language: "en",
        chat_response_timeout: 120,
        code_block_theme: "github",
        code_block_show_line_numbers: true,
        code_block_wrap_long_lines: true,
      },
      catalog: { version: 1, connections: [], services: emptyServices },
      providers: {},
      connection_targets: [],
    };
  }
  if (pathname === "/api/settings/ui") {
    return {
      theme: "light",
      language: "en",
      response_language: "en",
      chat_response_timeout: 120,
      code_block_theme: "github",
      code_block_show_line_numbers: true,
      code_block_wrap_long_lines: true,
    };
  }
  if (pathname === "/api/settings/draft") return { draft: null };
  if (pathname === "/api/settings/readiness") {
    return {
      schema_version: "deeptutor.settings-readiness/v2",
      ok: true,
      summary: {},
      rows: [],
      notices: [],
    };
  }
  if (pathname === "/api/system/status" || pathname === "/api/system/runtime") {
    return { backend: { status: "online" }, worker_count: 1 };
  }
  if (pathname.endsWith("/options") || pathname.includes("/llm/options")) {
    return { options: [] };
  }
  if (pathname.includes("/capabilities")) return { capabilities: [] };
  if (pathname === "/api/settings/studio-setup") return { completed: true, configured: false, intent: null, providers: [] };
  if (pathname === "/api/settings/workspace/registrations") return { workspaces: [] };
  if (pathname === "/api/settings/workspace/resources") return { skills: [], mcp: [], knowledge_bases: [] };
  if (pathname === "/api/capabilities/registered") return { capabilities: [] };
  if (pathname === "/api/settings/llm-options") return { options: [] };
  if (pathname === "/api/knowledge-bases/list") return [];
  if (pathname === "/api/partners" || pathname === "/api/partner-groups") return [];
  if (pathname === "/api/task-board") return { cards: [], canvas_positions: {}, session_links: [], colors: { todo: "#2563eb", doing: "#a16207", done: "#15803d" }, revision: 0 };
  if (pathname === "/api/learner/sample-spaces") return { samples: [] };
  if (pathname === "/api/learner/doubts") return { items: [] };
  if (pathname === "/api/learner/agenda") return { workspace_id: "", today: "2026-01-01", week_ends: "2026-01-08", tasks: [] };
  if (pathname === "/api/question-notebook/practice/summary") return { total: 0, mistakes: 0, due: 0, overdue: 0, reviewed_today: 0, next_due_at: null, day_end: 0, timezone: "UTC" };
  if (pathname === "/api/question-notebook/practice/queue") return [];
  if (pathname === "/api/dashboard/learning-index") return { generated_at: 0, workspaces: [], items: [] };
  if (pathname.startsWith("/api/dashboard/learning-library/")) {
    return { items: [], unavailable_workspaces: [], can_create: true };
  }
  if (pathname === "/api/learner/retrospective") {
    return {
      week_start: "2026-01-05",
      week_end: "2026-01-11",
      timezone: "UTC",
      days: [],
      activity_dates: [],
      independent_cleared: 0,
      independent_attempts: 0,
      assisted_attempts: 0,
      unknown_conditions: 0,
      review_count: 0,
      due_plan_items: 0,
      completed_plan_items: 0,
      coverage: [],
      reasons: [],
      untagged_mistakes: 0,
      mistakes: [],
      suggestions: [],
    };
  }
  if (pathname === "/api/learner/study-methods") return { teaching_style: "explain", cards: [] };
  if (pathname === "/api/auth/profile/learner-profile") return { learner_profile: null };
  if (pathname === "/api/learner/study-activity") return { activity_dates: [] };
  if (pathname.startsWith("/api/learner/study-plan/")) {
    return {
      course_id: "course_n12",
      course_name: "Course",
      generated_at: "2026-01-01T00:00:00Z",
      plan_version: "empty",
      timezone: "UTC",
      exam: null,
      basis: { has_syllabus: false, has_weights: false, has_mastery: false },
      items: [],
      notes: [],
    };
  }
  if (pathname === "/api/courses/resource-candidates") return { candidates: {} };
  if (/^\/api\/courses\/[^/]+\/state$/.test(pathname)) {
    return {
      course: { id: "course_n12", name: "Course", status: "active", resources: [], syllabus: [] },
      resources: [],
      materials: { count: 0, path: "course-materials/course_n12/" },
      sessions: { active: 0, archived: 0, recent: [] },
      mastery: { paths: [] },
      question_bank: { total: 0, wrong: 0, weak_categories: [] },
      reading: { workspaces: [] },
      syllabus: { total: 0, covered: 0, next: null, units: [] },
    };
  }
  if (pathname === "/api/learner/today") {
    return {
      today: "2026-01-01",
      timezone: "UTC",
      courses: [],
      totals: {
        courses: 0,
        open_tasks: 0,
        due_today: 0,
        to_review: 0,
        exams_this_week: 0,
      },
      window: { starts: "2026-01-01", ends: "2026-01-08" },
    };
  }
  if (pathname === "/api/courses") return { courses: [] };
  if (pathname === "/api/sessions") return { sessions: [] };
  if (pathname === "/api/manual-study/summary") {
    return {
      stats: {
        attempt_count: 0,
        exercise_count: 0,
        due_count: 0,
        notes_count: 0,
        today_count: 0,
      },
      counts_complete: {},
      errors: [],
      due: [],
      recent_attempts: [],
      recent_notes: [],
    };
  }
  if (
    pathname === "/api/manual-study/exercises" ||
    pathname === "/api/manual-study/attempts" ||
    pathname === "/api/manual-study/search"
  ) {
    return { items: [], total: 0, complete: true };
  }
  return {};
}

/**
 * The gate is hermetic: the only network it may use is the loopback Next
 * instance named by WEB_BASE_URL/baseURL. API reads receive empty deterministic
 * shapes; writes never leave the browser context and no model provider is ever
 * contacted.
 */
async function installHermeticLoopback(page: Page) {
  await page.addInitScript(() => {
    localStorage.setItem("deeptutor-language", "en");
  });
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const loopback =
      url.hostname === "127.0.0.1" ||
      url.hostname === "localhost" ||
      url.hostname === "[::1]";
    if (!loopback) return route.abort("blockedbyclient");
    if (url.pathname.startsWith("/api/")) {
      if (!["GET", "HEAD"].includes(request.method())) {
        return route.fulfill({ status: 204, body: "" });
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(jsonForApi(url.pathname)),
      });
    }
    return route.continue();
  });
}

async function expectOneVisibleCurrent(page: Page, path: string) {
  const current = page.locator('[aria-current="page"]:visible');
  await expect(
    current,
    `${path} should expose exactly one visible current navigation item`,
  ).toHaveCount(1, { timeout: 10_000 });
}

for (const [viewportName, viewport] of viewports) {
  test.describe(`N12 navigation ${viewportName}`, () => {
    test.use({ viewport });

    for (const route of N12_CORE_ROUTES) {
      test(`${route.path} has exactly one visible aria-current`, async ({ page }) => {
        await installHermeticLoopback(page);
        await page.goto(route.path, { waitUntil: "domcontentloaded" });

        if (route.nav === "settings") {
          await expect(page.locator("[data-settings-shell]")).toBeVisible();
          if (viewportName.startsWith("mobile")) {
            await page
              .getByRole("button", { name: "Settings sections", exact: true })
              .click();
            const dialog = page.getByRole("dialog", { name: "Settings" });
            await expect(dialog).toBeVisible();
            await expect(
              dialog.locator('[aria-current="page"]:visible'),
            ).toHaveCount(1);
          } else {
            const sections = page.getByRole("navigation", {
              name: "Settings sections",
              exact: true,
            });
            await expect(
              sections.locator('[aria-current="page"]:visible'),
            ).toHaveCount(1);
          }
          return;
        }

        if (route.nav === "primary") {
          await expectOneVisibleCurrent(page, route.path);
          return;
        }

        // Utility/library sections intentionally have no primary Today/Courses/
        // Tasks owner in the Wave 4 IA. Their single current marker lives in
        // the static studio drawer, so open that navigation surface before
        // counting it.
        await page.getByRole("button", { name: "More", exact: true }).click();
        const drawer = page.locator("#app-navigation");
        await expect(drawer).toBeVisible();
        await expect(
          drawer.locator('[data-nav-entry][aria-current="page"]:visible'),
          `${route.path} should expose exactly one visible current drawer item`,
        ).toHaveCount(1, { timeout: 10_000 });
      });
    }
  });
}

test("N12 drawer static navigation has no duplicate href and stays within budget", async ({
  page,
}) => {
  await installHermeticLoopback(page);
  await page.goto("/studio", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "More", exact: true }).click();
  const drawer = page.locator("#app-navigation");
  await expect(drawer).toBeVisible();

  const entries = await drawer
    .locator("[data-nav-entry][href]:visible")
    .evaluateAll((links) =>
      links.map((link) => [
        (link as HTMLElement).dataset.navEntry ?? "",
        (link as HTMLAnchorElement).getAttribute("href") ?? "",
      ]),
    );
  expect(entries).toEqual(N12_DRAWER_STATIC_ENTRIES);
  const hrefs = await drawer
    .locator("[data-nav-entry][href]:visible")
    .evaluateAll((links) =>
      links.map((link) => (link as HTMLAnchorElement).getAttribute("href") ?? ""),
    );
  expect(hrefs.length).toBeGreaterThan(0);
  expect(hrefs.length).toBeLessThanOrEqual(N12_DRAWER_STATIC_LINK_LIMIT);
  expect(new Set(hrefs).size).toBe(hrefs.length);
});

for (const redirect of N12_RETIRED_REDIRECTS) {
  test(`N12 retired route ${redirect.from} redirects`, async ({ page }) => {
    await installHermeticLoopback(page);
    await page.goto(redirect.from, { waitUntil: "domcontentloaded" });
    await expect(page).toHaveURL(redirect.pathPattern, { timeout: 10_000 });
  });
}

test("N12 unknown settings sections redirect to general", async ({ page }) => {
  await installHermeticLoopback(page);
  await page.goto("/settings/definitely-unknown", {
    waitUntil: "domcontentloaded",
  });
  await expect(page).toHaveURL(/\/settings\/general(?:\?|$)/, {
    timeout: 10_000,
  });
});
