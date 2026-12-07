import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import path from "node:path";

import { expect, test } from "@playwright/test";
import { emptyTaskBoard } from "./fixtures/task-board";

const COURSE_ID = "statistics";
const SESSION_ID = "citation-reconcile-session";
const ASSISTANT_MESSAGE_ID = 102;

const course = {
  id: COURSE_ID,
  name: "Statistics",
  description: "",
  color: "",
  created_at: 1,
  updated_at: 1,
  instructions: "",
  agent_notes: "",
  default_capability: "chat",
  default_persona: "",
  resources: [],
  syllabus: [],
  status: "active",
  archived_at: 0,
  kind: "course",
  subject_family: "general",
  goal: null,
};
test.beforeEach(async ({ page }) => {
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const json = (payload: unknown, status = 200) =>
      route.fulfill({ status, json: payload });

    if (path === "/api/auth/status") return json({ enabled: false, authenticated: true });
    if (path === "/api/settings/ui") {
      return json({ language: "en", response_language: "en", theme: "snow", enabled_optional_tools: [] });
    }
    if (path === "/api/settings/llm-options") {
      return json({
        active: { profile_id: "p", model_id: "m" },
        options: [{
          profile_id: "p", model_id: "m", profile_name: "Profile", model_name: "Model",
          model: "model", provider: "provider", is_active_default: true,
        }],
      });
    }
    if (path === "/api/sessions") return json({ sessions: [] });
    if (path === `/api/sessions/${SESSION_ID}`) return json({ detail: "not found" }, 404);
    if (path === "/api/courses") return json({ courses: [course] });
    if (path === `/api/courses/${COURSE_ID}`) return json(course);
    if (path === `/api/courses/${COURSE_ID}/points/kp_1/evidence`) {
      return json({
        point_id: "kp_1",
        title: "Confidence intervals",
        material_id: "cm_1",
        filename: "lecture-03.pdf",
        version: "v1",
        status: "confirmed",
        page: 12,
        quote: "A 95% interval covers the true value in 95% of samples.",
        evidence: [],
        reason: "ok",
        stale: false,
      });
    }
    if (path === `/api/courses/${COURSE_ID}/materials/cm_1/pages/12`) {
      return json({
        version: "v1",
        page: {
          number: 12,
          status: "available",
          reason: "",
          characters: 42,
          ocr: false,
          images: 0,
          text: "Sampling distribution of the mean, and why the interval widens.",
        },
      });
    }
    if (path === "/api/settings/workspace/registrations") return json({ workspaces: [] });
    if (path.startsWith("/api/settings/workspace/resources")) {
      return json({ skills: [], mcp: [], knowledge_bases: [] });
    }
    if (path === "/api/tools") return json({ enabled_optional_tools: [] });
    if (path === "/api/capabilities/registered") {
      return json({ capabilities: [{ id: "chat", name: "Chat", description: "Chat" }] });
    }
    if (path === "/api/dashboard/suggestions") return json({ suggestions: [], stale: false });
    if (path === "/api/partners" || path === "/api/partner-groups") return json([]);
    if (path === "/api/task-board") return json(emptyTaskBoard);
    if (path === "/api/knowledge-bases/list") return json([]);
    if (path === "/api/settings/studio-setup") return json({ completed: true, configured: true });
    return json({});
  });
});

const fixtureRoot = path.join(process.cwd(), "tests", "e2e");
const backendPort = Number(process.env.CITATION_LOOPBACK_BACKEND_PORT || "8123");
const controlPort = backendPort + 1;

async function startLoopbackTurnServer(): Promise<ChildProcessWithoutNullStreams> {
  const server = spawn(
    process.env.PYTHON || "python3",
    [
      path.join(fixtureRoot, "fixtures", "course_citation_loopback_server.py"),
      String(backendPort),
      String(controlPort),
    ],
    { stdio: ["pipe", "pipe", "pipe"] },
  );
  const ready = new Promise<void>((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error("loopback turn server did not become ready")), 10_000);
    server.stdout.once("data", (chunk) => {
      clearTimeout(timeout);
      if (String(chunk).includes("ready")) resolve();
      else reject(new Error(`unexpected loopback startup output: ${chunk}`));
    });
    server.once("exit", (code) => {
      clearTimeout(timeout);
      reject(new Error(`loopback turn server exited before startup: ${code}`));
    });
  });
  await ready;
  return server;
}

const loopbackProcesses = new Set<ChildProcessWithoutNullStreams>();

test.afterEach(() => {
  for (const process of loopbackProcesses) process.kill("SIGTERM");
  loopbackProcesses.clear();
});

test("keeps an open citation dialog and its focus when the turn reconciles optimistic ids", async ({ page }) => {
  const loopback = await startLoopbackTurnServer();
  loopbackProcesses.add(loopback);

  await page.goto(`/chat?scope=course%3A${COURSE_ID}&course=${COURSE_ID}&from=studio`, {
    waitUntil: "domcontentloaded",
  });

  const composer = page.getByRole("textbox").last();
  await expect(composer).toBeVisible();
  await composer.fill("Explain confidence intervals");
  await page.keyboard.press("Enter");

  const chip = page.getByRole("button", { name: "Open Confidence intervals at Page 12" });
  await expect(chip).toBeVisible();
  await chip.evaluate((element) => {
    element.setAttribute("data-reconcile-probe", "stable-chip");
  });
  const chipHandle = await chip.elementHandle();

  await chip.click();
  const dialog = page.getByRole("dialog", { name: "Original page" });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("A 95% interval covers the true value in 95% of samples.");
  await expect(dialog.getByRole("button", { name: "Close" })).toBeFocused();

  const assistantRow = page.locator('[data-chat-message-role="assistant"]').last();
  const optimisticId = Number(await assistantRow.getAttribute("data-chat-message-id"));
  expect(optimisticId).toBeLessThan(0);

  const settled = await fetch(`http://127.0.0.1:${controlPort}/settle`);
  expect(settled.ok).toBe(true);

  await expect(assistantRow).toHaveAttribute("data-chat-message-id", String(ASSISTANT_MESSAGE_ID));
  await expect(dialog).toBeVisible();
  expect(await chipHandle!.evaluate((element) => element.isConnected)).toBe(true);
  await expect(page.locator('[data-reconcile-probe="stable-chip"]')).toHaveCount(1);
  await expect.poll(() =>
    page.evaluate(() => {
      const active = document.activeElement;
      return active instanceof HTMLElement && Boolean(active.closest('[role="dialog"]'));
    }),
  ).toBe(true);
  await expect(dialog).toContainText("lecture-03.pdf");
  await expect(dialog).toContainText("A 95% interval covers the true value in 95% of samples.");

  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(page.locator('[data-reconcile-probe="stable-chip"]')).toBeFocused();

});
