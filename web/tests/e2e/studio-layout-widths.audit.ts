import { expect, test, type Locator, type Page } from "@playwright/test";
import fc from "fast-check";
import { emptyTaskBoard } from "./fixtures/task-board";

const width = fc.integer({ min: 951, max: 1599 });
const boundaryWidths: [number][] = [[1024], [1279], [1280], [1440]];
const course = { id: "statistics", name: "Statistics", status: "active", resources: [], syllabus: [] };
const cards = Array.from({ length: 6 }, (_, index) => ({
  id: "layout-" + index,
  title: index % 2 ? "Revisit the confidence interval" : "Compare the two examples ".repeat(5),
  note: index % 2 ? "" : "Write down which step changes and why. ".repeat(12),
  kind: index % 2 ? "task" : "idea",
  status: "todo",
  archived: false,
  created_at: new Date(Date.UTC(2026, 0, index + 1)).toISOString(),
}));

// Only the API responses are fixtures. The app, transforms, media queries and
// getBoundingClientRect() results all come from the loaded production pages.
async function installLayoutFixture(page: Page, fresh = false) {
  await page.addInitScript(() => {
    localStorage.setItem("deeptutor-theme", "dark");
    localStorage.setItem("deeptutor-language", "en");
  });
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    const responses: Record<string, unknown> = {
      "/api/auth/status": { enabled: false, authenticated: true, role: "admin" },
      "/api/settings": { ui: { theme: "dark", language: "en" }, catalog: { version: 1, connections: [], services: {} } },
      "/api/settings/ui": { theme: "dark", language: "en", response_language: "en" },
      "/api/settings/studio-setup": { completed: true, configured: false, intent: null, providers: [] },
      "/api/settings/workspace/registrations": { workspaces: [] },
      "/api/settings/workspace/resources": { skills: [], mcp: [], knowledge_bases: [] },
      "/api/capabilities/registered": { capabilities: [] },
      "/api/settings/llm-options": { options: [] },
      "/api/knowledge-bases/list": [],
      "/api/partners": [],
      "/api/partner-groups": [],
      "/api/courses": { courses: fresh ? [] : [course] },
      "/api/task-board": { ...emptyTaskBoard, cards: fresh ? [] : cards },
      "/api/sessions": { sessions: [{
        session_id: "recent-layout-session", title: "Compare the examples", message_count: 2,
        updated_at: 10, preferences: { course_id: course.id },
      }] },
      "/api/learner/sample-spaces": { samples: [
        { key: "probability", subject_family: "stem", course_id: null, title: { en: "Probability", zh: "概率论" }, description: { en: "Compare a pair of outcomes.", zh: "比较两个结果。" } },
        { key: "contract-law", subject_family: "humanities", course_id: null, title: { en: "Contract law", zh: "合同法" }, description: { en: "Read a case and weigh the evidence.", zh: "阅读案例，衡量证据。" } },
      ] },
      "/api/learner/doubts": { items: [{ id: "variance", text: "Why did this distribution change?", course_id: course.id, created_at: 10, updated_at: 10, resolved: false, matches: [], related_questions: [] }] },
      "/api/learner/agenda": { tasks: [] },
      "/api/learner/today": { today: "2026-01-06", timezone: "UTC", courses: [], totals: { courses: 0, open_tasks: fresh ? 0 : 6, due_today: 0, to_review: 0, exams_this_week: 0 } },
      "/api/manual-study/summary": { stats: { due_count: 0 } },
      "/api/question-notebook/practice/summary": { due: 1 },
    };
    return route.fulfill({ json: responses[path] ?? {} });
  });
}

async function resize(page: Page, width: number, height: number) {
  await page.setViewportSize({ width, height });
  await page.evaluate(() => new Promise<void>(resolve =>
    requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
}

async function expectClearHero(hero: Locator) {
  const result = await hero.evaluate(element => {
    const target = element.getBoundingClientRect();
    const nodes = element.parentElement!.querySelectorAll<HTMLElement>("[data-node]");
    const world = nodes[0].parentElement!;
    const stage = world.parentElement!;
    const collisions = Array.from(nodes).flatMap(node => {
      const card = node.querySelector("article")!;
      const rect = card.getBoundingClientRect();
      const overlapX = Math.min(rect.right, target.right) - Math.max(rect.left, target.left);
      const overlapY = Math.min(rect.bottom, target.bottom) - Math.max(rect.top, target.top);
      return overlapX > 0 && overlapY > 0
        ? [{ card: node.dataset.node, overlapX, overlapY, left: node.offsetLeft, top: node.offsetTop, height: node.offsetHeight }] : [];
    });
    return { collisions, stage: [stage.clientWidth, stage.clientHeight], hero: target.toJSON(), camera: world.style.transform };
  });
  expect(result.collisions, JSON.stringify(result)).toEqual([]);
}

test.use({
  contextOptions: { reducedMotion: "reduce", serviceWorkers: "block" },
  channel: process.env.PLAYWRIGHT_CHROMIUM_CHANNEL || undefined,
});

async function installLabReplay(page: Page) {
  await installLayoutFixture(page);
  const session_id = "recent-layout-session";
  const origin = { kind: "pack", id: "ride.home", rev: 1 };
  const messages = Array.from({ length: 5 }, (_, i) => {
    const id = i * 2 + 1;
    const turn_id = "turn-" + i;
    const tool = { call_id: "lab-" + i, tool_name: "run_reasoning_lab" };
    const row = { session_id, created_at: id, attachments: [] };
    return [
      { ...row, id, role: "user", parent_message_id: id === 1 ? null : id - 1, content: "Question " + id, events: [] },
      { ...row, id: id + 1, role: "assistant", parent_message_id: id,
        content: "Compare $a_1 + b_1$ with $x+y$.\n\n| Speed | Time |\n|---|---|\n| 30 | 1 |\n\n$$x^2 + y^2$$",
        events: [
          { type: "tool_call", metadata: tool }, { type: "tool_result", metadata: tool },
          { type: "result", metadata: { learner_action: {
            v: 1, run_id: turn_id, rev: 1, sensitivity: "teaching", step: "await_prediction",
            ref: { origin, change: "home", rule: null },
          } } },
          { type: "done", metadata: { status: "completed" } },
        ].map((event, index) => ({ ...event, session_id, turn_id, seq: index + 1 })) },
    ];
  }).flat();
  await page.route(/\/api\/sessions\/recent-layout-session(\?|$)/, route => route.fulfill({ json: {
    id: session_id, session_id, messages, title: "Compare the examples", status: "completed",
    preferences: { course_id: course.id }, created_at: 1, updated_at: 10,
  } }));
  await page.route(/\/api\/tools(\?|$)/, route => route.fulfill({ json: { reasoning_labs_enabled: true } }));
  await page.route("**/api/reasoning-labs/preview*", route => {
    const { request_id, run_id, rev, change, rule } = route.request().postDataJSON();
    return route.fulfill({ json: {
      schema: "lab-artifact.v1", request_id, run_id, rev, origin, change, mode: "teaching",
      binding_ref: "b".repeat(64), rule_ref: rule, prompt: "Predict the result",
      state: "await_prediction", allowed: ["predict", "reveal", "dismiss"],
      profile: "trip.home.v1", response: { kind: "rational", unit: "km/h" },
      view: { kind: "trip", outKmh: 30, backKmh: 10, outHours: 1 },
    } });
  });
  await page.goto(`/chat/${session_id}?scope=course%3A${course.id}&course=${course.id}&from=studio`);
}

for (const [width, height] of [[375, 812], [768, 1024], [1024, 640], [1440, 900]]) {
  test(`embedded lab keeps messages, activity and composer usable at ${width}×${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await installLabReplay(page);
    const desk = page.locator('[data-mode="embedded"]');
    const root = desk.locator("[data-chat-scroll-root]");
    await expect(desk.getByRole("slider")).toBeInViewport({ ratio: 1 });
    await expect(root.locator(".katex").first()).toBeAttached();
    await expect(desk.getByRole("button", { name: "Check with the assistant" })).toBeVisible();
    await root.evaluate(node => { node.scrollTop = 365; });
    const expand = desk.getByRole("button", { name: "Expand activity" });
    const geometry = await expand.evaluate(button => {
      const desk = button.closest('[data-mode="embedded"]')!;
      const scroll = desk.querySelector("[data-chat-scroll-root]")!;
      const messages = scroll.getBoundingClientRect();
      const rail = button.closest("[data-status]")!.getBoundingClientRect();
      const stage = desk.querySelector("section")!.getBoundingClientRect();
      const rect = button.getBoundingClientRect();
      return {
        height: messages.height,
        scrolled: scroll.scrollTop,
        overlap: Math.max(0, messages.bottom - rail.top),
        stageOverlap: stage.right > rail.left && stage.bottom > rail.top,
        hits: [0.15, 0.5, 0.85].map(y => button.contains(
          document.elementFromPoint(rect.x + rect.width / 2, rect.y + y * rect.height),
        )),
      };
    });
    expect(geometry).toMatchObject({ overlap: 0, stageOverlap: false, hits: [true, true, true] });
    expect(geometry.height).toBeGreaterThanOrEqual(80);
    expect(geometry.scrolled).toBeGreaterThan(0);
    await expect(desk.locator("textarea:visible").last()).toBeInViewport({ ratio: 1 });
    await expect(desk.getByRole("button", { name: "Send", exact: true })).toBeInViewport({ ratio: 1 });
    await expand.click();
    const back = page.getByRole("button", { name: "Back to conversation" });
    await back.click();
    await expect(back).toBeHidden();
    await expect(expand).toBeVisible();
    await desk.getByLabel("Conversation history").click();
    await expect(desk.getByRole("link", { name: /Compare the examples/ })).toBeInViewport({ ratio: 1 });
  });
}

test("P11 canvas uses the available width and offers scatter only where it works", async ({ page }) => {
  await installLayoutFixture(page);
  await page.goto("/studio");
  const home = page.locator("main [data-mode]");
  const modeButton = home.getByRole("button", { name: /^(Scatter|散落)$/ });
  await expect(home).toBeVisible();
  await fc.assert(fc.asyncProperty(width, async width => {
    await resize(page, width, 768);
    await expect(home).toHaveAttribute("data-mode", width < 1280 ? "feed" : "scatter");
    const rects = await home.evaluate(surface => {
      const main = surface.closest("main")!;
      const track = main.firstElementChild!.getBoundingClientRect();
      const aside = main.querySelector(":scope > aside")?.getBoundingClientRect();
      return {
        viewport: innerWidth, document: document.documentElement.scrollWidth,
        main: main.getBoundingClientRect().width, canvas: surface.getBoundingClientRect().width,
        track: track.width, right: track.right, asideWidth: aside?.width, asideLeft: aside?.left,
      };
    });
    expect(rects.viewport).toBe(width);
    expect(rects.document).toBeLessThanOrEqual(width + 1);
    expect(rects.main).toBeGreaterThanOrEqual(0.88 * width);
    expect(rects.canvas).toBeGreaterThanOrEqual(rects.track - 40);
    if (width < 1280) {
      await expect(modeButton).toHaveCount(0);
      expect(rects.asideWidth).toBeUndefined();
      expect(Math.abs(rects.track - rects.main)).toBeLessThan(2);
    } else {
      await expect(modeButton).toBeVisible();
      expect(rects.track).toBeGreaterThanOrEqual(800);
      expect(rects.asideWidth).toBeGreaterThanOrEqual(320);
      expect(Math.abs(rects.right - rects.asideLeft!)).toBeLessThan(2);
      expect(Math.abs(rects.track + rects.asideWidth! - rects.main)).toBeLessThan(2);
    }
  }), { seed: 205, numRuns: 16, examples: boundaryWidths });
});

test("P11 the course conversation and learning card fill their tracks across the breakpoint", async ({ page }) => {
  await installLayoutFixture(page);
  await page.goto("/chat?scope=" + encodeURIComponent("course:" + course.id));
  const grid = page.locator('div.grid[class*="1.5fr"][class*="0.8fr"]');
  await expect(grid).toBeVisible();
  await fc.assert(fc.asyncProperty(width, async width => {
    await resize(page, width, 768);
    const rects = await grid.evaluate(element => ({
      viewport: innerWidth, document: document.documentElement.scrollWidth,
      grid: element.getBoundingClientRect().width,
      conversation: element.children[0].getBoundingClientRect().width,
      learningCard: element.children[1].getBoundingClientRect().width,
    }));
    expect(rects.viewport).toBe(width);
    expect(rects.document).toBeLessThanOrEqual(width + 1);
    expect(rects.grid).toBeGreaterThanOrEqual(0.8 * width);
    if (width < 1280) {
      expect(rects.learningCard).toBe(0);
      expect(Math.abs(rects.conversation - rects.grid)).toBeLessThanOrEqual(1);
    } else {
      expect(rects.conversation).toBeGreaterThan(rects.learningCard);
      expect(rects.learningCard).toBeGreaterThanOrEqual(280);
      expect(Math.abs(rects.conversation + rects.learningCard - rects.grid)).toBeLessThanOrEqual(2);
    }
  }), { seed: 206, numRuns: 12, examples: boundaryWidths });
});

test("P11 rotated scatter cards leave the capture and its actions clear on short laptops", async ({ page }) => {
  await installLayoutFixture(page);
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/studio");
  const home = page.locator('main [data-mode="scatter"]');
  const hero = home.locator("[data-canvas-hero]");
  await expect(home.locator("[data-node] article")).toHaveCount(cards.length + 2);
  await expect(hero.getByRole("button", { name: /Import courseware|导入课件/ })).toBeVisible();
  await expect(page.locator("html")).toHaveClass(/\bdark\b/);
  const resume = page.locator("main [data-mode]").getByRole("link", { name: /Continue last study|继续上次学习/ });
  for (const [w, h] of [[390, 844], [1280, 720]]) {
    await resize(page, w, h);
    await expect(resume).toBeVisible();
    const pill = await resume.evaluate(element => {
      const style = getComputedStyle(element);
      return { left: parseFloat(style.paddingLeft), right: parseFloat(style.paddingRight), decoration: style.textDecorationLine };
    });
    expect(pill.left).toBeGreaterThanOrEqual(8);
    expect(pill.left).toBe(pill.right);
    expect(pill.decoration).toBe("none");
  }

  await fc.assert(fc.asyncProperty(fc.integer({ min: 1280, max: 1399 }), fc.integer({ min: 620, max: 750 }), async (width, height) => {
    await resize(page, width, height);
    await expect(home.locator("[data-node] article")).toHaveCount(cards.length + 2);
    await expectClearHero(hero);
  }), { seed: 207, numRuns: 10, examples: [[1280, 720], [1280, 620], [1366, 750]] });
});

test("P11 both sample cards clear the fresh-home capture at 1280×720", async ({ page }) => {
  await installLayoutFixture(page, true);
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/studio");
  const home = page.locator('main [data-mode="scatter"]');
  await expect(home.locator('[data-node^="sample:"] article')).toHaveCount(2);
  await expect(home.locator("[data-node] article")).toHaveCount(4);
  await expect(home.getByRole("button", { name: /Import your first handout|导入第一份课件/ })).toBeVisible();
  await expectClearHero(home.locator("[data-canvas-hero]"));
});
